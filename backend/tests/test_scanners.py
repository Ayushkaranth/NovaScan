import json

import httpx
import pytest

from app.services.scanners.dependencies import extract_packages, scan_dependencies
from app.services.scanners.diff import parse_added_lines
from app.services.scanners.engine import apply_score_floor, findings_prompt_block, run_deterministic_scanners
from app.services.scanners.sast import scan_sast
from app.services.scanners.secrets import scan_secrets, shannon_entropy

# Fake credentials are assembled at runtime so this file never trips push protection.
FAKE_AWS = "AKIA" + "Q3EXAMPLE7TESTKEY"[:16]
FAKE_GH = "ghp_" + "a1B2c3D4" * 5


def git_diff(path: str, added: list, start: int = 10) -> str:
    body = "\n".join("+" + line for line in added)
    return (
        f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
        f"@@ -{start},2 +{start},{len(added) + 1} @@\n context line\n{body}\n-removed line\n"
    )


def test_parse_added_lines_tracks_paths_and_line_numbers():
    diff = git_diff("src/app.py", ["x = 1", "y = 2"]) + git_diff("web/ui.ts", ["const a = 1"], start=3)
    lines = parse_added_lines(diff)
    assert [(l.path, l.line, l.text) for l in lines] == [
        ("src/app.py", 11, "x = 1"),
        ("src/app.py", 12, "y = 2"),
        ("web/ui.ts", 4, "const a = 1"),
    ]


def test_parse_supports_pull_files_api_format():
    diff = "### config/settings.py\n@@ -0,0 +1,2 @@\n+A = 1\n+B = 2"
    assert [(l.path, l.line) for l in parse_added_lines(diff)] == [("config/settings.py", 1), ("config/settings.py", 2)]


def test_deleted_files_are_ignored():
    diff = "diff --git a/old.py b/old.py\n--- a/old.py\n+++ /dev/null\n@@ -1,1 +0,0 @@\n-secret = 1\n"
    assert parse_added_lines(diff) == []


def test_secret_rules_detect_and_redact():
    lines = parse_added_lines(git_diff("deploy.py", [f'KEY = "{FAKE_AWS}"', f"token = '{FAKE_GH}'"]))
    findings = scan_secrets(lines)
    assert {f["rule_id"] for f in findings} == {"aws-access-key-id", "github-token"}
    for f in findings:
        assert f["severity"] == "critical"
        assert FAKE_AWS not in f["evidence"] and FAKE_GH not in f["evidence"]


def test_generic_secret_uses_entropy_and_skips_placeholders():
    lines = parse_added_lines(git_diff("cfg.py", [
        'password = "your_password_here_123"',
        'api_key = os.getenv("API_KEY")',
        'client_secret = "Zx9!qR7#vL2@pM5$wT8"',
    ]))
    findings = scan_secrets(lines)
    assert len(findings) == 1 and findings[0]["rule_id"] == "generic-high-entropy-secret"
    assert shannon_entropy("aaaaaaaa") == 0


def test_sast_rules_respect_language_tests_and_comments():
    py = git_diff("svc/run.py", ["subprocess.run(cmd, shell=True)", "# eval(x) in a comment", "data = pickle.loads(blob)"])
    js = git_diff("ui/Card.tsx", ["<div dangerouslySetInnerHTML={{__html: html}} />", "subprocess.run(cmd, shell=True)"])
    test_file = git_diff("tests/test_run.py", ["eval(payload)"])
    findings = scan_sast(parse_added_lines(py + js + test_file))
    assert sorted(f["rule_id"] for f in findings) == [
        "js.dangerously-set-inner-html", "python.pickle-load", "python.subprocess-shell-true",
    ]
    assert all("evidence" not in f for f in findings), "SAST findings must not store source code (ZDR)"


def test_extract_packages_from_manifests():
    diff = (git_diff("requirements.txt", ["requests==2.19.0", "# comment", "flask>=2"])
            + git_diff("package.json", ['    "lodash": "^4.17.15",']))
    pkgs = extract_packages(parse_added_lines(diff))
    assert [(p[0], p[1], p[2]) for p in pkgs] == [("PyPI", "requests", "2.19.0"), ("npm", "lodash", "4.17.15")]


def _osv_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/querybatch":
            queries = json.loads(request.content)["queries"]
            return httpx.Response(200, json={"results": [
                {"vulns": [{"id": "GHSA-test-0001"}]} if q["package"]["name"] == "requests" else {} for q in queries
            ]})
        assert request.url.path == "/v1/vulns/GHSA-test-0001"
        return httpx.Response(200, json={
            "id": "GHSA-test-0001", "aliases": ["CVE-2018-18074"], "summary": "Credential leak on redirect",
            "database_specific": {"severity": "HIGH"},
            "affected": [{"package": {"name": "requests"}, "ranges": [{"events": [{"introduced": "0"}, {"fixed": "2.20.0"}]}]}],
        })
    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_dependency_scan_reports_cve_and_fix():
    lines = parse_added_lines(git_diff("requirements.txt", ["requests==2.19.0", "httpx==0.26.0"]))
    async with httpx.AsyncClient(transport=_osv_transport()) as client:
        findings = await scan_dependencies(lines, client=client)
    assert len(findings) == 1
    f = findings[0]
    assert f["cve"] == "CVE-2018-18074" and f["severity"] == "high" and f["fixed_version"] == "2.20.0"


@pytest.mark.asyncio
async def test_dependency_scan_survives_osv_outage():
    transport = httpx.MockTransport(lambda r: httpx.Response(503))
    lines = parse_added_lines(git_diff("requirements.txt", ["requests==2.19.0"]))
    async with httpx.AsyncClient(transport=transport) as client:
        assert await scan_dependencies(lines, client=client) == []


@pytest.mark.asyncio
async def test_engine_floor_secret_beats_low_llm_score():
    diff = git_diff("app.py", [f'AWS = "{FAKE_AWS}"'])
    scan = await run_deterministic_scanners(diff, include_dependencies=False)
    assert scan["score_floor"] == 9
    merged = apply_score_floor({"risk_score": 2, "reason": "looks fine"}, scan)
    assert merged["risk_score"] == 9 and merged["llm_risk_score"] == 2
    assert merged["score_source"] == "scanner_floor" and merged["is_risky"] is True
    assert "aws-access-key-id" in findings_prompt_block(scan)


@pytest.mark.asyncio
async def test_sast_only_findings_never_cross_default_block_threshold():
    scan = await run_deterministic_scanners(git_diff("run.py", ["os.system(cmd)", "pickle.loads(x)"]), include_dependencies=False)
    assert scan["score_floor"] == 6
    assert apply_score_floor({"risk_score": 3}, scan)["risk_score"] == 6
    assert apply_score_floor({"risk_score": 8}, scan)["risk_score"] == 8  # LLM can still go higher


@pytest.mark.asyncio
async def test_llm_failure_falls_back_to_scanner_score():
    scan = await run_deterministic_scanners(git_diff("a.py", [f"k = '{FAKE_GH}'"]), include_dependencies=False)
    merged = apply_score_floor({"analysis_status": "failed", "risk_score": None, "reason": "x"}, scan)
    assert merged["risk_score"] == 9 and merged["analysis_status"] == "partial"
    clean = await run_deterministic_scanners(git_diff("a.py", ["x = 1"]), include_dependencies=False)
    unchanged = apply_score_floor({"analysis_status": "failed", "risk_score": None}, clean)
    assert unchanged["risk_score"] is None and unchanged["analysis_status"] == "failed"


def test_redact_secrets_scrubs_model_prose():
    from app.services.scanners.secrets import redact_secrets, secret_values
    db = "postgres://" + "svc:Zq7vR2mX9kLp" + "@db.internal:5432/app"
    text = f"Committed {FAKE_AWS} and {db}; also password = 'hunter2hunter2x' in config."
    out = redact_secrets(text)
    assert FAKE_AWS not in out and "Zq7vR2mX9kLp" not in out and "hunter2hunter2x" not in out
    assert "config" in out and "Committed" in out
    custom = "custom-internal-token-7f3a9c"
    lines = parse_added_lines(git_diff("a.py", [f'auth_key = "{custom}"']))
    assert redact_secrets(f"the token {custom} leaked", secret_values(lines)) != f"the token {custom} leaked"
    assert redact_secrets("") == "" and redact_secrets("no secrets here") == "no secrets here"
