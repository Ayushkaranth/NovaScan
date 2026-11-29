"""End-to-end: signed webhook -> scanners -> team context -> LLM -> guardrails -> check/status -> Slack.

Runs the real FastAPI app in-process. Only the edges are faked: MongoDB (in
memory), outbound HTTP (GitHub, GitLab, Slack, Jira, embeddings), the LLM and
Slack's WebClient. Every NovaScan code path in between is the production one.
"""
import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta

import httpx
import pytest
from bson import ObjectId

import main
from app.api.v1.endpoints import webhooks
from app.api.v1.endpoints.auth import get_current_user
from app.core import database
from app.core.config import settings
from app.models.user import User
from app.services.integration import github_app, github_checks
from app.services.integration.oauth_token_manager import oauth_token_manager
from app.services.intelligence import llm_engine
from fakes import FakeDB, HttpRouter

FAKE_STRIPE = "sk_live_" + "4eC39HqLyjWDarjtT1zdp7dc"  # assembled so this file never trips push protection
WEBHOOK_SECRET = "gh-webhook-secret"
ORG = ObjectId()
PROJECT = ObjectId()
NOW = datetime.utcnow()


def make_diff(with_secret: bool) -> str:
    added = ["def refund(order):", "    if order.refunded:", "        return  # PAY-12: guard against double refunds",
             "    stripe.Refund.create(charge=order.charge_id)"]
    if with_secret:
        added.insert(0, f'STRIPE_KEY = "{FAKE_STRIPE}"')
    body = "\n".join("+" + line for line in added)
    return (f"diff --git a/src/payments/refund.py b/src/payments/refund.py\n--- a/src/payments/refund.py\n"
            f"+++ b/src/payments/refund.py\n@@ -10,2 +10,{len(added) + 1} @@\n context\n{body}\n")


class FakeSlack:
    sent = []

    def __init__(self, token):
        self.token = token

    def chat_postMessage(self, **kwargs):
        FakeSlack.sent.append(kwargs)
        return {"channel": kwargs["channel"], "ts": "1.2"}

    def chat_getPermalink(self, **kwargs):
        return {"permalink": "https://acme.slack.com/archives/C123/p12"}


def fake_llm(prompts):
    """Plays the model: cites the Slack hotfix message as a reason to lower the score."""
    async def generate(system_instruction, user_content, custom_api_key=None, provider="gemini", response_schema=None):
        prompts.append(user_content)
        assert response_schema is not None, "PR analysis must request structured output"
        ref = re.search(r"\[(C\d+)\] Slack #eng[^\n]*PAY-12", user_content)
        citations = [{"ref": ref.group(1), "effect": "lowered", "why": "Announced hotfix with a rollback flag"}] if ref else []
        return {
            "risk_score": 5 if ref else 8, "score_without_context": 8, "is_risky": True,
            # Models do quote secrets back; NovaScan must scrub them before storing or sending anything.
            "reason": "Refund logic changes in the payments service." + (f" Found key {FAKE_STRIPE} in refund.py." if FAKE_STRIPE in user_content else ""),
            "action_needed": "Have payments on-call review." + (f" Rotate {FAKE_STRIPE}." if FAKE_STRIPE in user_content else ""),
            "recommendations": ["Add a test for repeated refunds"], "impact": "Customers could be refunded twice.",
            "affected_areas": ["payments"], "context_effect": "lowered" if ref else "none", "context_citations": citations,
        }
    return generate


@pytest.fixture
def env(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(database.db, "db", db)
    for key, value in {
        "GITHUB_APP_ID": "1", "GITHUB_APP_SLUG": "novascan", "GITHUB_APP_PRIVATE_KEY": "unused",
        "GITHUB_APP_CLIENT_ID": "cid", "GITHUB_APP_CLIENT_SECRET": "csecret", "GITHUB_WEBHOOK_SECRET": WEBHOOK_SECRET,
        "OSV_ENABLED": False, "FRONTEND_URL": "https://app.novascan.test", "BASE_URL": "https://api.novascan.test",
        "CALIBRATION_MIN_LABELS": 10_000, "JOBS_EAGER": True,
    }.items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(github_app, "_app_jwt", lambda: "app-jwt")
    monkeypatch.setattr(github_checks, "_app_jwt", lambda: "app-jwt")
    FakeSlack.sent = []
    monkeypatch.setattr(webhooks, "WebClient", FakeSlack)
    prompts = []
    monkeypatch.setattr(llm_engine, "generate_insight", fake_llm(prompts))

    http = HttpRouter()
    real_client = http.install(monkeypatch)
    hotfix_ts = f"{(NOW - timedelta(hours=2)).timestamp():.6f}"
    http.add("POST", r"api\.github\.com/app/installations/1/access_tokens", lambda r: httpx.Response(201, json={"token": "ghs_repo"}))
    http.add("GET", r"api\.github\.com/repos/acme/api/commits", [
        {"sha": "a1", "commit": {"message": "fix: refund rounding", "author": {"name": "Dev", "email": "d@x", "date": "2026-11-01T10:00:00Z"}}, "author": {"login": "someone-else"}},
        {"sha": "a2", "commit": {"message": "hotfix refunds again", "author": {"name": "Dev", "email": "d@x", "date": "2026-11-10T10:00:00Z"}}, "author": {"login": "someone-else"}},
        {"sha": "a3", "commit": {"message": "add refund endpoint", "author": {"name": "Dev", "email": "d@x", "date": "2026-10-01T10:00:00Z"}}, "author": {"login": "someone-else"}},
    ])
    http.add("POST", r"api\.github\.com/repos/acme/api/check-runs",
             lambda r: httpx.Response(201, json={"id": 99, "html_url": "https://github.com/acme/api/runs/99", "conclusion": HttpRouter.body(r)["conclusion"]}))
    http.add("PATCH", r"api\.github\.com/repos/acme/api/check-runs/99",
             lambda r: httpx.Response(200, json={"id": 99, "html_url": "https://github.com/acme/api/runs/99", "conclusion": HttpRouter.body(r)["conclusion"]}))
    http.add("GET", r"slack\.com/api/conversations\.info", {"ok": True, "channel": {"name": "eng"}})
    http.add("GET", r"slack\.com/api/conversations\.history", {"ok": True, "messages": [
        {"ts": hotfix_ts, "user": "U1", "text": "Heads up: hotfix for PAY-12 refund double-charge goes out tonight. Rollback = flip the REFUND_V2 flag."},
        {"ts": f"{(NOW - timedelta(days=3)).timestamp():.6f}", "user": "U2", "text": "Lunch order for the offsite is in the sheet, please add yours"},
        {"ts": f"{NOW.timestamp():.6f}", "bot_id": "B1", "text": "NovaScan Risk Alert for an unrelated PR"},
    ]})
    http.add("GET", r"slack\.com/api/chat\.getPermalink", {"ok": True, "permalink": "https://acme.slack.com/archives/C123/p1700"})
    return {"db": db, "http": http, "prompts": prompts, "client": real_client}


async def seed(db):
    await db["organizations"].insert_one({"_id": ORG, "name": "Acme", "ai_settings": {}})
    await db["projects"].insert_one({
        "_id": PROJECT, "organization_id": str(ORG), "name": "API", "repo_owner": "acme", "repo_name": "api",
        "manager_id": "u1", "settings": {"merge_block_threshold": 7}, "team_id": None,
    })
    await oauth_token_manager.save_connection(str(ORG), str(PROJECT), "github", {
        "mode": "github_app_repository", "installation_id": "1", "repository_id": "42", "repository_full_name": "acme/api"})
    await oauth_token_manager.save_connection(str(ORG), str(PROJECT), "slack", {
        "bot_token": "xoxb-test", "channel_id": "C123", "team_id": "T1"})
    await db["standups"].insert_one({"project_id": str(PROJECT), "date": NOW - timedelta(days=1),
                                     "summary": "Payments team agreed the PAY-12 refund fix ships behind a flag.",
                                     "tasks": [{"title": "Ship PAY-12 refund guard"}], "blockers": []})


def pr_payload(number=7):
    return {
        "action": "opened", "installation": {"id": 1}, "repository": {"id": 42, "full_name": "acme/api"},
        "pull_request": {
            "number": number, "title": "PAY-12: stop double refunds", "body": "Hotfix discussed in #eng.",
            "user": {"login": "ayush"}, "head": {"ref": "hotfix/PAY-12-refunds", "sha": "abc123"},
            "diff_url": "https://github.com/acme/api/pull/7.diff", "html_url": "https://github.com/acme/api/pull/7",
            "additions": 5, "deletions": 0, "changed_files": 1,
        },
    }


async def post_github(env, payload):
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    async with env["client"](transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
        return await client.post("/api/v1/webhooks/github/app", content=body, headers={
            "X-GitHub-Event": "pull_request", "X-Hub-Signature-256": signature, "Content-Type": "application/json"})


@pytest.mark.parametrize("with_secret", [True, False])
async def test_github_pr_end_to_end(env, with_secret):
    await seed(env["db"])
    env["http"].add("GET", r"github\.com/acme/api/pull/7\.diff", lambda r: httpx.Response(200, text=make_diff(with_secret)))

    response = await post_github(env, pr_payload())
    assert response.status_code == 200 and response.json()["status"] == "accepted"

    scans = env["db"]["scans"].docs
    assert len(scans) == 1, "the background analysis should have stored one scan"
    scan = scans[0]

    # Team context reached the prompt as untrusted, cited evidence.
    prompt = env["prompts"][0]
    assert "UNTRUSTED" in prompt and "PAY-12" in prompt and "Lunch order" not in prompt
    assert "NovaScan Risk Alert" not in prompt  # bot messages are dropped
    assert "Git history signals" in prompt and "Sensitive areas touched" in prompt
    citation = scan["team_context"]["citations"][0]
    assert citation["source"] == "slack" and citation["effect"] == "lowered"
    assert citation["url"] == "https://acme.slack.com/archives/C123/p1700"
    assert "rollback" in citation["excerpt"].lower()

    # Score pipeline: code-only 8 -> context 5 (cited, within the 3-point cap) -> floors.
    breakdown = scan["score_breakdown"]
    assert breakdown["llm_score_without_context"] == 8 and breakdown["after_context_guardrail"] == 5
    assert breakdown["sensitive_floor"] == settings.SENSITIVE_AREA_SCORE_FLOOR
    assert "payments" in scan["sensitive_areas"]
    assert scan["history_signals"]["fix_prone_files"] == ["src/payments/refund.py"]
    assert scan["history_signals"]["unfamiliar_files"] == ["src/payments/refund.py"]

    check_posts = env["http"].requests_to(r"/check-runs$", "POST")
    assert len(check_posts) == 1
    check = HttpRouter.body(check_posts[0])
    assert "### Team context" in check["output"]["summary"]
    if with_secret:
        assert scan["risk_score"] == 9 and scan["score_source"] == "scanner_floor"
        assert check["conclusion"] == "failure"
        assert any(a["path"] == "src/payments/refund.py" and a["annotation_level"] == "failure" for a in check["output"]["annotations"])
        assert FAKE_STRIPE not in json.dumps(check) and FAKE_STRIPE not in json.dumps(scan, default=str)
        assert FAKE_STRIPE not in json.dumps(FakeSlack.sent, default=str)
        assert "sk_l" in scan["summary"]  # redacted marker kept so reviewers know a key was quoted
    else:
        assert scan["risk_score"] == settings.SENSITIVE_AREA_SCORE_FLOOR
        assert check["conclusion"] == "success"

    # Slack alert with context and feedback buttons.
    assert len(FakeSlack.sent) == 1
    blocks = json.dumps(FakeSlack.sent[0]["blocks"])
    assert "Team context considered" in blocks and "novascan_feedback_fp" in blocks


async def test_bad_signature_is_rejected(env):
    await seed(env["db"])
    async with env["client"](transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
        response = await client.post("/api/v1/webhooks/github/app", content=b"{}", headers={
            "X-GitHub-Event": "pull_request", "X-Hub-Signature-256": "sha256=bad"})
    assert response.status_code == 401
    assert env["db"]["scans"].docs == []


async def test_llm_outage_fails_closed(env, monkeypatch):
    await seed(env["db"])
    env["http"].add("GET", r"github\.com/acme/api/pull/7\.diff", lambda r: httpx.Response(200, text=make_diff(False)))

    async def broken(*args, **kwargs):
        raise RuntimeError("provider down")
    monkeypatch.setattr(llm_engine, "generate_insight", broken)
    await post_github(env, pr_payload())
    scan = env["db"]["scans"].docs[0]
    # No AI score, but the deterministic sensitive-area floor still scores it; never "safe by default".
    assert scan["llm_risk_score"] is None
    assert scan["risk_score"] == settings.SENSITIVE_AREA_SCORE_FLOOR and scan["score_source"] == "sensitive_area_floor"


# --- GitLab --------------------------------------------------------------------

async def test_gitlab_merge_request_end_to_end(env):
    await seed(env["db"])
    http = env["http"]
    http.add("GET", r"gitlab\.com/api/v4/projects/acme%2Fapi$", {"id": 555, "path_with_namespace": "acme/api", "web_url": "https://gitlab.com/acme/api"})
    diff_body = make_diff(True).split("@@", 1)[1]
    http.add("GET", r"/projects/555/merge_requests/3/diffs", [{"old_path": "src/payments/refund.py", "new_path": "src/payments/refund.py", "diff": "@@" + diff_body}])
    http.add("GET", r"/projects/555/repository/commits", [{"id": "c1", "title": "fix refunds", "author_name": "Other", "author_email": "o@x", "authored_date": "2026-11-20T10:00:00Z"}])
    http.add("POST", r"/projects/555/statuses/def456", lambda r: httpx.Response(201, json={"id": 1}))
    http.add("GET", r"/projects/555/merge_requests/3/notes", [])
    http.add("POST", r"/projects/555/merge_requests/3/notes$", lambda r: httpx.Response(201, json={"id": 77}))
    http.add("PUT", r"/projects/555/merge_requests/3/notes/77", lambda r: httpx.Response(200, json={"id": 77}))

    admin = User(_id="u1", email="admin@example.com", current_org_id=str(ORG), role="admin")
    main.app.dependency_overrides[get_current_user] = lambda: admin
    try:
        async with env["client"](transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
            connect = await client.post(f"/api/v1/gitlab/projects/{PROJECT}/connect", json={
                "base_url": "https://gitlab.com", "project_path": "acme/api", "access_token": "glpat-test-token-123"})
            assert connect.status_code == 200, connect.text
            info = connect.json()
            assert info["webhook_url"].endswith(f"/api/v1/gitlab/webhook/{PROJECT}")
            stored = await env["db"]["oauth_connections"].find_one({"provider": "gitlab"})
            assert info["webhook_secret"] not in json.dumps(stored, default=str)  # only the hash is stored
            assert "glpat-test-token-123" not in json.dumps(stored, default=str)  # token encrypted at rest

            event = {"object_kind": "merge_request", "user": {"username": "ayush", "name": "Ayush"}, "project": {"path_with_namespace": "acme/api"},
                     "object_attributes": {"iid": 3, "action": "open", "title": "PAY-12: stop double refunds", "description": "",
                                           "source_branch": "hotfix/PAY-12", "url": "https://gitlab.com/acme/api/-/merge_requests/3",
                                           "last_commit": {"id": "def456"}}}
            bad = await client.post(f"/api/v1/gitlab/webhook/{PROJECT}", json=event,
                                    headers={"X-Gitlab-Event": "Merge Request Hook", "X-Gitlab-Token": "wrong"})
            assert bad.status_code == 401
            ok = await client.post(f"/api/v1/gitlab/webhook/{PROJECT}", json=event,
                                   headers={"X-Gitlab-Event": "Merge Request Hook", "X-Gitlab-Token": info["webhook_secret"]})
            assert ok.json()["status"] == "accepted"

            scan = env["db"]["scans"].docs[0]
            assert scan["provider"] == "gitlab" and scan["risk_score"] == 9
            status = HttpRouter.body(http.requests_to(r"/statuses/def456", "POST")[0])
            assert status["state"] == "failed" and status["name"] == "NovaScan Risk Review"
            note = HttpRouter.body(http.requests_to(r"/merge_requests/3/notes$", "POST")[0])["body"]
            assert "<!-- novascan-risk-review -->" in note and "Team context" in note

            # Dashboard "false positive" unblocks the MR and edits the same note.
            fp = await client.post(f"/api/v1/risks/{scan['_id']}/feedback", json={"verdict": "false_positive"})
            assert fp.status_code == 200
            statuses = http.requests_to(r"/statuses/def456", "POST")
            assert HttpRouter.body(statuses[-1])["state"] == "success"
            assert "Overridden" in HttpRouter.body(statuses[-1])["description"]
            assert http.requests_to(r"/notes/77", "PUT")
    finally:
        main.app.dependency_overrides.clear()


# --- Legacy repository webhooks (OAuth App installs) -------------------------------

async def _legacy_post(env, body: bytes, signature: str = None, path=f"/api/v1/webhooks/github/{ORG}/{PROJECT}"):
    headers = {"X-GitHub-Event": "pull_request", "Content-Type": "application/json"}
    if signature:
        headers["X-Hub-Signature-256"] = signature
    async with env["client"](transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
        return await client.post(path, content=body, headers=headers)


async def test_legacy_webhook_requires_project_signature(env):
    await seed(env["db"])
    env["http"].add("GET", r"github\.com/acme/api/pull/7\.diff", lambda r: httpx.Response(200, text=make_diff(False)))
    body = json.dumps(pr_payload()).encode()

    # No secret on file (hook created before signing existed): rejected, nothing analysed.
    await oauth_token_manager.save_connection(str(ORG), str(PROJECT), "github", {"mode": "oauth_app", "access_token": "gho_x"})
    assert (await _legacy_post(env, body)).status_code == 401

    await oauth_token_manager.update_connection_fields(str(ORG), str(PROJECT), "github", {"webhook_secret": "proj-secret"})
    stored = await env["db"]["oauth_connections"].find_one({"provider": "github"})
    assert stored["webhook_secret"] != "proj-secret"  # encrypted at rest
    assert (await _legacy_post(env, body)).status_code == 401
    wrong = "sha256=" + hmac.new(b"other", body, hashlib.sha256).hexdigest()
    assert (await _legacy_post(env, body, wrong)).status_code == 401
    assert env["db"]["scans"].docs == []

    good = "sha256=" + hmac.new(b"proj-secret", body, hashlib.sha256).hexdigest()
    response = await _legacy_post(env, body, good)
    assert response.status_code == 200 and response.json()["status"] == "accepted"
    assert len(env["db"]["scans"].docs) == 1
    # Route without project_id resolves the project from the repository name.
    response = await _legacy_post(env, body, good, path=f"/api/v1/webhooks/github/{ORG}")
    assert response.status_code == 200 and len(env["db"]["scans"].docs) == 2


async def test_legacy_hook_install_sets_and_backfills_secret(env):
    from app.services.integration.github_webhooks import ensure_github_webhook
    http = env["http"]
    target = f"{settings.BASE_URL}/api/v1/webhooks/github/{ORG}/{PROJECT}"
    http.add("GET", r"/repos/acme/api/hooks$", [{"id": 5, "config": {"url": target}}])
    http.add("PATCH", r"/repos/acme/api/hooks/5$", lambda r: httpx.Response(200, json={"id": 5}))
    result = await ensure_github_webhook("tok", "acme", "api", str(ORG), str(PROJECT), "s3cret")
    assert result["status"] == "updated"
    assert HttpRouter.body(http.requests_to(r"/hooks/5$", "PATCH")[0])["config"]["secret"] == "s3cret"
    assert (await ensure_github_webhook("tok", "acme", "api", str(ORG), str(PROJECT), ""))["status"] == "skipped"


@pytest.mark.parametrize("role,manager_id,body,expected", [
    ("employee", "u1", {"slack_channel": "C1"}, 403),
    ("manager", "someone-else", {"slack_channel": "C1"}, 403),
    ("manager", "u1", {"slack_channel": "C1"}, 200),
    ("manager", "u1", {"merge_block_threshold": 10}, 403),
    ("admin", "u9", {"merge_gate_enabled": False}, 200),
])
async def test_project_settings_permissions(env, role, manager_id, body, expected):
    await seed(env["db"])
    await env["db"]["projects"].update_one({"_id": PROJECT}, {"$set": {"manager_id": manager_id}})
    main.app.dependency_overrides[get_current_user] = lambda: User(_id="u1", email="u@example.com", current_org_id=str(ORG), role=role)
    try:
        async with env["client"](transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
            response = await client.put(f"/api/v1/projects/{PROJECT}/settings", json=body)
        assert response.status_code == expected, response.text
    finally:
        main.app.dependency_overrides.clear()
