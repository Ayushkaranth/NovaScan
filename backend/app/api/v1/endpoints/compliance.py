"""Auditor-ready change-management evidence (SOC 2 / ISO 27001)."""
import re
from datetime import datetime, timedelta
from typing import Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query
from app.services import audit
from fastapi.responses import Response

from app.api.v1.endpoints.auth import get_current_user
from app.core.database import get_database
from app.models.user import User
from app.services import compliance

router = APIRouter()

COMPLIANCE_ROLES = ("admin", "hr", "manager")
MAX_ROWS = 10000


def _parse_date(value: Optional[str], default: datetime) -> datetime:
    if not value:
        return default
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=422, detail="Dates must be YYYY-MM-DD")


async def _load(current_user: User, start: Optional[str], end: Optional[str], project_id: Optional[str]):
    if current_user.role not in COMPLIANCE_ROLES:
        raise HTTPException(status_code=403, detail="Only admins, HR and managers can export compliance evidence")
    org_id = current_user.current_org_id
    if not org_id:
        raise HTTPException(status_code=403, detail="No organization selected")
    now = datetime.utcnow()
    start_dt = _parse_date(start, now - timedelta(days=90))
    end_dt = _parse_date(end, now) + timedelta(days=1) if end else now
    if end_dt <= start_dt:
        raise HTTPException(status_code=422, detail="end must be after start")

    db = get_database()
    org_ids = [str(org_id)] + ([ObjectId(str(org_id))] if ObjectId.is_valid(str(org_id)) else [])
    query = {"org_id": {"$in": org_ids}, "timestamp": {"$gte": start_dt, "$lt": end_dt}}
    if project_id:
        query["project_id"] = project_id
    scans = await db["scans"].find(query).sort("timestamp", 1).to_list(length=MAX_ROWS)

    project_names = {}
    project_ids = {str(s.get("project_id")) for s in scans if s.get("project_id")}
    if project_ids:
        lookup = list(project_ids) + [ObjectId(p) for p in project_ids if ObjectId.is_valid(p)]
        async for project in db["projects"].find({"_id": {"$in": lookup}}, {"name": 1}):
            project_names[str(project["_id"])] = project.get("name") or str(project["_id"])
    org = await db["organizations"].find_one({"_id": {"$in": org_ids}}, {"name": 1})
    period = f"{start_dt:%Y-%m-%d} to {(end_dt - timedelta(days=1)) if end else end_dt:%Y-%m-%d}"
    return scans, project_names, (org or {}).get("name") or "Organization", period


@router.get("/summary")
async def compliance_summary(
    start: Optional[str] = Query(None, description="YYYY-MM-DD, default 90 days ago"),
    end: Optional[str] = Query(None, description="YYYY-MM-DD inclusive, default today"),
    project_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    scans, _, org_name, period = await _load(current_user, start, end, project_id)
    return {"organization": org_name, "period": period, **compliance.build_summary(scans)}


@router.get("/export")
async def compliance_export(
    format: Literal["csv", "pdf"] = "csv",
    start: Optional[str] = None,
    end: Optional[str] = None,
    project_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    scans, project_names, org_name, period = await _load(current_user, start, end, project_id)
    rows = [compliance.evidence_row(s, project_names) for s in scans]
    slug = re.sub(r"[^a-z0-9]+", "-", org_name.lower()).strip("-") or "org"
    filename = f"novascan-evidence-{slug}-{datetime.utcnow():%Y%m%d}.{format}"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    await audit.record(get_database(), org_id=current_user.current_org_id, action="compliance.exported",
                       actor=current_user, metadata={"format": format, "rows": len(rows), "period": period,
                                                     "project_id": project_id})
    if format == "csv":
        return Response(compliance.render_csv(rows), media_type="text/csv; charset=utf-8", headers=headers)
    try:
        pdf = compliance.render_pdf(org_name, period, compliance.build_summary(scans), rows)
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))
    return Response(pdf, media_type="application/pdf", headers=headers)
