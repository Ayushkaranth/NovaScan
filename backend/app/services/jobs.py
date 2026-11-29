"""Durable background jobs on MongoDB, with retries, dead-lettering and schedules.

Why MongoDB rather than Redis: MongoDB is always present in every NovaScan
deployment (Redis is optional), jobs survive restarts, and the same records
power the "Deliveries" view where admins inspect and replay failed work.

* ``enqueue()`` writes a job. An idempotency key (e.g. GitHub's delivery id)
  makes duplicate webhook deliveries a no-op.
* Workers claim jobs atomically (``find_one_and_update``) with a lease. A
  worker that dies mid-job leaves the lease to expire and another worker
  picks the job up, so nothing is lost on deploys or crashes.
* Failures retry with exponential backoff and jitter. After ``max_attempts``
  the job is marked ``dead`` and can be replayed from the dashboard.
* Schedules (retention, digests) are claimed by one worker per run through an
  atomic update of ``next_run_at``, so multiple replicas never double-run them.
"""
import asyncio
import logging
import os
import random
import socket
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Dict, List, Optional

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.core import database
from app.core.config import settings

logger = logging.getLogger(__name__)

Handler = Callable[[Dict[str, Any]], Awaitable[Any]]


@dataclass
class JobType:
    name: str
    func: Handler
    max_attempts: int
    timeout: float


@dataclass
class Schedule:
    name: str
    job: str
    every_seconds: Optional[int] = None
    daily_at_hour: Optional[int] = None  # UTC
    payload: Optional[Dict[str, Any]] = None


_registry: Dict[str, JobType] = {}
_schedules: Dict[str, Schedule] = {}
_listeners: List[Callable[[str, str, float], None]] = []  # (job name, outcome, seconds) for metrics

WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"


def job(name: str, max_attempts: Optional[int] = None, timeout: float = 900):
    """Register an async handler: ``@job("github.pull_request")``."""
    def decorator(func: Handler) -> Handler:
        _registry[name] = JobType(name, func, max_attempts or settings.JOBS_MAX_ATTEMPTS, timeout)
        return func
    return decorator


def schedule(name: str, job_name: str, every_seconds: Optional[int] = None, daily_at_hour: Optional[int] = None,
             payload: Optional[Dict[str, Any]] = None) -> None:
    _schedules[name] = Schedule(name, job_name, every_seconds, daily_at_hour, payload)


def on_job_finished(listener: Callable[[str, str, float], None]) -> None:
    _listeners.append(listener)


def registered() -> List[str]:
    return sorted(_registry)


def _backoff(attempt: int) -> float:
    base = min(3600.0, 10.0 * (2 ** (attempt - 1)))
    return base * (0.75 + random.random() * 0.5)


async def enqueue(name: str, payload: Optional[Dict[str, Any]] = None, *, org_id: Optional[str] = None,
                  idempotency_key: Optional[str] = None, delay_seconds: float = 0,
                  max_attempts: Optional[int] = None, description: Optional[str] = None) -> Optional[str]:
    """Queue a job. Returns its id, or the existing job's id for a duplicate idempotency key."""
    if name not in _registry:
        raise ValueError(f"Unknown job type {name}")
    db = database.get_database()
    now = datetime.utcnow()
    doc = {
        "_id": ObjectId(),
        "name": name,
        "payload": payload or {},
        "org_id": str(org_id) if org_id else None,
        "status": "queued",
        "attempts": 0,
        "max_attempts": max_attempts or _registry[name].max_attempts,
        "run_at": now + timedelta(seconds=delay_seconds),
        "created_at": now,
        "updated_at": now,
        "last_error": None,
        "description": description,
    }
    if idempotency_key:
        doc["idempotency_key"] = f"{name}:{idempotency_key}"
    if db is None:
        # No database (local offline mode): run in-process with the same retry policy.
        asyncio.get_running_loop().create_task(_run_without_db(doc))
        return str(doc["_id"])
    if idempotency_key:
        existing = await db["jobs"].find_one({"idempotency_key": doc["idempotency_key"]}, {"_id": 1})
        if existing:
            return str(existing["_id"])
    try:
        await db["jobs"].insert_one(doc)
    except DuplicateKeyError:
        existing = await db["jobs"].find_one({"idempotency_key": doc["idempotency_key"]}, {"_id": 1})
        return str(existing["_id"]) if existing else None
    if settings.JOBS_EAGER:
        await run_once(db, job_id=doc["_id"])
    else:
        _wake.set()
    return str(doc["_id"])


async def _run_without_db(doc: Dict[str, Any]) -> None:
    jt = _registry[doc["name"]]
    for attempt in range(1, doc["max_attempts"] + 1):
        try:
            await asyncio.wait_for(jt.func(doc["payload"]), timeout=jt.timeout)
            return
        except Exception:
            logger.exception("Job %s failed (attempt %s, no database)", doc["name"], attempt)
            await asyncio.sleep(_backoff(attempt))


async def _claim(db, job_id: Optional[ObjectId] = None) -> Optional[Dict[str, Any]]:
    now = datetime.utcnow()
    lease = now + timedelta(seconds=settings.JOBS_LEASE_SECONDS)
    query: Dict[str, Any] = {"$or": [
        {"status": "queued", "run_at": {"$lte": now}},
        {"status": "running", "lease_until": {"$lt": now}},  # a worker died mid-job
    ]}
    if job_id is not None:
        query = {"_id": job_id, **query}
    return await db["jobs"].find_one_and_update(
        query,
        {"$set": {"status": "running", "lease_until": lease, "worker": WORKER_ID, "started_at": now, "updated_at": now},
         "$inc": {"attempts": 1}},
        sort=[("run_at", 1)],
        return_document=True,
    )


async def _execute(db, doc: Dict[str, Any]) -> str:
    jt = _registry.get(doc["name"])
    started = time.perf_counter()
    if jt is None:
        await db["jobs"].update_one({"_id": doc["_id"]}, {"$set": {
            "status": "dead", "last_error": f"No handler registered for {doc['name']}", "updated_at": datetime.utcnow()}})
        return "dead"
    try:
        result = await asyncio.wait_for(jt.func(doc.get("payload") or {}), timeout=jt.timeout)
        elapsed = time.perf_counter() - started
        await db["jobs"].update_one({"_id": doc["_id"]}, {"$set": {
            "status": "succeeded", "finished_at": datetime.utcnow(), "updated_at": datetime.utcnow(),
            "duration_ms": int(elapsed * 1000), "result": _summarize(result), "lease_until": None}})
        outcome = "succeeded"
    except Exception as exc:
        elapsed = time.perf_counter() - started
        error = f"{type(exc).__name__}: {exc}"[:2000]
        attempts = doc.get("attempts", 1)
        dead = attempts >= doc.get("max_attempts", settings.JOBS_MAX_ATTEMPTS)
        update = {"status": "dead" if dead else "queued", "last_error": error, "updated_at": datetime.utcnow(),
                  "lease_until": None, "duration_ms": int(elapsed * 1000)}
        if not dead:
            update["run_at"] = datetime.utcnow() + timedelta(seconds=_backoff(attempts))
        else:
            update["finished_at"] = datetime.utcnow()
        await db["jobs"].update_one({"_id": doc["_id"]}, {
            "$set": update,
            "$push": {"errors": {"at": datetime.utcnow(), "attempt": attempts, "error": error,
                                 "trace": traceback.format_exc()[-4000:]}},
        })
        log = logger.error if dead else logger.warning
        log("Job %s %s after attempt %s: %s", doc["name"], "dead-lettered" if dead else "will retry", attempts, error,
            extra={"job_id": str(doc["_id"]), "job_name": doc["name"]})
        outcome = "dead" if dead else "retry"
    for listener in _listeners:
        try:
            listener(doc["name"], outcome, elapsed)
        except Exception:
            pass
    return outcome


def _summarize(result: Any) -> Any:
    """Keep only a small, JSON-safe summary of a handler's return value."""
    def scalar(v: Any) -> Any:
        if v is None or isinstance(v, (bool, int, float)):
            return v
        return str(v)[:200]
    if isinstance(result, dict):
        return {str(k): scalar(v) for k, v in list(result.items())[:20]}
    return scalar(result)


async def run_once(db=None, job_id: Optional[ObjectId] = None) -> Optional[str]:
    """Claim and run one job. Returns the outcome, or None if nothing was due."""
    db = db if db is not None else database.get_database()
    if db is None:
        return None
    doc = await _claim(db, job_id)
    if not doc:
        return None
    return await _execute(db, doc)


async def drain(db=None, limit: int = 1000) -> int:
    """Run due jobs until none remain (tests and one-off scripts)."""
    count = 0
    while count < limit and await run_once(db):
        count += 1
    return count


async def retry(db, job_id: str, actor: Optional[str] = None) -> bool:
    """Replay a dead or failed job now (admin action)."""
    result = await db["jobs"].update_one(
        {"_id": ObjectId(job_id), "status": {"$in": ["dead", "succeeded"]}},
        {"$set": {"status": "queued", "run_at": datetime.utcnow(), "updated_at": datetime.utcnow(),
                  "max_attempts": settings.JOBS_MAX_ATTEMPTS, "attempts": 0, "replayed_by": actor},
         "$push": {"replays": {"at": datetime.utcnow(), "by": actor}}},
    )
    if result.modified_count:
        _wake.set()
    return bool(result.modified_count)


# --- schedules ---------------------------------------------------------------

def _next_run(s: Schedule, now: datetime) -> datetime:
    if s.every_seconds:
        return now + timedelta(seconds=s.every_seconds)
    hour = s.daily_at_hour or 0
    candidate = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    return candidate if candidate > now else candidate + timedelta(days=1)


async def run_schedules(db=None, now: Optional[datetime] = None) -> List[str]:
    """Enqueue every schedule that is due. Safe to call from many workers at once."""
    db = db if db is not None else database.get_database()
    if db is None:
        return []
    now = now or datetime.utcnow()
    fired = []
    for s in _schedules.values():
        row = await db["job_schedules"].find_one({"_id": s.name})
        if row is None:
            first = now if s.every_seconds else _next_run(s, now)
            await db["job_schedules"].update_one({"_id": s.name}, {"$setOnInsert": {"next_run_at": first}}, upsert=True)
            row = await db["job_schedules"].find_one({"_id": s.name})
        if row["next_run_at"] > now:
            continue
        claimed = await db["job_schedules"].find_one_and_update(
            {"_id": s.name, "next_run_at": row["next_run_at"]},
            {"$set": {"next_run_at": _next_run(s, now), "last_run_at": now}},
        )
        if claimed:
            await enqueue(s.job, s.payload or {}, idempotency_key=f"{s.name}:{row['next_run_at'].isoformat()}")
            fired.append(s.name)
    return fired


# --- worker loop -------------------------------------------------------------

_wake = asyncio.Event()
_stop = asyncio.Event()
_tasks: List[asyncio.Task] = []


async def _worker_loop(index: int) -> None:
    while not _stop.is_set():
        try:
            outcome = await run_once()
        except Exception:
            logger.exception("Job worker %s crashed; continuing", index)
            outcome = None
        if outcome is None:
            _wake.clear()
            try:
                await asyncio.wait_for(_wake.wait(), timeout=settings.JOBS_POLL_SECONDS)
            except asyncio.TimeoutError:
                pass


async def _scheduler_loop() -> None:
    while not _stop.is_set():
        try:
            await run_schedules()
        except Exception:
            logger.exception("Job scheduler error")
        try:
            await asyncio.wait_for(_stop.wait(), timeout=30)
        except asyncio.TimeoutError:
            pass


def start_workers(concurrency: Optional[int] = None) -> None:
    if _tasks:
        return
    _stop.clear()
    loop = asyncio.get_running_loop()
    for i in range(concurrency or settings.JOBS_CONCURRENCY):
        _tasks.append(loop.create_task(_worker_loop(i)))
    _tasks.append(loop.create_task(_scheduler_loop()))
    logger.info("Started %s job workers", concurrency or settings.JOBS_CONCURRENCY)


async def stop_workers(timeout: float = 20) -> None:
    _stop.set()
    _wake.set()
    if _tasks:
        await asyncio.wait(_tasks, timeout=timeout)
    for task in _tasks:
        task.cancel()
    _tasks.clear()


def public_view(doc: Dict[str, Any]) -> Dict[str, Any]:
    def iso(v):
        return v.isoformat() + "Z" if isinstance(v, datetime) else v
    return {
        "id": str(doc["_id"]),
        "name": doc.get("name"),
        "description": doc.get("description"),
        "status": doc.get("status"),
        "attempts": doc.get("attempts", 0),
        "max_attempts": doc.get("max_attempts"),
        "last_error": doc.get("last_error"),
        "created_at": iso(doc.get("created_at")),
        "updated_at": iso(doc.get("updated_at")),
        "run_at": iso(doc.get("run_at")),
        "finished_at": iso(doc.get("finished_at")),
        "duration_ms": doc.get("duration_ms"),
    }
