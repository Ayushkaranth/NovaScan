"""Shared fixtures: the real FastAPI app over an in-memory database."""
import httpx
import pytest
from bson import ObjectId

import main
from app.core import database, ratelimit
from app.core.config import settings
from fakes import FakeDB

PASSWORD = "correct-horse-battery"


@pytest.fixture
def api_env(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(database.db, "db", db)
    monkeypatch.setattr(database, "redis_client", None)
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://app.novascan.test")
    monkeypatch.setattr(settings, "RESEND_API_KEY", None)
    monkeypatch.setattr(settings, "BREVO_API_KEY", None)
    monkeypatch.setattr(settings, "SMTP_HOST", None)
    monkeypatch.setattr(settings, "JOBS_EAGER", True)
    ratelimit.reset_local()
    yield db
    ratelimit.reset_local()


@pytest.fixture
async def client(api_env):
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as c:
        yield c


def new_client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="https://testserver")


async def register(c, email, password=PASSWORD, name="Test User"):
    r = await c.post("/api/v1/auth/register", json={"email": email, "password": password, "full_name": name})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


async def make_org(c, token, name="Acme"):
    r = await c.post("/api/v1/organizations/", json={"name": name, "slug": name.lower()}, headers=auth(token))
    assert r.status_code == 200, r.text
    org_id = r.json()["_id"]
    # Role changes are written to the DB; a fresh login picks them up in the token.
    return org_id


async def login(c, email, password=PASSWORD):
    r = await c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


async def invite_and_join(admin_client, admin_token, member_email, role="employee"):
    r = await admin_client.post("/api/v1/organizations/invites", json={"email": member_email, "role": role},
                                headers=auth(admin_token))
    assert r.status_code == 200, r.text
    token = r.json()["accept_url"].split("token=")[1]
    async with new_client() as mc:
        member_token = await register(mc, member_email)
        r = await mc.post("/api/v1/organizations/invites/accept", json={"token": token}, headers=auth(member_token))
        assert r.status_code == 200, r.text
        return r.json()["access_token"]


def oid():
    return str(ObjectId())
