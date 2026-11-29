"""Public service status (no authentication, no tenant data)."""
import time
from datetime import datetime, timedelta

from fastapi import APIRouter

from app.core import database
from app.core.config import settings

router = APIRouter()

_cache = {"at": 0.0, "body": None}
CACHE_SECONDS = 30


def _state(ok: bool, degraded: bool = False) -> str:
    return "operational" if ok and not degraded else ("degraded" if ok else "outage")


@router.get("/", summary="Service status for the public status page")
async def service_status():
    if _cache["body"] and time.time() - _cache["at"] < CACHE_SECONDS:
        return _cache["body"]
    db = database.get_database()
    components = []
    db_ok = False
    try:
        if db is not None:
            await db.command("ping")
            db_ok = True
    except Exception:
        db_ok = False
    components.append({"name": "Dashboard and API", "status": "operational"})
    components.append({"name": "Database", "status": _state(db_ok)})

    queue_status = "outage"
    backlog = None
    success_rate = None
    if db_ok:
        now = datetime.utcnow()
        backlog = await db["jobs"].count_documents({"status": "queued", "run_at": {"$lte": now - timedelta(minutes=5)}})
        since = now - timedelta(hours=24)
        ok = await db["jobs"].count_documents({"status": "succeeded", "finished_at": {"$gte": since}})
        dead = await db["jobs"].count_documents({"status": "dead", "finished_at": {"$gte": since}})
        success_rate = round(ok / (ok + dead), 4) if ok + dead else None
        queue_status = _state(True, degraded=backlog > 25 or (success_rate is not None and success_rate < 0.9))
    components.append({"name": "Pull request analysis", "status": queue_status})

    overall = "operational"
    if any(c["status"] == "outage" for c in components):
        overall = "outage"
    elif any(c["status"] == "degraded" for c in components):
        overall = "degraded"
    body = {
        "status": overall,
        "components": components,
        "metrics": {"delayed_jobs": backlog, "analysis_success_rate_24h": success_rate},
        "version": settings.APP_VERSION,
        "checked_at": datetime.utcnow().isoformat() + "Z",
    }
    _cache.update(at=time.time(), body=body)
    return body
