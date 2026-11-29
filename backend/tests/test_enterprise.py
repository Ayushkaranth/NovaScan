"""Tier 1: SSO (OIDC), org MFA policy, audit log, API keys + public API, data controls."""
import io
import json
import time
import zipfile
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from bson import ObjectId
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwk, jwt

from app.api.v1.endpoints import sso
from app.core import totp
from app.core.config import settings
from app.services import data_lifecycle
from conftest import PASSWORD, auth, invite_and_join, login, make_org, new_client, register
from fakes import HttpRouter

API = "/api/v1"
ISSUER = "https://idp.example.com"


async def admin_with_org(client, email="admin@acme.io", name="Acme"):
    token = await register(client, email)
    org_id = await make_org(client, token, name)
    return token, org_id


# --- SSO ------------------------------------------------------------------------

@pytest.fixture
def idp(monkeypatch):
    sso.clear_caches()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public = jwk.construct(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                         serialization.PublicFormat.SubjectPublicKeyInfo), "RS256").to_dict()
    public.update({"kid": "k1", "use": "sig", "alg": "RS256"})
    state = {"claims": {}, "token_requests": []}
    router = HttpRouter()
    router.add("GET", r"idp\.example\.com/\.well-known/openid-configuration", {
        "issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/jwks"})
    router.add("GET", r"idp\.example\.com/jwks", {"keys": [public]})

    def token(request):
        state["token_requests"].append(parse_qs(request.content.decode()))
        claims = {"iss": ISSUER, "aud": "novascan-client", "iat": int(time.time()), "exp": int(time.time()) + 300,
                  **state["claims"]}
        return httpx.Response(200, json={"id_token": jwt.encode(claims, pem.decode(), algorithm="RS256", headers={"kid": "k1"})})
    router.add("POST", r"idp\.example\.com/token", token)
    return router, state


async def configure_sso(client, admin, **overrides):
    body = {"issuer": ISSUER, "client_id": "novascan-client", "client_secret": "s3cret", "allowed_domains": ["acme.io"],
            "enforced": False, **overrides}
    r = await client.put(f"{API}/sso/config", json=body, headers=auth(admin))
    assert r.status_code == 200, r.text
    return r.json()


async def sso_login(client, org_id, state, claims):
    r = await client.get(f"{API}/auth/sso/start", params={"org": org_id, "next": "/dashboard/risks"})
    assert r.status_code == 302
    params = parse_qs(urlparse(r.headers["location"]).query)
    assert params["code_challenge_method"] == ["S256"]
    state["claims"] = {"nonce": params["nonce"][0], "email_verified": True, **claims}
    r = await client.get(f"{API}/auth/sso/callback", params={"code": "idp-code", "state": params["state"][0]})
    assert r.status_code == 302
    return urlparse(r.headers["location"])


async def test_sso_login_provisions_member(client, api_env, idp, monkeypatch):
    router, state = idp
    admin, org_id = await admin_with_org(client)
    router.install(monkeypatch)
    cfg = await configure_sso(client, admin)
    assert cfg["has_client_secret"] and "client_secret" not in cfg
    stored = (await api_env["organizations"].find_one({"_id": org_id}))["sso"]["client_secret"]
    assert stored.startswith("v2:")  # encrypted at rest

    disc = (await client.get(f"{API}/auth/sso/discover", params={"email": "new.dev@acme.io"})).json()
    assert disc["sso"] and disc["organization_name"] == "Acme"

    dest = await sso_login(client, org_id, state, {"sub": "u-123", "email": "New.Dev@acme.io", "name": "New Dev"})
    q = parse_qs(dest.query)
    assert dest.path == "/auth/sso/complete" and q["next"] == ["/dashboard/risks"]
    assert state["token_requests"][0]["code_verifier"][0]  # PKCE verifier sent
    r = await client.post(f"{API}/auth/sso/exchange", json={"code": q["code"][0]})
    assert r.status_code == 200
    me = (await client.get(f"{API}/auth/me", headers=auth(r.json()["access_token"]))).json()
    assert me["email"] == "new.dev@acme.io" and me["current_org_id"] == org_id and me["role"] == "employee"
    # The one-time code can't be replayed.
    assert (await client.post(f"{API}/auth/sso/exchange", json={"code": q["code"][0]})).status_code == 401


async def test_sso_rejects_bad_nonce_and_wrong_domain(client, api_env, idp, monkeypatch):
    router, state = idp
    admin, org_id = await admin_with_org(client)
    router.install(monkeypatch)
    await configure_sso(client, admin)

    r = await client.get(f"{API}/auth/sso/start", params={"org": org_id})
    st = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    state["claims"] = {"nonce": "attacker", "email": "x@acme.io", "sub": "1"}
    r = await client.get(f"{API}/auth/sso/callback", params={"code": "c", "state": st})
    assert "error" in parse_qs(urlparse(r.headers["location"]).query)
    # State is single use.
    r = await client.get(f"{API}/auth/sso/callback", params={"code": "c", "state": st})
    assert "expired" in parse_qs(urlparse(r.headers["location"]).query)["error"][0]

    dest = await sso_login(client, org_id, state, {"sub": "2", "email": "x@evil.io"})
    assert "domain" in parse_qs(dest.query)["error"][0]
    assert await api_env["users"].find_one({"email": "x@evil.io"}) is None


async def test_enforced_sso_blocks_password_login_except_owner(client, api_env, idp, monkeypatch):
    router, state = idp
    admin, _ = await admin_with_org(client, "owner@acme.io")
    await invite_and_join(client, admin, "dev@acme.io")
    router.install(monkeypatch)
    await configure_sso(client, admin, enforced=True)
    r = await client.post(f"{API}/auth/login", json={"email": "dev@acme.io", "password": PASSWORD})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "sso_required"
    # The owner keeps password access so a broken IdP can't lock everyone out.
    assert (await client.post(f"{API}/auth/login", json={"email": "owner@acme.io", "password": PASSWORD})).status_code == 200


async def test_only_admins_configure_sso(client, api_env):
    admin, _ = await admin_with_org(client)
    hr = await invite_and_join(client, admin, "hr@acme.io", role="hr")
    async with new_client() as c:
        assert (await c.get(f"{API}/sso/config", headers=auth(hr))).status_code == 403


# --- org MFA policy -----------------------------------------------------------------

async def test_required_mfa_gates_password_users_until_enrolled(client, api_env):
    admin, _ = await admin_with_org(client)
    member = await invite_and_join(client, admin, "dev@acme.io")
    # Admin must have MFA before requiring it.
    assert (await client.put(f"{API}/organizations/me/security", json={"require_mfa": True}, headers=auth(admin))).status_code == 400
    secret = (await client.post(f"{API}/auth/mfa/setup", headers=auth(admin))).json()["secret"]
    await client.post(f"{API}/auth/mfa/enable", json={"code": totp.code_at(secret, int(time.time() // 30))}, headers=auth(admin))
    assert (await client.put(f"{API}/organizations/me/security", json={"require_mfa": True}, headers=auth(admin))).status_code == 200

    async with new_client() as c:
        body = await login(c, "dev@acme.io")
        assert body["mfa_setup_required"]
        token = body["access_token"]
        r = await c.get(f"{API}/organizations/me", headers=auth(token))
        assert r.status_code == 403 and r.json()["detail"]["code"] == "mfa_setup_required"
        s = (await c.post(f"{API}/auth/mfa/setup", headers=auth(token))).json()["secret"]
        assert (await c.post(f"{API}/auth/mfa/enable", json={"code": totp.code_at(s, int(time.time() // 30))},
                             headers=auth(token))).status_code == 200
        assert (await c.get(f"{API}/organizations/me", headers=auth(token))).status_code == 200
        # Can't turn MFA off while the org requires it.
        assert (await c.post(f"{API}/auth/mfa/disable", json={"code": "000000"}, headers=auth(token))).status_code == 400


# --- audit log --------------------------------------------------------------------

async def test_audit_log_lists_filters_and_exports(client, api_env):
    admin, org_id = await admin_with_org(client)
    await invite_and_join(client, admin, "dev@acme.io")
    page = (await client.get(f"{API}/audit/", headers=auth(admin))).json()
    actions = [e["action"] for e in page["entries"]]
    assert "member.invited" in actions and "member.joined" in actions
    assert all(e["ip"] for e in page["entries"] if e["action"] == "member.invited")
    only = (await client.get(f"{API}/audit/", params={"action": "member."}, headers=auth(admin))).json()["entries"]
    assert only and all(e["action"].startswith("member.") for e in only)
    small = (await client.get(f"{API}/audit/", params={"limit": 1}, headers=auth(admin))).json()
    assert len(small["entries"]) == 1 and small["next_cursor"]
    nxt = (await client.get(f"{API}/audit/", params={"limit": 1, "cursor": small["next_cursor"]}, headers=auth(admin))).json()
    assert nxt["entries"][0]["id"] != small["entries"][0]["id"]
    csv_resp = await client.get(f"{API}/audit/export", headers=auth(admin))
    assert csv_resp.status_code == 200 and "member.invited" in csv_resp.text
    # Other tenants never see this org's log.
    async with new_client() as other:
        t, _ = await admin_with_org(other, "x@other.io", "Other")
        entries = (await other.get(f"{API}/audit/", headers=auth(t))).json()["entries"]
        assert all(e["action"] != "member.invited" for e in entries)


async def test_audit_redacts_secrets():
    from app.services.audit import _clean
    cleaned = _clean({"client_secret": "x", "nested": {"api_key": "k", "token_count": 3}, "key_prefix": "ab"})
    assert cleaned["client_secret"] == "[redacted]" and cleaned["nested"]["api_key"] == "[redacted]"
    assert cleaned["nested"]["token_count"] == 3 and cleaned["key_prefix"] == "ab"


async def test_employees_cannot_read_audit_log(client, api_env):
    admin, _ = await admin_with_org(client)
    emp = await invite_and_join(client, admin, "dev@acme.io")
    async with new_client() as c:
        assert (await c.get(f"{API}/audit/", headers=auth(emp))).status_code == 403


# --- API keys & public API -------------------------------------------------------------

async def seed_scans(db, org_id, n=3):
    project = {"_id": ObjectId(), "organization_id": org_id, "name": "API", "repo_owner": "acme", "repo_name": "api",
               "settings": {"merge_block_threshold": 7}}
    await db["projects"].insert_one(project)
    for i in range(n):
        await db["scans"].insert_one({
            "_id": ObjectId(), "org_id": org_id, "project_id": str(project["_id"]), "repo": "acme/api", "pr_id": i + 1,
            "pr_title": f"PR {i}", "risk_score": 3 + i * 3, "timestamp": datetime.utcnow() - timedelta(hours=n - i),
            "scanner_counts": {"high": i}, "scanner_findings": [{"scanner": "sast", "rule_id": "r1", "severity": "high",
                                                                  "file": "a.py", "line": 3, "snippet": "SECRET"}],
        })
    return str(project["_id"])


async def test_api_key_lifecycle_and_public_api(client, api_env):
    admin, org_id = await admin_with_org(client)
    await seed_scans(api_env, org_id)
    r = await client.post(f"{API}/api-keys/", json={"name": "SIEM", "scopes": ["scans:read", "feedback:write"]},
                          headers=auth(admin))
    assert r.status_code == 200
    created = r.json()
    raw = created["key"]
    assert raw.startswith("nsk_") and raw not in json.dumps((await api_env["api_keys"].find_one({}))
                                                             , default=str)
    key_headers = {"Authorization": f"Bearer {raw}"}

    me = (await client.get(f"{API}/public/me", headers=key_headers)).json()
    assert me["organization"]["id"] == org_id and me["scopes"] == ["feedback:write", "scans:read"]
    page = (await client.get(f"{API}/public/scans", params={"limit": 2}, headers=key_headers)).json()
    assert len(page["data"]) == 2 and page["next_cursor"]
    assert page["data"][0]["pr_number"] == 3  # newest first
    rest = (await client.get(f"{API}/public/scans", params={"cursor": page["next_cursor"]}, headers=key_headers)).json()
    assert [s["pr_number"] for s in rest["data"]] == [1] and rest["next_cursor"] is None
    high = (await client.get(f"{API}/public/scans", params={"min_score": 7}, headers={"X-API-Key": raw})).json()
    assert [s["risk_score"] for s in high["data"]] == [9]

    detail = (await client.get(f"{API}/public/scans/{page['data'][0]['id']}", headers=key_headers)).json()
    assert detail["scanner_findings"][0]["rule_id"] == "r1" and "snippet" not in detail["scanner_findings"][0]
    fb = await client.post(f"{API}/public/scans/{page['data'][0]['id']}/feedback", json={"verdict": "false_positive"},
                           headers=key_headers)
    assert fb.status_code == 200

    # Missing scope, bad key, revoked key.
    assert (await client.get(f"{API}/public/projects", headers=key_headers)).status_code == 403
    assert (await client.get(f"{API}/public/scans", headers={"Authorization": "Bearer nsk_deadbeef_nope"})).status_code == 401
    assert (await client.delete(f"{API}/api-keys/{created['id']}", headers=auth(admin))).status_code == 200
    assert (await client.get(f"{API}/public/scans", headers=key_headers)).status_code == 401
    actions = [e["action"] for e in api_env["audit_logs"].docs]
    assert {"api_key.created", "api_key.revoked", "scan.feedback"} <= set(actions)


async def test_api_keys_are_tenant_isolated(client, api_env):
    admin, org_id = await admin_with_org(client)
    raw = (await client.post(f"{API}/api-keys/", json={"name": "k", "scopes": ["scans:read"]}, headers=auth(admin))).json()["key"]
    other_org = str(ObjectId())
    await seed_scans(api_env, other_org, n=1)
    other_scan = str(api_env["scans"].docs[0]["_id"])
    h = {"Authorization": f"Bearer {raw}"}
    assert (await client.get(f"{API}/public/scans", headers=h)).json()["data"] == []
    assert (await client.get(f"{API}/public/scans/{other_scan}", headers=h)).status_code == 404


async def test_expired_api_key_rejected(client, api_env):
    admin, _ = await admin_with_org(client)
    raw = (await client.post(f"{API}/api-keys/", json={"name": "k", "scopes": ["scans:read"]}, headers=auth(admin))).json()["key"]
    await api_env["api_keys"].update_one({}, {"$set": {"expires_at": datetime.utcnow() - timedelta(days=1)}})
    assert (await client.get(f"{API}/public/me", headers={"Authorization": f"Bearer {raw}"})).status_code == 401


async def test_only_admins_manage_api_keys(client, api_env):
    admin, _ = await admin_with_org(client)
    mgr = await invite_and_join(client, admin, "m@acme.io", role="manager")
    async with new_client() as c:
        assert (await c.post(f"{API}/api-keys/", json={"name": "k", "scopes": ["scans:read"]},
                             headers=auth(mgr))).status_code == 403


# --- data controls ----------------------------------------------------------------

async def test_org_export_excludes_secrets(client, api_env):
    admin, org_id = await admin_with_org(client)
    await seed_scans(api_env, org_id, n=1)
    await api_env["oauth_connections"].insert_one({"org_id": org_id, "provider": "slack", "bot_token": "v2:x:y"})
    r = await client.post(f"{API}/organizations/me/export", headers=auth(admin))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(archive.namelist())
    assert {"manifest.json", "organization.json", "members.json", "scans.json"} <= names
    assert "oauth_connections.json" not in names and "sessions.json" not in names
    members = json.loads(archive.read("members.json"))
    assert members[0]["hashed_password"] == "[redacted]"


async def test_retention_deletes_old_scans(client, api_env):
    admin, org_id = await admin_with_org(client)
    await seed_scans(api_env, org_id, n=2)
    api_env["scans"].docs[0]["timestamp"] = datetime.utcnow() - timedelta(days=40)
    r = await client.put(f"{API}/organizations/me/data-settings", json={"retention_days": 30}, headers=auth(admin))
    assert r.status_code == 200 and r.json()["retention_days"] == 30
    deleted = await data_lifecycle.apply_retention(api_env)
    assert deleted["scans"] == 1 and len(api_env["scans"].docs) == 1


async def test_owner_deletes_organization(client, api_env):
    admin, org_id = await admin_with_org(client)
    member = await invite_and_join(client, admin, "dev@acme.io")
    await seed_scans(api_env, org_id)
    assert (await client.request("DELETE", f"{API}/organizations/me", json={"confirm_name": "wrong"},
                                 headers=auth(admin))).status_code == 400
    r = await client.request("DELETE", f"{API}/organizations/me", json={"confirm_name": "Acme"}, headers=auth(admin))
    assert r.status_code == 200
    assert not api_env["scans"].docs and not api_env["projects"].docs and not api_env["organizations"].docs
    dev = await api_env["users"].find_one({"email": "dev@acme.io"})
    assert dev.get("current_org_id") is None
    async with new_client() as c:
        assert (await c.get(f"{API}/auth/me", headers=auth(member))).status_code == 401
    assert api_env["org_deletions"].docs[0]["name"] == "Acme"


async def test_user_can_export_and_delete_account(client, api_env):
    admin, _ = await admin_with_org(client)
    member = await invite_and_join(client, admin, "dev@acme.io")
    async with new_client() as c:
        data = (await c.get(f"{API}/auth/me/export", headers=auth(member))).json()
        assert data["profile"]["email"] == "dev@acme.io" and data["profile"]["hashed_password"] == "[redacted]"
        r = await c.request("DELETE", f"{API}/auth/me", json={"confirm_email": "dev@acme.io"}, headers=auth(member))
        assert r.status_code == 200
    assert await api_env["users"].find_one({"email": "dev@acme.io"}) is None
    # Owners must hand over or delete the org first.
    r = await client.request("DELETE", f"{API}/auth/me", json={"confirm_email": "admin@acme.io"}, headers=auth(admin))
    assert r.status_code == 400


async def test_employees_cannot_change_ai_provider(client, api_env):
    admin, _ = await admin_with_org(client)
    emp = await invite_and_join(client, admin, "dev@acme.io")
    async with new_client() as c:
        r = await c.post(f"{API}/settings/byok", json={"provider": "openai", "api_key": "sk-evil"}, headers=auth(emp))
        assert r.status_code == 403
