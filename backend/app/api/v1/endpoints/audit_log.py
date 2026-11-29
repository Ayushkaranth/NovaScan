"""Audit log viewer and export (admins and HR)."""
import csv
import io
from datetime import datetime
from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from app.api.v1.endpoints.auth import get_current_user
from app.core.database import get_database
from app.core.permissions import can
from app.models.user import User
from app.services import audit

router = APIRouter()

EXPORT_LIMIT = 50_000


def build_query(org_id: str, action: Optional[str] = None, actor: Optional[str] = None,
                target_type: Optional[str] = None, outcome: Optional[str] = None,
                since: Optional[datetime] = None, until: Optional[datetime] = None,
                cursor: Optional[str] = None) -> Dict[str, Any]:
    query: Dict[str, Any] = {"org_id": str(org_id)}
    if action:
        if action.endswith("."):
            query["action"] = {"$regex": "^" + action.replace(".", r"\.")}
        else:
            query["action"] = action
    if actor:
        query["actor_email"] = actor.strip().lower()
    if target_type:
        query["target_type"] = target_type
    if outcome:
        query["outcome"] = outcome
    window: Dict[str, Any] = {}
    if since:
        window["$gte"] = since
    if until:
        window["$lt"] = until
    if window:
        query["created_at"] = window
    if cursor:
        if not ObjectId.is_valid(cursor):
            raise HTTPException(status_code=422, detail="Invalid cursor")
        query["_id"] = {"$lt": ObjectId(cursor)}
    return query


def _date(value: Optional[str], name: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", ""))
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{name} must be an ISO 8601 date")


def _require(user: User) -> str:
    if not can(user.role, "audit:read"):
        raise HTTPException(status_code=403, detail="Only admins and HR can view the audit log")
    if not user.current_org_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    return str(user.current_org_id)


@router.get("/")
async def list_audit_logs(
    action: Optional[str] = None,
    actor: Optional[str] = None,
    target_type: Optional[str] = None,
    outcome: Optional[str] = Query(None, pattern="^(success|failure)$"),
    since: Optional[str] = None,
    until: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    cursor: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    org_id = _require(current_user)
    query = build_query(org_id, action, actor, target_type, outcome, _date(since, "since"), _date(until, "until"), cursor)
    rows = await get_database()["audit_logs"].find(query).sort("_id", -1).limit(limit + 1).to_list(limit + 1)
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {"entries": [audit.serialize(r) for r in rows],
            "next_cursor": str(rows[-1]["_id"]) if has_more and rows else None}


@router.get("/actions")
async def list_actions(current_user: User = Depends(get_current_user)):
    org_id = _require(current_user)
    actions = await get_database()["audit_logs"].distinct("action", {"org_id": org_id})
    return {"actions": sorted(a for a in actions if a)}


@router.get("/export")
async def export_audit_logs(
    request: Request,
    action: Optional[str] = None,
    actor: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    org_id = _require(current_user)
    db = get_database()
    query = build_query(org_id, action, actor, None, None, _date(since, "since"), _date(until, "until"))
    rows = await db["audit_logs"].find(query).sort("_id", 1).limit(EXPORT_LIMIT).to_list(EXPORT_LIMIT)
    buffer = io.StringIO()
    fields = ["created_at", "action", "outcome", "actor_type", "actor_email", "actor_name", "target_type",
              "target_id", "ip", "request_id", "metadata"]
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    import json
    for row in rows:
        entry = audit.serialize(row)
        entry["metadata"] = json.dumps(entry["metadata"], default=str, sort_keys=True)
        writer.writerow({k: entry.get(k) for k in fields})
    await audit.record(db, org_id=org_id, action="audit.exported", actor=current_user, request=request,
                       metadata={"rows": len(rows)})
    stamp = datetime.utcnow().strftime("%Y%m%d")
    return Response(buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="novascan-audit-log-{stamp}.csv"'})
