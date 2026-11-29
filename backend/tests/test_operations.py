"""Tier 2: job queue, schedules, migrations, indexes, health, metrics, status, logging."""
import json
import logging
from datetime import datetime, timedelta

import pytest
from bson import ObjectId

from app.core import migrations
from app.core.config import settings
from app.core.indexes import INDEXES, ensure_indexes
from app.core.logging_config import ContextFilter, JsonFormatter
from app.core.request_context import request_id_var
from app.services import jobs
from conftest import auth, invite_and_join, make_org, new_client, register

API = "/api/v1"
calls = []


@jobs.job("test.flaky", max_attempts=3, timeout=5)
async def _flaky(payload):
    calls.append(payload)
    if payload.get("fail_times", 0) >= len([c for c in calls if c.get("id") == payload.get("id")]):
        raise RuntimeError("boom")
    return {"ok": True}


@pytest.fixture
def lazy_jobs(api_env, monkeypatch):
    monkeypatch.setattr(settings, "JOBS_EAGER", False)
    calls.clear()
    return api_env


async def make_due(db):
    for doc in db["jobs"].docs:
        if doc["status"] == "queued":
            doc["run_at"] = datetime.utcnow() - timedelta(seconds=1)


async def test_job_retries_with_backoff_then_succeeds(lazy_jobs):
    db = lazy_jobs
    job_id = await jobs.enqueue("test.flaky", {"id": "a", "fail_times": 2})
    assert await jobs.run_once(db) == "retry"
    doc = await db["jobs"].find_one({"_id": ObjectId(job_id)})
    assert doc["status"] == "queued" and doc["run_at"] > datetime.utcnow() and "boom" in doc["last_error"]
    assert await jobs.run_once(db) is None  # not due yet: backoff is respected
    await make_due(db)
    assert await jobs.run_once(db) == "retry"
    await make_due(db)
    assert await jobs.run_once(db) == "succeeded"
    doc = await db["jobs"].find_one({"_id": ObjectId(job_id)})
    assert doc["attempts"] == 3 and len(doc["errors"]) == 2 and doc["result"] == {"ok": True}


async def test_job_dead_letters_and_can_be_replayed(lazy_jobs):
    db = lazy_jobs
    job_id = await jobs.enqueue("test.flaky", {"id": "b", "fail_times": 99})
    outcomes = []
    for _ in range(3):
        await make_due(db)
        outcomes.append(await jobs.run_once(db))
    assert outcomes == ["retry", "retry", "dead"]
    assert (await db["jobs"].find_one({"_id": ObjectId(job_id)}))["status"] == "dead"
    assert await jobs.retry(db, job_id, actor="admin@acme.io")
    doc = await db["jobs"].find_one({"_id": ObjectId(job_id)})
    assert doc["status"] == "queued" and doc["attempts"] == 0 and doc["replays"][0]["by"] == "admin@acme.io"


async def test_idempotency_key_deduplicates_webhook_redeliveries(lazy_jobs):
    first = await jobs.enqueue("test.flaky", {"id": "c"}, idempotency_key="delivery-1")
    second = await jobs.enqueue("test.flaky", {"id": "c"}, idempotency_key="delivery-1")
    assert first == second and len(lazy_jobs["jobs"].docs) == 1


async def test_expired_lease_is_reclaimed(lazy_jobs):
    """A worker that died mid-job must not lose the job."""
    db = lazy_jobs
    job_id = await jobs.enqueue("test.flaky", {"id": "d"})
    doc = db["jobs"].docs[0]
    doc.update(status="running", attempts=1, lease_until=datetime.utcnow() - timedelta(seconds=1))
    assert await jobs.run_once(db) == "succeeded"
    assert (await db["jobs"].find_one({"_id": ObjectId(job_id)}))["attempts"] == 2


async def test_schedules_fire_once_per_window(lazy_jobs):
    db = lazy_jobs
    jobs.schedule("test-every-minute", "test.flaky", every_seconds=60, payload={"id": "sched"})
    try:
        now = datetime.utcnow()
        assert "test-every-minute" in await jobs.run_schedules(db, now)
        assert "test-every-minute" not in await jobs.run_schedules(db, now)  # second replica, same tick
        assert "test-every-minute" in await jobs.run_schedules(db, now + timedelta(seconds=61))
        assert len([j for j in db["jobs"].docs if j["name"] == "test.flaky"]) == 2
    finally:
        jobs._schedules.pop("test-every-minute", None)


async def test_daily_schedule_waits_for_its_hour(lazy_jobs):
    s = jobs.Schedule("x", "test.flaky", daily_at_hour=3)
    assert jobs._next_run(s, datetime(2026, 1, 1, 2, 0)) == datetime(2026, 1, 1, 3, 0)
    assert jobs._next_run(s, datetime(2026, 1, 1, 4, 0)) == datetime(2026, 1, 2, 3, 0)


async def test_deliveries_api_is_admin_only_and_org_scoped(client, api_env, monkeypatch):
    admin = await register(client, "admin@acme.io")
    org_id = await make_org(client, admin)
    monkeypatch.setattr(settings, "JOBS_EAGER", False)
    mine = await jobs.enqueue("test.flaky", {"id": "e", "fail_times": 99}, org_id=org_id, max_attempts=1)
    await jobs.enqueue("test.flaky", {"id": "f"}, org_id=str(ObjectId()))
    await jobs.run_once(api_env, job_id=ObjectId(mine))
    listed = (await client.get(f"{API}/jobs/", headers=auth(admin))).json()["jobs"]
    assert [j["id"] for j in listed] == [mine] and listed[0]["status"] == "dead"
    stats = (await client.get(f"{API}/jobs/stats", headers=auth(admin))).json()
    assert stats["dead"] == 1 and stats["dead_24h"] == 1
    detail = (await client.get(f"{API}/jobs/{mine}", headers=auth(admin))).json()
    assert "boom" in detail["errors"][0]["error"] and "trace" not in detail["errors"][0]
    assert (await client.post(f"{API}/jobs/{mine}/retry", headers=auth(admin))).status_code == 200
    assert any(e["action"] == "job.replayed" for e in api_env["audit_logs"].docs)
    emp = await invite_and_join(client, admin, "dev@acme.io")
    async with new_client() as c:
        assert (await c.get(f"{API}/jobs/", headers=auth(emp))).status_code == 403


# --- migrations & indexes ---------------------------------------------------------

async def test_migrations_apply_once_and_record(api_env):
    await api_env["users"].insert_one({"_id": "u1", "email": "a@acme.io"})
    await api_env["organizations"].insert_one({"_id": "o1", "owner_id": "u1", "admin_ids": []})
    result = await migrations.run_migrations(api_env)
    assert result["applied"] == [m.id for m in migrations.MIGRATIONS]
    assert (await api_env["users"].find_one({"_id": "u1"}))["is_active"] is True
    assert (await api_env["organizations"].find_one({"_id": "o1"}))["admin_ids"] == ["u1"]
    assert await migrations.pending(api_env) == []
    assert (await migrations.run_migrations(api_env))["applied"] == []
    assert await api_env["migrations"].find_one({"_id": migrations.LOCK_ID}) is None


async def test_migration_lock_blocks_concurrent_runs(api_env):
    await api_env["migrations"].insert_one({"_id": migrations.LOCK_ID, "owner": "other-host:1",
                                            "expires_at": datetime.utcnow() + timedelta(minutes=5)})
    result = await migrations.run_migrations(api_env)
    assert result["applied"] == [] and result["skipped"]


async def test_indexes_cover_hot_queries(api_env):
    names = {(c, tuple(k for k, _ in keys)) for c, keys, _ in INDEXES}
    for expected in [("users", ("email",)), ("scans", ("org_id", "timestamp")), ("sessions", ("user_id", "revoked_at")),
                     ("jobs", ("status", "run_at")), ("audit_logs", ("org_id", "_id")), ("api_keys", ("prefix",))]:
        assert expected in names
    assert (await ensure_indexes(api_env))["failed"] == 0


# --- health, readiness, metrics, status -------------------------------------------------

async def test_health_ready_and_request_id(client, api_env):
    r = await client.get("/health")
    assert r.status_code == 200 and r.headers["X-Request-ID"]
    ready = (await client.get("/ready")).json()
    assert ready["checks"]["mongodb"] == "ok" and ready["status"] == "ok"
    r = await client.get("/", headers={"X-Request-ID": "abcdef0123456789"})
    assert r.headers["X-Request-ID"] == "abcdef0123456789"


async def test_ready_reports_database_outage(client, monkeypatch):
    from app.core import database
    monkeypatch.setattr(database.db, "db", None)
    r = await client.get("/ready")
    assert r.status_code == 503 and r.json()["status"] == "degraded"


async def test_metrics_endpoint(client, api_env, monkeypatch):
    await client.get("/")
    text = (await client.get("/metrics")).text
    assert "novascan_http_requests_total" in text and "novascan_jobs_queue" in text
    monkeypatch.setattr(settings, "METRICS_TOKEN", "t0ken")
    assert (await client.get("/metrics")).status_code == 401
    assert (await client.get("/metrics", headers={"Authorization": "Bearer t0ken"})).status_code == 200


async def test_public_status_page(client, api_env):
    from app.api.v1.endpoints import status
    status._cache["body"] = None
    body = (await client.get(f"{API}/status/")).json()
    assert body["status"] == "operational" and {c["name"] for c in body["components"]} >= {"Database", "Pull request analysis"}


def test_json_logs_carry_request_id():
    token = request_id_var.set("req-123")
    try:
        record = logging.LogRecord("novascan.test", logging.INFO, __file__, 1, "hello %s", ("world",), None)
        record.org_id_extra = "o1"
        ContextFilter().filter(record)
        line = json.loads(JsonFormatter().format(record))
        assert line["msg"] == "hello world" and line["request_id"] == "req-123" and line["level"] == "INFO"
    finally:
        request_id_var.reset(token)


def test_sentry_scrubs_credentials():
    from app.core.observability import _scrub
    event = {"request": {"headers": {"Authorization": "Bearer x", "Cookie": "ns_refresh=y", "Accept": "json"},
                         "cookies": {"a": "b"}, "data": "password=1"}}
    out = _scrub(event, None)
    assert out["request"]["headers"]["Authorization"] == "[redacted]" and out["request"]["headers"]["Accept"] == "json"
    assert "cookies" not in out["request"] and "data" not in out["request"]
