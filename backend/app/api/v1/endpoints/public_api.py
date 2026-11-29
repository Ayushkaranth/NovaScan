"""Public REST API (authenticate with an organization API key).

Every route is scoped to the key's organization. Lists use cursor pagination:
pass the ``next_cursor`` from one page as ``cursor`` to get the next.
"""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.core.api_keys import ApiPrincipal, authenticate, require_scope
from app.core.database import get_database
from app.services import audit
from app.services.compliance import build_summary, evidence_row
from app.services.feedback import record_feedback

router = APIRouter()


def _org_values(org_id: str) -> List[Any]:
    return [org_id] + ([ObjectId(org_id)] if ObjectId.is_valid(org_id) else [])


def _iso(value: Any) -> Any:
    return value.isoformat() + "Z" if isinstance(value, datetime) else value


def _parse_time(value: Optional[str], name: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=None) if parsed.tzinfo is None else parsed.astimezone(tz=None).replace(tzinfo=None)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{name} must be an ISO 8601 date or time")


def scan_view(scan: Dict[str, Any], detail: bool = False) -> Dict[str, Any]:
    out = {
        "id": str(scan["_id"]),
        "project_id": str(scan.get("project_id")) if scan.get("project_id") is not None else None,
        "provider": scan.get("provider") or "github",
        "repository": scan.get("repo"),
        "pr_number": scan.get("pr_id"),
        "pr_title": scan.get("pr_title"),
        "pr_url": scan.get("pr_url"),
        "author": scan.get("author"),
        "risk_score": scan.get("risk_score"),
        "is_risky": scan.get("is_risky"),
        "analysis_status": scan.get("analysis_status") or "complete",
        "check_conclusion": (scan.get("check_run") or {}).get("conclusion"),
        "scanner_counts": scan.get("scanner_counts") or {},
        "feedback": {k: _iso(v) for k, v in (scan.get("feedback") or {}).items()} or None,
        "analysed_at": _iso(scan.get("timestamp")),
    }
    if detail:
        out.update({
            "reason": scan.get("reason"),
            "action_needed": scan.get("action_needed"),
            "recommendations": scan.get("recommendations") or [],
            "affected_areas": scan.get("affected_areas") or [],
            "scanner_findings": [
                {k: f.get(k) for k in ("scanner", "rule_id", "severity", "file", "line", "message", "cve", "package", "suppressed")}
                for f in scan.get("scanner_findings") or []
            ],
            "team_context": scan.get("team_context"),
            "merge": {k: _iso(v) for k, v in (scan.get("merge") or {}).items()} or None,
        })
    return out


@router.get("/me", summary="Describe the API key in use")
async def whoami(principal: ApiPrincipal = Depends(authenticate)):
    db = get_database()
    org = await db["organizations"].find_one({"_id": {"$in": _org_values(principal.org_id)}}, {"name": 1})
    return {"key_id": principal.key_id, "name": principal.name, "scopes": principal.scopes,
            "organization": {"id": principal.org_id, "name": (org or {}).get("name")}}


@router.get("/projects", summary="List projects")
async def list_projects(principal: ApiPrincipal = Depends(require_scope("projects:read"))):
    db = get_database()
    rows = await db["projects"].find({"organization_id": {"$in": _org_values(principal.org_id)}}).to_list(1000)
    return {"data": [{
        "id": str(p["_id"]),
        "name": p.get("name"),
        "repository": f"{p['repo_owner']}/{p['repo_name']}" if p.get("repo_owner") and p.get("repo_name") else None,
        "merge_block_threshold": (p.get("settings") or {}).get("merge_block_threshold"),
        "created_at": _iso(p.get("created_at")),
    } for p in rows]}


@router.get("/scans", summary="List PR risk assessments, newest first")
async def list_scans(
    project_id: Optional[str] = None,
    since: Optional[str] = Query(None, description="ISO 8601; only scans analysed at or after this time"),
    until: Optional[str] = Query(None, description="ISO 8601; only scans analysed before this time"),
    min_score: Optional[int] = Query(None, ge=0, le=10),
    limit: int = Query(50, ge=1, le=200),
    cursor: Optional[str] = Query(None, description="next_cursor from the previous page"),
    principal: ApiPrincipal = Depends(require_scope("scans:read")),
):
    query: Dict[str, Any] = {"org_id": {"$in": _org_values(principal.org_id)}}
    if project_id:
        query["project_id"] = {"$in": _org_values(project_id)}
    time_filter: Dict[str, Any] = {}
    if since:
        time_filter["$gte"] = _parse_time(since, "since")
    if until:
        time_filter["$lt"] = _parse_time(until, "until")
    if cursor:
        if not ObjectId.is_valid(cursor):
            raise HTTPException(status_code=422, detail="Invalid cursor")
        query["_id"] = {"$lt": ObjectId(cursor)}
    if time_filter:
        query["timestamp"] = time_filter
    if min_score is not None:
        query["risk_score"] = {"$gte": min_score}
    rows = await get_database()["scans"].find(query).sort("_id", -1).limit(limit + 1).to_list(limit + 1)
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {"data": [scan_view(s) for s in rows],
            "next_cursor": str(rows[-1]["_id"]) if has_more and rows else None}


async def _scan(principal: ApiPrincipal, scan_id: str) -> Dict[str, Any]:
    if not ObjectId.is_valid(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    scan = await get_database()["scans"].find_one({"_id": ObjectId(scan_id), "org_id": {"$in": _org_values(principal.org_id)}})
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")
    return scan


@router.get("/scans/{scan_id}", summary="Get one PR risk assessment with findings")
async def get_scan(scan_id: str, principal: ApiPrincipal = Depends(require_scope("scans:read"))):
    return scan_view(await _scan(principal, scan_id), detail=True)


class FeedbackBody(BaseModel):
    verdict: Literal["useful", "false_positive"]
    note: Optional[str] = Field(default=None, max_length=500)


@router.post("/scans/{scan_id}/feedback", summary="Mark an alert useful or a false positive")
async def submit_feedback(scan_id: str, body: FeedbackBody, request: Request,
                          principal: ApiPrincipal = Depends(require_scope("feedback:write"))):
    await _scan(principal, scan_id)
    scan = await record_feedback(scan_id, body.verdict, actor=principal.full_name, source="api",
                                 org_id=principal.org_id, note=body.note)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")
    from app.services.jobs import enqueue
    await enqueue("feedback.sync_check", {"scan_id": str(scan["_id"])})
    await audit.record(get_database(), org_id=principal.org_id, action="scan.feedback", actor=principal,
                       request=request, target_type="scan", target_id=scan_id, metadata={"verdict": body.verdict})
    return {"status": "ok", "verdict": body.verdict}


@router.get("/compliance/evidence", summary="Change-management evidence rows (SOC 2 CC8.1, ISO 27001 A.8.32)")
async def compliance_evidence(
    since: Optional[str] = Query(None, description="ISO 8601; default 90 days ago"),
    until: Optional[str] = Query(None, description="ISO 8601; default now"),
    principal: ApiPrincipal = Depends(require_scope("compliance:read")),
):
    start = _parse_time(since, "since") or datetime.utcnow() - timedelta(days=90)
    end = _parse_time(until, "until") or datetime.utcnow()
    db = get_database()
    scans = await db["scans"].find({"org_id": {"$in": _org_values(principal.org_id)},
                                    "timestamp": {"$gte": start, "$lt": end}}).sort("timestamp", 1).to_list(20000)
    names = {str(p["_id"]): p.get("name") for p in
             await db["projects"].find({"organization_id": {"$in": _org_values(principal.org_id)}}, {"name": 1}).to_list(1000)}
    return {"period": {"since": _iso(start), "until": _iso(end)}, "summary": build_summary(scans),
            "data": [evidence_row(s, names) for s in scans]}


@router.get("/audit-logs", summary="Organization audit log, newest first")
async def audit_logs(
    action: Optional[str] = Query(None, description="Exact action, or a prefix ending in '.' such as 'member.'"),
    since: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
    cursor: Optional[str] = None,
    principal: ApiPrincipal = Depends(require_scope("audit:read")),
):
    from app.api.v1.endpoints.audit_log import build_query
    query = build_query(principal.org_id, action=action, since=_parse_time(since, "since"), cursor=cursor)
    rows = await get_database()["audit_logs"].find(query).sort("_id", -1).limit(limit + 1).to_list(limit + 1)
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {"data": [audit.serialize(r) for r in rows],
            "next_cursor": str(rows[-1]["_id"]) if has_more and rows else None}
