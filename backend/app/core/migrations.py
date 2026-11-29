"""Versioned data migrations.

Each migration runs once, in order, and is recorded in the ``migrations``
collection. A lock document keeps two replicas from migrating at the same
time. Migrations must be idempotent: a crash halfway is retried next start.

Add a migration: append ``Migration("0004_short_name", "what it does", fn)``.
"""
import logging
import os
import socket
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Awaitable, Callable, Dict, List

logger = logging.getLogger(__name__)

LOCK_ID = "__lock__"
LOCK_SECONDS = 600


@dataclass
class Migration:
    id: str
    description: str
    run: Callable[[object], Awaitable[None]]


async def _users_active_flag(db) -> None:
    await db["users"].update_many({"is_active": {"$exists": False}}, {"$set": {"is_active": True}})


async def _org_owner_is_admin(db) -> None:
    """Older orgs could lose their owner from admin_ids; the owner must stay an admin."""
    async for org in db["organizations"].find({"owner_id": {"$exists": True}}, {"owner_id": 1, "admin_ids": 1}):
        owner = str(org["owner_id"])
        if owner not in [str(a) for a in org.get("admin_ids") or []]:
            await db["organizations"].update_one({"_id": org["_id"]}, {"$addToSet": {"admin_ids": owner}})


async def _invalidate_legacy_tokens(db) -> None:
    """Sessions replaced 7-day JWTs. Nothing to rewrite: old tokens have no session and fail. Recorded for history."""
    return None


MIGRATIONS: List[Migration] = [
    Migration("0001_users_is_active", "Mark existing users active", _users_active_flag),
    Migration("0002_org_owner_is_admin", "Make sure each org owner is listed as an admin", _org_owner_is_admin),
    Migration("0003_server_side_sessions", "Switch to server-side sessions (old tokens stop working)", _invalidate_legacy_tokens),
]


async def pending(db) -> List[Migration]:
    done = {row["_id"] for row in await db["migrations"].find({"_id": {"$ne": LOCK_ID}}, {"_id": 1}).to_list(1000)}
    return [m for m in MIGRATIONS if m.id not in done]


async def _acquire(db) -> bool:
    now = datetime.utcnow()
    owner = f"{socket.gethostname()}:{os.getpid()}"
    try:
        lock = await db["migrations"].find_one_and_update(
            {"_id": LOCK_ID, "$or": [{"expires_at": {"$lt": now}}, {"owner": owner}]},
            {"$set": {"owner": owner, "expires_at": now + timedelta(seconds=LOCK_SECONDS)}},
            upsert=True, return_document=True,
        )
    except Exception:  # duplicate key: someone else holds a live lock
        return False
    return bool(lock and lock.get("owner") == owner)


async def _release(db) -> None:
    await db["migrations"].delete_one({"_id": LOCK_ID})


async def run_migrations(db) -> Dict[str, List[str]]:
    todo = await pending(db)
    if not todo:
        return {"applied": [], "skipped": []}
    if not await _acquire(db):
        logger.info("Another instance is running migrations; skipping")
        return {"applied": [], "skipped": [m.id for m in todo]}
    applied = []
    try:
        for migration in await pending(db):
            started = datetime.utcnow()
            logger.info("Applying migration %s: %s", migration.id, migration.description)
            await migration.run(db)
            await db["migrations"].update_one({"_id": migration.id}, {"$set": {
                "description": migration.description, "applied_at": datetime.utcnow(),
                "duration_ms": int((datetime.utcnow() - started).total_seconds() * 1000)}}, upsert=True)
            applied.append(migration.id)
    finally:
        await _release(db)
    return {"applied": applied, "skipped": []}
