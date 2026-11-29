"""Tier 0 security: sessions, invites, privilege escalation, rate limits, secrets, key rotation."""
from datetime import datetime, timedelta

import pytest

import main
from app.core import crypto, totp
from app.core.config import DEV_ENCRYPTION_KEY, DEV_SECRET_KEY, Settings, settings
from conftest import PASSWORD, auth, invite_and_join, login, make_org, new_client, register

API = "/api/v1"


# --- sessions ---------------------------------------------------------------

async def test_access_token_requires_live_session(client, api_env):
    token = await register(client, "a@acme.io")
    assert (await client.get(f"{API}/auth/me", headers=auth(token))).status_code == 200
    r = await client.post(f"{API}/auth/logout", headers=auth(token))
    assert r.status_code == 200
    # Logout takes effect immediately, before the JWT expires.
    assert (await client.get(f"{API}/auth/me", headers=auth(token))).status_code == 401


async def test_refresh_rotates_and_detects_reuse(client, api_env):
    await register(client, "a@acme.io")
    old_cookie = client.cookies.get(settings.REFRESH_COOKIE_NAME)
    r = await client.post(f"{API}/auth/refresh")
    assert r.status_code == 200 and r.json()["access_token"]
    new_cookie = client.cookies.get(settings.REFRESH_COOKIE_NAME)
    assert new_cookie != old_cookie

    # Replaying the old refresh token after the grace period ends the session.
    sid = old_cookie.split(".")[0]
    await api_env["sessions"].update_one({"_id": sid}, {"$set": {"rotated_at": datetime.utcnow() - timedelta(minutes=5)}})
    async with new_client() as attacker:
        r = await attacker.post(f"{API}/auth/refresh", headers={"Cookie": f"{settings.REFRESH_COOKIE_NAME}={old_cookie}"})
        assert r.status_code == 401
    assert (await client.post(f"{API}/auth/refresh")).status_code == 401
    session = await api_env["sessions"].find_one({"_id": sid})
    assert session["revoked_reason"] == "refresh_token_reuse"


async def test_refresh_reuse_within_grace_is_allowed(client, api_env):
    """Two tabs refreshing at once must not log the user out."""
    await register(client, "a@acme.io")
    old_cookie = client.cookies.get(settings.REFRESH_COOKIE_NAME)
    assert (await client.post(f"{API}/auth/refresh")).status_code == 200
    async with new_client() as other_tab:
        r = await other_tab.post(f"{API}/auth/refresh", headers={"Cookie": f"{settings.REFRESH_COOKIE_NAME}={old_cookie}"})
        assert r.status_code == 200


async def test_legacy_tokens_without_session_are_rejected(client, api_env):
    from app.core import security
    await register(client, "a@acme.io")
    forged = security.create_access_token({"sub": "a@acme.io", "role": "admin"}, timedelta(minutes=5))
    assert (await client.get(f"{API}/auth/me", headers=auth(forged))).status_code == 401


async def test_password_change_revokes_other_sessions(client, api_env):
    token = await register(client, "a@acme.io")
    async with new_client() as laptop:
        other = (await login(laptop, "a@acme.io"))["access_token"]
    r = await client.post(f"{API}/auth/me/password", json={"current_password": PASSWORD, "new_password": "another-good-pass"},
                          headers=auth(token))
    assert r.status_code == 200
    assert (await client.get(f"{API}/auth/me", headers=auth(other))).status_code == 401
    assert (await client.get(f"{API}/auth/me", headers=auth(token))).status_code == 200


async def test_sessions_list_and_revoke_others(client, api_env):
    token = await register(client, "a@acme.io")
    async with new_client() as phone:
        await login(phone, "a@acme.io")
    listed = (await client.get(f"{API}/auth/sessions", headers=auth(token))).json()["sessions"]
    assert len(listed) == 2 and sum(s["current"] for s in listed) == 1
    assert (await client.post(f"{API}/auth/sessions/revoke-others", headers=auth(token))).json()["revoked"] == 1


# --- privilege escalation -----------------------------------------------------

async def test_users_list_requires_auth_and_is_tenant_scoped(client, api_env):
    assert (await client.get(f"{API}/auth/users/list")).status_code == 401
    admin = await register(client, "admin@acme.io")
    await make_org(client, admin)
    async with new_client() as other:
        stranger = await register(other, "x@other.io")
        await make_org(other, stranger, "Other")
        emails = [u["email"] for u in (await other.get(f"{API}/auth/users/list", headers=auth(stranger))).json()]
    assert emails == ["x@other.io"]


async def test_members_cannot_self_promote(client, api_env):
    admin = await register(client, "admin@acme.io")
    await make_org(client, admin)
    member = await invite_and_join(client, admin, "dev@acme.io")
    async with new_client() as mc:
        r = await mc.put(f"{API}/auth/update-role", json={"role": "hr"}, headers=auth(member))
        assert r.status_code == 403
    user = await api_env["users"].find_one({"email": "dev@acme.io"})
    assert user["role"] == "employee"


async def test_join_by_org_id_is_gone(client, api_env):
    admin = await register(client, "admin@acme.io")
    org_id = await make_org(client, admin)
    async with new_client() as attacker:
        token = await register(attacker, "evil@x.io")
        r = await attacker.post(f"{API}/organizations/join/{org_id}", json={"token": org_id[-6:], "role": "admin"},
                                headers=auth(token))
    assert r.status_code == 410
    assert (await api_env["users"].find_one({"email": "evil@x.io"})).get("current_org_id") is None


async def test_dev_login_disabled_by_default(client, api_env):
    await register(client, "a@acme.io")
    assert (await client.post(f"{API}/auth/dev-login", json={"email": "a@acme.io"})).status_code == 404


async def test_gmeet_requires_auth(client, api_env):
    assert (await client.post(f"{API}/gmeet/transcript", json={"transcript": "hi"})).status_code == 401


# --- invitations --------------------------------------------------------------

async def test_invite_lifecycle(client, api_env):
    admin = await register(client, "admin@acme.io")
    org_id = await make_org(client, admin)
    r = await client.post(f"{API}/organizations/invites", json={"email": "Dev@Acme.io", "role": "manager"},
                          headers=auth(admin))
    assert r.status_code == 200
    invite = r.json()
    token = invite["accept_url"].split("token=")[1]
    assert invite["status"] == "pending" and invite["email"] == "dev@acme.io"
    stored = await api_env["org_invites"].find_one({"email": "dev@acme.io"})
    assert token not in str(stored)  # only the hash is stored

    preview = (await client.get(f"{API}/organizations/invites/lookup", params={"token": token})).json()
    assert preview["organization_name"] == "Acme" and preview["role"] == "manager"
    assert preview["email_hint"].startswith("de") and "@acme.io" in preview["email_hint"]

    async with new_client() as wrong:
        t = await register(wrong, "someone@else.io")
        assert (await wrong.post(f"{API}/organizations/invites/accept", json={"token": token}, headers=auth(t))).status_code == 403

    async with new_client() as mc:
        t = await register(mc, "dev@acme.io")
        r = await mc.post(f"{API}/organizations/invites/accept", json={"token": token}, headers=auth(t))
        assert r.status_code == 200 and r.json()["role"] == "manager"
        assert (await mc.post(f"{API}/organizations/invites/accept", json={"token": token}, headers=auth(t))).status_code == 404
    user = await api_env["users"].find_one({"email": "dev@acme.io"})
    assert user["current_org_id"] == org_id and user["role"] == "manager"
    actions = [e["action"] for e in api_env["audit_logs"].docs]
    assert "member.invited" in actions and "member.joined" in actions


async def test_hr_cannot_invite_admin_and_employees_cannot_invite(client, api_env):
    admin = await register(client, "admin@acme.io")
    await make_org(client, admin)
    hr = await invite_and_join(client, admin, "hr@acme.io", role="hr")
    emp = await invite_and_join(client, admin, "emp@acme.io")
    async with new_client() as c:
        assert (await c.post(f"{API}/organizations/invites", json={"email": "x@acme.io", "role": "admin"},
                             headers=auth(hr))).status_code == 403
        assert (await c.post(f"{API}/organizations/invites", json={"email": "x@acme.io", "role": "employee"},
                             headers=auth(hr))).status_code == 200
        assert (await c.post(f"{API}/organizations/invites", json={"email": "y@acme.io", "role": "employee"},
                             headers=auth(emp))).status_code == 403


async def test_revoked_invite_cannot_be_used(client, api_env):
    admin = await register(client, "admin@acme.io")
    await make_org(client, admin)
    invite = (await client.post(f"{API}/organizations/invites", json={"email": "dev@acme.io"}, headers=auth(admin))).json()
    assert (await client.delete(f"{API}/organizations/invites/{invite['id']}", headers=auth(admin))).status_code == 200
    token = invite["accept_url"].split("token=")[1]
    assert (await client.get(f"{API}/organizations/invites/lookup", params={"token": token})).status_code == 404


async def test_removed_member_loses_access_immediately(client, api_env):
    admin = await register(client, "admin@acme.io")
    await make_org(client, admin)
    admin = (await login(client, "admin@acme.io"))["access_token"]
    member = await invite_and_join(client, admin, "dev@acme.io")
    user = await api_env["users"].find_one({"email": "dev@acme.io"})
    assert (await client.delete(f"{API}/organizations/members/{user['_id']}", headers=auth(admin))).status_code == 200
    async with new_client() as mc:
        assert (await mc.get(f"{API}/auth/me", headers=auth(member))).status_code == 401


async def test_owner_cannot_be_removed_or_demoted(client, api_env):
    admin = await register(client, "owner@acme.io")
    await make_org(client, admin)
    admin = (await login(client, "owner@acme.io"))["access_token"]
    second = await invite_and_join(client, admin, "admin2@acme.io", role="admin")
    owner = await api_env["users"].find_one({"email": "owner@acme.io"})
    async with new_client() as c:
        assert (await c.delete(f"{API}/organizations/members/{owner['_id']}", headers=auth(second))).status_code == 400
        assert (await c.put(f"{API}/organizations/members/{owner['_id']}", json={"role": "employee"},
                            headers=auth(second))).status_code == 400


async def test_viewer_is_read_only(client, api_env):
    admin = await register(client, "admin@acme.io")
    await make_org(client, admin)
    viewer = await invite_and_join(client, admin, "auditor@acme.io", role="viewer")
    async with new_client() as c:
        assert (await c.get(f"{API}/organizations/me", headers=auth(viewer))).status_code == 200
        r = await c.post(f"{API}/organizations/invites", json={"email": "x@acme.io"}, headers=auth(viewer))
        assert r.status_code == 403 and r.json()["detail"]["code"] == "read_only"
        # Viewers can still manage their own account.
        assert (await c.post(f"{API}/auth/mfa/setup", headers=auth(viewer))).status_code == 200


# --- rate limiting --------------------------------------------------------------

async def test_login_lockout_after_repeated_failures(client, api_env, monkeypatch):
    monkeypatch.setattr(settings, "LOGIN_MAX_FAILURES", 3)
    await register(client, "a@acme.io")
    for _ in range(3):
        assert (await client.post(f"{API}/auth/login", json={"email": "a@acme.io", "password": "wrong-pass"})).status_code == 401
    r = await client.post(f"{API}/auth/login", json={"email": "a@acme.io", "password": PASSWORD})
    assert r.status_code == 429 and "Retry-After" in r.headers


async def test_global_ip_limit(client, api_env, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_IP_PER_MINUTE", 3)
    codes = [(await client.get("/")).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[-1] == 429


# --- MFA ------------------------------------------------------------------------

async def test_mfa_enrolment_and_login_challenge(client, api_env):
    token = await register(client, "a@acme.io")
    secret = (await client.post(f"{API}/auth/mfa/setup", headers=auth(token))).json()["secret"]
    import time
    code = totp.code_at(secret, int(time.time() // 30))
    r = await client.post(f"{API}/auth/mfa/enable", json={"code": code}, headers=auth(token))
    assert r.status_code == 200
    recovery = r.json()["recovery_codes"]
    assert len(recovery) == 10

    async with new_client() as c:
        first = (await c.post(f"{API}/auth/login", json={"email": "a@acme.io", "password": PASSWORD})).json()
        assert first["mfa_required"] and "access_token" not in first
        # The code just used to enable MFA can't be replayed.
        assert (await c.post(f"{API}/auth/mfa/verify", json={"mfa_token": first["mfa_token"], "code": code})).status_code == 401
        r = await c.post(f"{API}/auth/mfa/verify", json={"mfa_token": first["mfa_token"], "code": recovery[0]})
        assert r.status_code == 200 and r.json()["access_token"]
        # Recovery codes are single use.
        again = (await c.post(f"{API}/auth/login", json={"email": "a@acme.io", "password": PASSWORD})).json()
        assert (await c.post(f"{API}/auth/mfa/verify", json={"mfa_token": again["mfa_token"], "code": recovery[0]})).status_code == 401


def test_totp_matches_rfc6238_vector():
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp.code_at(secret, 59 // 30) == "287082"
    assert totp.verify(secret, "287082", at=59) == 1
    assert totp.verify(secret, "287082", at=59, last_counter=1) is None


# --- configuration & encryption ---------------------------------------------------

def test_production_refuses_dev_secrets():
    s = Settings(ENVIRONMENT="production", SECRET_KEY=DEV_SECRET_KEY, ENCRYPTION_SECRET_KEY=DEV_ENCRYPTION_KEY)
    assert s.is_production and len(s.security_problems()) == 2
    good = Settings(ENVIRONMENT="production", SECRET_KEY="s" * 40, ENCRYPTION_SECRET_KEY="e" * 40)
    assert good.security_problems() == []


def test_https_base_url_without_environment_counts_as_production():
    assert Settings(ENVIRONMENT="development", BASE_URL="https://novascan-backend.onrender.com").is_production
    assert not Settings(ENVIRONMENT="development", BASE_URL="http://localhost:8000").is_production
    assert not Settings(ENVIRONMENT="staging", BASE_URL="https://staging.example.com").is_production


def test_startup_check_raises(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "SECRET_KEY", DEV_SECRET_KEY)
    with pytest.raises(RuntimeError):
        main.check_production_config()


def test_key_rotation_reads_old_values_and_reencrypts(monkeypatch):
    monkeypatch.setattr(settings, "ENCRYPTION_SECRET_KEY", "old-key-" + "o" * 32)
    monkeypatch.setattr(settings, "ENCRYPTION_PREVIOUS_KEYS", None)
    old_v2 = crypto.encrypt_key("sk-live-123")
    legacy = "a256gcm_" + old_v2.split(":", 2)[2]  # same payload in the pre-key-id format
    monkeypatch.setattr(settings, "ENCRYPTION_SECRET_KEY", "new-key-" + "n" * 32)
    monkeypatch.setattr(settings, "ENCRYPTION_PREVIOUS_KEYS", "old-key-" + "o" * 32)
    assert crypto.decrypt_key(old_v2) == "sk-live-123"
    assert crypto.decrypt_key(legacy) == "sk-live-123"
    assert crypto.needs_rotation(old_v2) and crypto.needs_rotation(legacy)
    rotated, changed = crypto.reencrypt(old_v2)
    assert changed and not crypto.needs_rotation(rotated)
    monkeypatch.setattr(settings, "ENCRYPTION_PREVIOUS_KEYS", None)
    assert crypto.decrypt_key(rotated) == "sk-live-123"
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_key(old_v2)


async def test_rotation_script_walks_nested_documents(api_env, monkeypatch):
    import importlib.util
    import os
    monkeypatch.setattr(settings, "ENCRYPTION_SECRET_KEY", "old-key-" + "o" * 32)
    enc = crypto.encrypt_key("xoxb-secret")
    await api_env["oauth_connections"].insert_one({"providers": {"slack": {"bot_token": enc, "team": "T1"}}})
    monkeypatch.setattr(settings, "ENCRYPTION_SECRET_KEY", "new-key-" + "n" * 32)
    monkeypatch.setattr(settings, "ENCRYPTION_PREVIOUS_KEYS", "old-key-" + "o" * 32)
    path = os.path.join(os.path.dirname(__file__), "..", "scripts", "rotate_encryption_key.py")
    spec = importlib.util.spec_from_file_location("rotate", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert await mod.run(api_env, apply=False) == (1, 0)
    assert await mod.run(api_env, apply=True) == (1, 0)
    assert await mod.run(api_env, apply=True) == (0, 0)
    doc = api_env["oauth_connections"].docs[0]
    assert crypto.decrypt_key(doc["providers"]["slack"]["bot_token"]) == "xoxb-secret"
