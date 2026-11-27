import hashlib
import hmac
from datetime import datetime, timedelta

from app.api.v1.endpoints.webhooks import verify_slack_signature
from app.services import compliance
from app.services.feedback import compute_precision
from app.services.integration.github_checks import build_check_payload, decide_conclusion


# --- GitHub Checks ---------------------------------------------------------

def test_conclusion_thresholds_and_overrides():
    assert decide_conclusion({"risk_score": 7}, threshold=7) == "failure"
    assert decide_conclusion({"risk_score": 6}, threshold=7) == "success"
    assert decide_conclusion({"risk_score": None}, threshold=7) == "neutral"  # never block on our outage
    assert decide_conclusion({"risk_score": 10}, threshold=7, feedback_verdict="false_positive") == "neutral"
    assert decide_conclusion({"risk_score": 10}, threshold=7, feedback_verdict="useful") == "failure"


def test_check_payload_has_annotations_actions_and_details():
    analysis = {
        "risk_score": 9, "reason": "Hard-coded AWS key", "recommendations": ["Rotate the key"],
        "scanner_findings": [
            {"scanner": "secrets", "rule_id": "aws-access-key-id", "severity": "critical", "title": "AWS key", "path": "a.py", "line": 3},
            {"scanner": "dependencies", "rule_id": "GHSA-1", "severity": "high", "title": "requests CVE", "path": "requirements.txt", "line": 1, "fixed_version": "2.20.0"},
        ],
    }
    payload = build_check_payload(analysis, head_sha="abc123", threshold=7, scan_id="scan1")
    assert payload["conclusion"] == "failure" and payload["external_id"] == "scan1"
    ann = payload["output"]["annotations"]
    assert ann[0]["annotation_level"] == "failure" and ann[0]["path"] == "a.py"
    assert "2.20.0" in ann[1]["message"]
    assert {a["identifier"] for a in payload["actions"]} == {"novascan_fp", "novascan_useful"}
    for action in payload["actions"]:  # GitHub limits
        assert len(action["label"]) <= 20 and len(action["description"]) <= 40 and len(action["identifier"]) <= 20

    overridden = build_check_payload(analysis, head_sha="abc123", threshold=7, scan_id="scan1",
                                     feedback={"verdict": "false_positive", "by": "octocat"})
    assert overridden["conclusion"] == "neutral" and "octocat" in overridden["output"]["title"]


# --- Slack signing -----------------------------------------------------------

def test_slack_signature_verification():
    secret, ts, body = "s3cret", "1700000000", b"payload=%7B%7D"
    sig = "v0=" + hmac.new(secret.encode(), b"v0:" + ts.encode() + b":" + body, hashlib.sha256).hexdigest()
    assert verify_slack_signature(secret, ts, body, sig, now=1700000100)
    assert not verify_slack_signature(secret, ts, body + b"x", sig, now=1700000100)  # tampered
    assert not verify_slack_signature(secret, ts, body, sig, now=1700000000 + 600)  # replayed
    assert not verify_slack_signature("", ts, body, sig, now=1700000100)


# --- Precision -------------------------------------------------------------

def test_precision_counts_only_flagged_labeled_alerts():
    now = datetime(2026, 11, 27)
    scans = [
        {"risk_score": 8, "timestamp": now, "feedback": {"verdict": "useful"}, "scanner_findings": [{"rule_id": "r1"}]},
        {"risk_score": 6, "timestamp": now - timedelta(days=8), "feedback": {"verdict": "false_positive"}, "scanner_findings": [{"rule_id": "r1"}]},
        {"risk_score": 5, "timestamp": now, "feedback": {"verdict": "useful"}},
        {"risk_score": 9, "timestamp": now},                                     # flagged, unlabeled
        {"risk_score": 2, "timestamp": now, "feedback": {"verdict": "useful"}},  # not an alert
        {"risk_score": None, "timestamp": now},
    ]
    result = compute_precision(scans, weeks=4, now=now)
    assert result["precision"] == round(2 / 3, 3)
    assert result["flagged"] == 4 and result["labeled"] == 3 and result["unlabeled"] == 1
    assert result["weekly"][-1]["useful"] == 2 and result["weekly"][-2]["false_positive"] == 1
    assert result["noisiest_rules"][0] == {"rule_id": "r1", "useful": 1, "false_positive": 1, "precision": 0.5}


def test_precision_empty():
    assert compute_precision([], weeks=2)["precision"] is None


# --- Compliance --------------------------------------------------------------

def _scan(**kw):
    base = {"_id": "s1", "timestamp": datetime(2026, 11, 1), "repo": "acme/api", "pr_id": 42, "pr_title": "Add login",
            "author": "dev", "risk_score": 3, "scanner_findings": [], "scanner_counts": {}}
    base.update(kw)
    return base


def test_control_mapping():
    assert compliance.controls_for_scan(_scan()) == ["SOC2-CC8.1", "ISO-A.8.32", "ISO-A.8.29"]
    risky = _scan(risk_score=9, scanner_findings=[{"scanner": "secrets"}, {"scanner": "dependencies"}],
                  deliveries={"jira": {"url": "https://jira/x"}})
    controls = compliance.controls_for_scan(risky)
    for c in ("SOC2-CC6.1", "ISO-A.5.17", "SOC2-CC7.1", "ISO-A.8.8", "SOC2-CC7.2", "SOC2-CC7.3"):
        assert c in controls


def test_exceptions():
    merged_unreviewed = _scan(merge={"merged_at": datetime(2026, 11, 2), "reviews_available": True, "approval_count": 0},
                              check_run={"conclusion": "failure"}, risk_score=8)
    assert set(compliance.exceptions_for_scan(merged_unreviewed)) == {
        "merged_without_approval", "merged_with_failing_check", "high_risk_without_ticket"}
    overridden = _scan(merge={"merged_at": datetime(2026, 11, 2), "reviews_available": True, "approval_count": 2},
                       check_run={"conclusion": "failure"}, feedback={"verdict": "false_positive"})
    assert compliance.exceptions_for_scan(overridden) == []


def test_csv_neutralises_formula_injection():
    row = compliance.evidence_row(_scan(pr_title="=HYPERLINK(\"http://evil\")"))
    out = compliance.render_csv([row])
    assert "'=HYPERLINK" in out and out.splitlines()[0].startswith("evidence_id,")


def test_summary_and_pdf_render():
    scans = [_scan(), _scan(_id="s2", risk_score=7, merge={"merged_at": datetime(2026, 11, 3), "reviews_available": True,
                                                           "approval_count": 1, "approvers": ["lead"]})]
    summary = compliance.build_summary(scans)
    assert summary["total_changes"] == 2 and summary["merged"] == 1 and summary["approval_rate"] == 1.0
    pdf = compliance.render_pdf("Acme <Inc>", "2026-11-01 to 2026-11-30", summary,
                                [compliance.evidence_row(s) for s in scans])
    assert pdf.startswith(b"%PDF")
