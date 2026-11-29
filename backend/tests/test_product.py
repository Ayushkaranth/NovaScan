"""Tier 3: policy as code, notifications, onboarding checklist, Bitbucket, Azure DevOps."""
import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta

import httpx
import pytest
from bson import ObjectId

import main
from app.api.v1.endpoints.auth import get_current_user
from app.core import sessions
from app.core.config import settings
from app.models.user import User
from app.services import notifications, policy
from app.services.delivery import email_service
from conftest import auth, invite_and_join, make_org, new_client, register
from fakes import HttpRouter
from test_e2e_pr_flow import ORG, PROJECT, env, make_diff, seed  # noqa: F401  (env is a fixture)

API = "/api/v1"


# --- policy as code -------------------------------------------------------------

def test_policy_parse_and_validation_errors():
    parsed, errors = policy.parse("""
version: 1
merge_gate: {threshold: 5}
ignore_paths: ["docs/**", "*.md"]
rules: {disable: [sast.python.eval]}
sensitive_paths: [ledger/**]
""")
    assert errors == [] and parsed["threshold"] == 5 and parsed["disabled_rules"] == ["sast.python.eval"]
    _, errors = policy.parse("merge_gate: {threshold: 42}\nbogus: true\n")
    assert any("1 to 10" in e for e in errors) and any("bogus" in e for e in errors)
    _, errors = policy.parse("merge_gate: [unclosed")
    assert errors and "valid YAML" in errors[0]


def test_policy_precedence_and_org_cap():
    p = policy.effective({"max_threshold": 8, "ignore_paths": ["vendor/**"]}, {"merge_block_threshold": 6},
                         "merge_gate: {threshold: 10}\nignore_paths: [docs/**]\n")
    assert p.threshold == 8 and any("organization maximum" in e for e in p.errors)
    assert p.ignore_paths == ["vendor/**", "docs/**"] and p.sources == ["default", "organization", "project", "repository"]
    stricter = policy.effective({}, {"merge_block_threshold": 7}, "merge_gate: {threshold: 4}")
    assert stricter.threshold == 4
    locked = policy.effective({"allow_repo_config": False}, {}, "merge_gate: {enabled: false}")
    assert locked.merge_gate_enabled is True and "doesn't allow" in locked.errors[0]


@pytest.mark.parametrize("path,pattern,expected", [
    ("docs/a/b.md", "docs/**", True), ("src/docs/x.md", "docs/**", False), ("README.md", "*.md", True),
    ("a/b/README.md", "*.md", True), ("src/app.py", "src/*.py", True), ("src/x/app.py", "src/*.py", False),
    ("src/x/app.py", "src/**/*.py", True), ("src/app.py", "src/**/*.py", True), ("a/build/out.js", "build/", True),
    ("build/out.js", "build/", True),
])
def test_glob_matching(path, pattern, expected):
    assert policy.matches(path, [pattern]) is expected


def test_filter_diff_removes_ignored_files():
    diff = make_diff(False) + "diff --git a/docs/guide.md b/docs/guide.md\n--- a/docs/guide.md\n+++ b/docs/guide.md\n@@ -1 +1,2 @@\n x\n+password = 'hunter2'\n"
    kept, ignored = policy.filter_diff(diff, ["docs/**"])
    assert ignored == ["docs/guide.md"] and "hunter2" not in kept and "refund.py" in kept


def test_disabled_rules_never_hide_critical_findings():
    scan = {"findings": [{"rule_id": "r.low", "severity": "medium", "scanner": "sast"},
                         {"rule_id": "secret.stripe", "severity": "critical", "scanner": "secrets"}], "score_floor": 9}
    out = policy.apply_disabled_rules(scan, ["r.low", "secret.stripe"])
    assert out["findings"][0]["suppressed"] and not out["findings"][1].get("suppressed")
    assert out["score_floor"] == 9


async def test_repo_policy_changes_threshold_and_ignores_paths(env):
    """A .novascan.yml at the PR head lowers the threshold and keeps docs out of review."""
    from test_e2e_pr_flow import WEBHOOK_SECRET, pr_payload
    await seed(env["db"])
    http = env["http"]
    content = base64.b64encode(b"merge_gate: {threshold: 9}\nignore_paths: [docs/**]\n").decode()
    http.add("GET", r"api\.github\.com/repos/acme/api/contents/\.novascan\.yml", {"content": content, "size": 60})
    http.add("GET", r"api\.github\.com/repos/acme/api/pulls/7$",
             lambda r: httpx.Response(200, text=make_diff(False)))
    http.add("GET", r"github\.com/acme/api/pull/7\.diff", lambda r: httpx.Response(200, text=make_diff(False)))
    body = json.dumps(pr_payload()).encode()
    sig = "sha256=" + hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    async with env["client"](transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
        r = await client.post("/api/v1/webhooks/github/app", content=body, headers={
            "X-GitHub-Event": "pull_request", "X-Hub-Signature-256": sig, "X-GitHub-Delivery": "d-1",
            "Content-Type": "application/json"})
        assert r.json()["status"] == "accepted"
    scan = env["db"]["scans"].docs[-1]
    assert scan["policy"]["threshold"] == 9 and "repository" in scan["policy"]["sources"]
    check = HttpRouter.body(http.requests_to(r"/check-runs", "POST")[-1])
    assert check["conclusion"] == "success"  # score 8 < repo threshold 9


async def test_org_policy_api_and_validator(client, api_env):
    admin = await register(client, "admin@acme.io")
    await make_org(client, admin)
    bad = await client.put(f"{API}/organizations/me/policy", json={"content": "max_threshold: 99"}, headers=auth(admin))
    assert bad.status_code == 422
    ok = await client.put(f"{API}/organizations/me/policy", json={"content": "max_threshold: 7\nignore_paths: [vendor/**]"},
                          headers=auth(admin))
    assert ok.status_code == 200
    result = (await client.post(f"{API}/organizations/me/policy/validate",
                                json={"content": "merge_gate: {threshold: 9}"}, headers=auth(admin))).json()
    assert result["valid"] and result["effective"]["threshold"] == 7 and result["effective"]["ignore_paths"] == ["vendor/**"]


# --- notifications -------------------------------------------------------------------

@pytest.fixture
def outbox(monkeypatch):
    sent = []

    async def fake_send(to, subject, html, text):
        sent.append({"to": to, "subject": subject, "html": html, "text": text})
        return True
    monkeypatch.setattr(notifications, "send_email", fake_send)
    return sent


async def seed_org_people(db):
    org = str(ObjectId())
    await db["organizations"].insert_one({"_id": org, "name": "Acme"})
    people = [("admin@acme.io", "admin"), ("mgr@acme.io", "manager"), ("other-mgr@acme.io", "manager"),
              ("dev@acme.io", "employee"), ("hr@acme.io", "hr")]
    ids = {}
    for email, role in people:
        uid = str(ObjectId())
        ids[email] = uid
        await db["users"].insert_one({"_id": uid, "email": email, "role": role, "current_org_id": org})
    project = ObjectId()
    await db["projects"].insert_one({"_id": project, "organization_id": org, "name": "API",
                                     "manager_id": ids["mgr@acme.io"], "employee_ids": [ids["dev@acme.io"]]})
    return org, str(project), ids


async def test_high_risk_alert_goes_to_admins_and_project_managers(api_env, outbox):
    org, project, ids = await seed_org_people(api_env)
    scan_id = ObjectId()
    await api_env["scans"].insert_one({"_id": scan_id, "org_id": org, "project_id": project, "risk_score": 8, "repo": "acme/api",
                                       "pr_id": 4, "pr_title": "Rotate keys", "summary": "Touches auth", "timestamp": datetime.utcnow()})
    result = await notifications.send_high_risk_alert(api_env, str(scan_id))
    assert sorted(m["to"][0] for m in outbox) == ["admin@acme.io", "mgr@acme.io"] and result["sent"] == 2
    assert "Risk 8/10" in outbox[0]["subject"] and "unsubscribe" in outbox[0]["text"].lower()
    # The dev opts in, but with a higher bar.
    await api_env["users"].update_one({"_id": ids["dev@acme.io"]}, {"$set": {"notification_preferences": {"high_risk_email": True, "min_score": 9}}})
    outbox.clear()
    await notifications.send_high_risk_alert(api_env, str(scan_id))
    assert "dev@acme.io" not in [m["to"][0] for m in outbox]


async def test_weekly_digest_sends_once_per_week(api_env, outbox, monkeypatch):
    org, project, _ = await seed_org_people(api_env)
    now = datetime(2026, 11, 30, 9, 15)  # a Monday, 09:xx UTC
    await api_env["scans"].insert_one({"org_id": org, "risk_score": 9, "pr_id": 1, "repo": "acme/api", "pr_title": "<b>x</b>",
                                       "timestamp": now - timedelta(days=2), "check_run": {"conclusion": "failure"},
                                       "scanner_findings": [{"scanner": "secrets"}], "feedback": {"verdict": "useful"}})
    result = await notifications.send_weekly_digests(api_env, now=now)
    recipients = sorted(m["to"][0] for m in outbox)
    assert recipients == ["admin@acme.io", "hr@acme.io", "mgr@acme.io", "other-mgr@acme.io"] and result["orgs"] == 1
    assert "1 blocked" in outbox[0]["text"] and "&lt;b&gt;" in outbox[0]["html"]
    outbox.clear()
    await notifications.send_weekly_digests(api_env, now=now + timedelta(minutes=30))
    assert outbox == []
    assert (await notifications.send_weekly_digests(api_env, now=now + timedelta(days=1)))["skipped"] == "not digest time"


async def test_unsubscribe_link_and_preferences(client, api_env):
    token = await register(client, "admin@acme.io")
    await make_org(client, token)
    prefs = (await client.get(f"{API}/auth/me/notifications", headers=auth(token))).json()
    assert prefs["high_risk_email"] and prefs["weekly_digest"]
    user = await api_env["users"].find_one({"email": "admin@acme.io"})
    link = notifications.unsubscribe_url(user, "weekly_digest")
    r = await client.get(link.split("testserver")[-1] if "testserver" in link else "/api/v1/auth/unsubscribe?" + link.split("?", 1)[1])
    assert r.status_code == 200 and "unsubscribed" in r.text
    prefs = (await client.get(f"{API}/auth/me/notifications", headers=auth(token))).json()
    assert prefs["weekly_digest"] is False and prefs["high_risk_email"] is True
    r = await client.put(f"{API}/auth/me/notifications", json={"min_score": 9}, headers=auth(token))
    assert r.json()["min_score"] == 9


async def test_unsubscribe_rejects_other_tokens(client, api_env):
    await register(client, "a@acme.io")
    user = await api_env["users"].find_one({"email": "a@acme.io"})
    access = sessions.access_token_for(user, "sid")  # an access token is not an unsubscribe token
    r = await client.get(f"{API}/auth/unsubscribe", params={"token": access})
    assert r.status_code == 400


# --- onboarding checklist ---------------------------------------------------------------

async def test_checklist_tracks_real_progress(client, api_env):
    token = await register(client, "admin@acme.io")
    first = (await client.get(f"{API}/onboarding/checklist", headers=auth(token))).json()
    assert [s["id"] for s in first["steps"]] == ["create_org"]
    org_id = await make_org(client, token)
    steps = {s["id"]: s["done"] for s in (await client.get(f"{API}/onboarding/checklist", headers=auth(token))).json()["steps"]}
    assert not any(steps.values())
    await api_env["projects"].insert_one({"organization_id": org_id, "name": "API"})
    await api_env["scans"].insert_one({"org_id": org_id, "risk_score": 3, "check_run": {"conclusion": "success"}})
    await invite_and_join(client, token, "dev@acme.io")
    data = (await client.get(f"{API}/onboarding/checklist", headers=auth(token))).json()
    steps = {s["id"]: s["done"] for s in data["steps"]}
    assert steps["create_project"] and steps["first_scan"] and steps["merge_gate"] and steps["invite_team"]
    assert data["completed"] == 4
    assert (await client.post(f"{API}/onboarding/checklist/dismiss", headers=auth(token))).json()["dismissed"]


# --- Bitbucket ------------------------------------------------------------------------

def _admin_override():
    admin = User(_id="u1", email="admin@example.com", current_org_id=str(ORG), role="admin")
    main.app.dependency_overrides[get_current_user] = lambda: admin


async def test_bitbucket_pull_request_end_to_end(env):
    await seed(env["db"])
    http = env["http"]
    http.add("GET", r"api\.bitbucket\.org/2\.0/repositories/acme/api$",
             {"full_name": "acme/api", "links": {"html": {"href": "https://bitbucket.org/acme/api"}}})
    http.add("GET", r"/repositories/acme/api/pullrequests/5/diff", lambda r: httpx.Response(200, text=make_diff(True)))
    http.add("GET", r"/repositories/acme/api/src/abc123/", lambda r: httpx.Response(404))
    http.add("POST", r"/repositories/acme/api/commit/abc123/statuses/build", lambda r: httpx.Response(201, json={}))
    http.add("POST", r"/repositories/acme/api/pullrequests/5/comments$", lambda r: httpx.Response(201, json={"id": 31}))
    http.add("PUT", r"/repositories/acme/api/pullrequests/5/comments/31", lambda r: httpx.Response(200, json={"id": 31}))
    _admin_override()
    try:
        async with env["client"](transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
            info = (await client.post(f"/api/v1/bitbucket/projects/{PROJECT}/connect",
                                      json={"repository": "acme/api", "access_token": "bb-token-abcdef"})).json()
            stored = await env["db"]["oauth_connections"].find_one({"provider": "bitbucket"})
            assert "bb-token-abcdef" not in json.dumps(stored, default=str) and info["webhook_secret"] not in json.dumps(stored, default=str)
            event = {"pullrequest": {"id": 5, "title": "PAY-12: stop double refunds", "description": "",
                                     "author": {"nickname": "ayush"}, "source": {"branch": {"name": "hotfix/PAY-12"}, "commit": {"hash": "abc123"}},
                                     "links": {"html": {"href": "https://bitbucket.org/acme/api/pull-requests/5"}}},
                     "repository": {"full_name": "acme/api"}}
            body = json.dumps(event).encode()
            assert (await client.post(f"/api/v1/bitbucket/webhook/{PROJECT}", content=body, headers={
                "X-Event-Key": "pullrequest:created", "X-Hub-Signature": "sha256=bad", "Content-Type": "application/json"})).status_code == 401
            sig = "sha256=" + hmac.new(info["webhook_secret"].encode(), body, hashlib.sha256).hexdigest()
            ok = await client.post(f"/api/v1/bitbucket/webhook/{PROJECT}", content=body, headers={
                "X-Event-Key": "pullrequest:created", "X-Hub-Signature": sig, "X-Request-UUID": "u-1",
                "Content-Type": "application/json"})
            assert ok.json()["status"] == "accepted"
            scan = env["db"]["scans"].docs[-1]
            assert scan["provider"] == "bitbucket" and scan["risk_score"] == 9
            status = HttpRouter.body(http.requests_to(r"/statuses/build", "POST")[0])
            assert status["state"] == "FAILED" and status["key"] == "NOVASCAN-RISK-REVIEW"
            fp = await client.post(f"/api/v1/risks/{scan['_id']}/feedback", json={"verdict": "false_positive"})
            assert fp.status_code == 200
            assert HttpRouter.body(http.requests_to(r"/statuses/build", "POST")[-1])["state"] == "SUCCESSFUL"
            assert http.requests_to(r"/comments/31", "PUT")
    finally:
        main.app.dependency_overrides.clear()


# --- Azure DevOps ------------------------------------------------------------------------

async def test_azure_devops_pull_request_end_to_end(env):
    await seed(env["db"])
    http = env["http"]
    base = r"dev\.azure\.com/acme/Payments/_apis/git/repositories/"
    http.add("GET", base + r"api\?", {"id": "repo-guid", "name": "api", "webUrl": "https://dev.azure.com/acme/Payments/_git/api"})
    http.add("GET", base + r"repo-guid/pullRequests/9/iterations\?", {"value": [{"id": 1}, {"id": 2}]})
    http.add("GET", base + r"repo-guid/pullRequests/9/iterations/2/changes",
             {"changeEntries": [{"changeType": "edit", "item": {"path": "/src/payments/refund.py"}}]})

    def item(request):
        version = request.url.params.get("versionDescriptor.version")
        path = request.url.params.get("path")
        if path != "src/payments/refund.py":
            return httpx.Response(404)
        old = "def refund(order):\n    pass\n"
        new = f'STRIPE_KEY = "{"sk_live_" + "4eC39HqLyjWDarjtT1zdp7dc"}"\ndef refund(order):\n    stripe.Refund.create(charge=order.charge_id)\n'
        return httpx.Response(200, text=new if version == "src-sha" else old)
    http.add("GET", base + r"repo-guid/items", item)
    http.add("POST", base + r"repo-guid/pullRequests/9/statuses", lambda r: httpx.Response(201, json={"id": 1}))
    http.add("POST", base + r"repo-guid/pullRequests/9/threads\?", lambda r: httpx.Response(200, json={"id": 44}))
    http.add("PATCH", base + r"repo-guid/pullRequests/9/threads/44/comments/1", lambda r: httpx.Response(200, json={}))
    _admin_override()
    try:
        async with env["client"](transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
            info = (await client.post(f"/api/v1/azure-devops/projects/{PROJECT}/connect", json={
                "organization_url": "https://dev.azure.com/acme", "project": "Payments", "repository": "api",
                "access_token": "azure-pat-0123456789abcdef"})).json()
            assert info["repository"] == "Payments/api"
            event = {"id": "evt-1", "eventType": "git.pullrequest.created", "resource": {
                "pullRequestId": 9, "title": "PAY-12: stop double refunds", "status": "active",
                "createdBy": {"uniqueName": "ayush@acme.io"}, "sourceRefName": "refs/heads/hotfix/PAY-12",
                "lastMergeSourceCommit": {"commitId": "src-sha"}, "lastMergeTargetCommit": {"commitId": "tgt-sha"},
                "repository": {"id": "repo-guid"}}}
            wrong = base64.b64encode(b"novascan:nope").decode()
            assert (await client.post(f"/api/v1/azure-devops/webhook/{PROJECT}", json=event,
                                      headers={"Authorization": f"Basic {wrong}"})).status_code == 401
            good = base64.b64encode(f"novascan:{info['basic_auth_password']}".encode()).decode()
            ok = await client.post(f"/api/v1/azure-devops/webhook/{PROJECT}", json=event, headers={"Authorization": f"Basic {good}"})
            assert ok.json()["status"] == "accepted"
            scan = env["db"]["scans"].docs[-1]
            assert scan["provider"] == "azure_devops" and scan["risk_score"] >= 9  # live key in the computed diff
            assert any(f["scanner"] == "secrets" for f in scan["scanner_findings"])
            status = HttpRouter.body(http.requests_to(r"pullRequests/9/statuses", "POST")[0])
            assert status["state"] == "failed" and status["context"] == {"name": "risk-review", "genre": "novascan"}
            # Re-delivery of the same service hook event is ignored.
            again = await client.post(f"/api/v1/azure-devops/webhook/{PROJECT}", json=event, headers={"Authorization": f"Basic {good}"})
            assert again.json()["job_id"] == ok.json()["job_id"]
            assert len([s for s in env["db"]["scans"].docs if s["provider"] == "azure_devops"]) == 1
    finally:
        main.app.dependency_overrides.clear()


def test_azure_dates_with_seven_digit_fractions():
    from app.services.integration.azure_devops import parse_iso
    assert parse_iso("2026-11-29T10:11:12.1234567Z") == datetime(2026, 11, 29, 10, 11, 12, 123456)
