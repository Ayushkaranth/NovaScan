from fastapi import APIRouter, HTTPException, Depends, Query, Request
from app.core.database import get_database
from app.models.user import User
from app.api.v1.endpoints.auth import get_current_user
from bson import ObjectId

router = APIRouter()

@router.get("/")
async def get_org_risks(
    project_id: str = Query(None, description="Optional Project ID"),
    limit: int = 50,
    current_user: User = Depends(get_current_user)
):
    db = get_database()
    org_id = current_user.current_org_id

    if not org_id:
        return []

    # If project_id is provided, filter by it
    org_ids = [str(org_id)]
    if ObjectId.is_valid(str(org_id)):
        org_ids.append(ObjectId(str(org_id)))
    filter_query = {"org_id": {"$in": org_ids}}
    if project_id:
         # Resolve Project ID (ObjectId or String)
         if ObjectId.is_valid(project_id):
             filter_query["project_id"] = {"$in": [project_id, ObjectId(project_id)]}
         else:
             filter_query["project_id"] = project_id


    # Fetch risks (scans with issues)
    # We might need to aggregate to get project names if they aren't in the scan
    # For now, let's assume 'repo' field in scan is enough or we fetch recent scans
    
    # Simple find for now
    scans = await db["scans"].find(filter_query) \
        .sort("timestamp", -1) \
        .limit(limit) \
        .to_list(length=limit)

    # 🚨 CRITICAL FIX: Convert ObjectId to String for JSON serialization 🚨
    results = []
    for scan in scans:
        if "_id" in scan:
            scan["_id"] = str(scan["_id"])
        if "org_id" in scan:
             scan["org_id"] = str(scan["org_id"])
        if scan.get("project_id") is not None:
            scan["project_id"] = str(scan["project_id"])
        
        # Enrich with project name if missing (Mock for speed if needed, or simple lookup)
        # Ideally scans have 'repo' field.
        results.append(scan)

    return results


# --- FEEDBACK LOOP ---------------------------------------------------------
from datetime import datetime, timedelta
from typing import Literal, Optional
from fastapi import BackgroundTasks
from pydantic import BaseModel, Field

from app.services.feedback import compute_precision, record_feedback


class FeedbackRequest(BaseModel):
    verdict: Literal["useful", "false_positive"]
    note: Optional[str] = Field(default=None, max_length=500)


@router.get("/metrics/precision")
async def get_precision_metrics(
    weeks: int = Query(12, ge=1, le=52),
    project_id: str = Query(None),
    current_user: User = Depends(get_current_user),
):
    """Alert precision from developer feedback: useful / (useful + false positive)."""
    db = get_database()
    org_id = current_user.current_org_id
    if not org_id:
        return compute_precision([], weeks)
    org_ids = [str(org_id)] + ([ObjectId(str(org_id))] if ObjectId.is_valid(str(org_id)) else [])
    query = {"org_id": {"$in": org_ids}, "timestamp": {"$gte": datetime.utcnow() - timedelta(weeks=weeks)}}
    if project_id:
        query["project_id"] = project_id
    projection = {"risk_score": 1, "timestamp": 1, "feedback": 1, "scanner_findings.rule_id": 1}
    scans = await db["scans"].find(query, projection).to_list(length=20000)
    return compute_precision(scans, weeks)


@router.post("/{scan_id}/feedback")
async def submit_feedback(
    scan_id: str,
    body: FeedbackRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not current_user.current_org_id:
        raise HTTPException(status_code=403, detail="No organization selected")
    scan = await record_feedback(
        scan_id, body.verdict, actor=current_user.email, source="dashboard",
        org_id=current_user.current_org_id, note=body.note,
    )
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")
    # Keep the GitHub check / GitLab status in sync (a false positive unblocks the merge).
    from app.services.jobs import enqueue
    from app.services import audit
    await enqueue("feedback.sync_check", {"scan_id": str(scan["_id"])}, org_id=str(current_user.current_org_id))
    await audit.record(get_database(), org_id=current_user.current_org_id, action="scan.feedback",
                       actor=current_user, request=request, target_type="scan", target_id=str(scan["_id"]),
                       metadata={"verdict": body.verdict, "source": "dashboard", "pr_url": scan.get("pr_url")})
    return {"status": "ok", "feedback": {**scan["feedback"], "at": scan["feedback"]["at"].isoformat()}}


# --- CALIBRATION ------------------------------------------------------------
@router.get("/calibration/status")
async def get_calibration_status(current_user: User = Depends(get_current_user)):
    """How close the org is to a trained "is this alert useful?" model, and how good it is."""
    from app.core.config import settings
    from app.services.learning.calibration import load_model

    db = get_database()
    org_id = current_user.current_org_id
    if not org_id:
        raise HTTPException(status_code=403, detail="No organization selected")
    org_ids = [str(org_id)] + ([ObjectId(str(org_id))] if ObjectId.is_valid(str(org_id)) else [])
    labels = await db["scans"].count_documents({"org_id": {"$in": org_ids}, "feedback.verdict": {"$exists": True}})
    model = await load_model(db, org_id)
    return {
        "labels": labels,
        "min_labels": settings.CALIBRATION_MIN_LABELS,
        "trained": bool(model),
        "n_train": (model or {}).get("n_train"),
        "trained_at": (model or {}).get("trained_at"),
        "metrics": (model or {}).get("metrics"),
        "weights": dict(zip(model["feature_names"], [round(w, 3) for w in model["weights"]])) if model else None,
    }


@router.post("/calibration/train")
async def train_calibration(current_user: User = Depends(get_current_user)):
    from app.services.learning.calibration import train_for_org

    if current_user.role not in ("admin", "hr"):
        raise HTTPException(status_code=403, detail="Only organization admins can retrain the calibration model")
    if not current_user.current_org_id:
        raise HTTPException(status_code=403, detail="No organization selected")
    model = await train_for_org(get_database(), str(current_user.current_org_id))
    if not model:
        raise HTTPException(status_code=400, detail="Not enough labeled alerts yet (need both useful and false-positive labels, at the configured minimum)")
    return {"status": "trained", "n_train": model["n_train"], "metrics": model["metrics"]}
