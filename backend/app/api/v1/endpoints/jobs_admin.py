"""Deliveries: inspect and replay background work (PR analyses, check syncs)."""
from datetime import datetime, timedelta
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.v1.endpoints.auth import get_current_user
from app.core.database import get_database
from app.core.permissions import can
from app.models.user import User
from app.services import audit, jobs

router = APIRouter()


def _require(user: User) -> str:
    if not can(user.role, "jobs:manage"):
        raise HTTPException(status_code=403, detail="Only organization admins can view deliveries")
    if not user.current_org_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    return str(user.current_org_id)


@router.get("/")
async def list_jobs(
    status: Optional[str] = Query(None, pattern="^(queued|running|succeeded|dead)$"),
    limit: int = Query(50, ge=1, le=200),
    cursor: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    org_id = _require(current_user)
    query = {"org_id": org_id}
    if status:
        query["status"] = status
    if cursor:
        if not ObjectId.is_valid(cursor):
            raise HTTPException(status_code=422, detail="Invalid cursor")
        query["_id"] = {"$lt": ObjectId(cursor)}
    rows = await get_database()["jobs"].find(query).sort("_id", -1).limit(limit + 1).to_list(limit + 1)
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {"jobs": [jobs.public_view(r) for r in rows], "next_cursor": str(rows[-1]["_id"]) if has_more and rows else None}


@router.get("/stats")
async def job_stats(current_user: User = Depends(get_current_user)):
    org_id = _require(current_user)
    db = get_database()
    since = datetime.utcnow() - timedelta(hours=24)
    counts = {s: await db["jobs"].count_documents({"org_id": org_id, "status": s})
              for s in ("queued", "running", "dead")}
    recent_ok = await db["jobs"].count_documents({"org_id": org_id, "status": "succeeded", "finished_at": {"$gte": since}})
    recent_dead = await db["jobs"].count_documents({"org_id": org_id, "status": "dead", "finished_at": {"$gte": since}})
    total = recent_ok + recent_dead
    return {**counts, "succeeded_24h": recent_ok, "dead_24h": recent_dead,
            "success_rate_24h": round(recent_ok / total, 3) if total else None}


@router.get("/{job_id}")
async def get_job(job_id: str, current_user: User = Depends(get_current_user)):
    org_id = _require(current_user)
    if not ObjectId.is_valid(job_id):
        raise HTTPException(status_code=404, detail="Delivery not found")
    doc = await get_database()["jobs"].find_one({"_id": ObjectId(job_id), "org_id": org_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Delivery not found")
    view = jobs.public_view(doc)
    view["errors"] = [{"at": e.get("at"), "attempt": e.get("attempt"), "error": e.get("error")} for e in doc.get("errors") or []]
    view["result"] = doc.get("result")
    return view


@router.post("/{job_id}/retry")
async def retry_job(job_id: str, current_user: User = Depends(get_current_user)):
    org_id = _require(current_user)
    if not ObjectId.is_valid(job_id):
        raise HTTPException(status_code=404, detail="Delivery not found")
    db = get_database()
    doc = await db["jobs"].find_one({"_id": ObjectId(job_id), "org_id": org_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Delivery not found")
    if not await jobs.retry(db, job_id, actor=current_user.email):
        raise HTTPException(status_code=409, detail="Only finished or failed deliveries can be replayed")
    await audit.record(db, org_id=org_id, action="job.replayed", actor=current_user, target_type="job",
                       target_id=job_id, metadata={"name": doc.get("name"), "description": doc.get("description")})
    return {"status": "queued"}
