"""Organization security policy and data controls; personal data rights."""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.v1.endpoints.auth import get_current_user
from app.core import sessions
from app.core.config import settings
from app.core.database import get_database
from app.core.permissions import can
from app.models.user import User
from app.services import audit, data_lifecycle

org_router = APIRouter()   # /organizations/me
user_router = APIRouter()  # /auth/me


class SecurityPolicy(BaseModel):
    require_mfa: bool = False


class DataSettings(BaseModel):
    retention_days: int = Field(ge=0, le=3650, description="0 keeps data forever")
    store_context_excerpts: Optional[bool] = None


class DeleteOrg(BaseModel):
    confirm_name: str = Field(min_length=1, max_length=200)


class DeleteAccount(BaseModel):
    confirm_email: str = Field(min_length=3, max_length=320)


async def _org_for(user: User):
    db = get_database()
    org = await db["organizations"].find_one({"_id": {"$in": data_lifecycle.org_values(user.current_org_id)}}) \
        if user.current_org_id else None
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return db, org


def _require_admin(user: User) -> None:
    if not can(user.role, "org:manage"):
        raise HTTPException(status_code=403, detail="Only organization admins can change this")


@org_router.get("/security")
async def get_security_policy(current_user: User = Depends(get_current_user)):
    _, org = await _org_for(current_user)
    members_without_mfa = None
    if can(current_user.role, "members:manage"):
        db = get_database()
        members_without_mfa = await db["users"].count_documents({
            "current_org_id": {"$in": data_lifecycle.org_values(org["_id"])}, "mfa_enabled": {"$ne": True}})
    return {"require_mfa": bool(org.get("require_mfa")), "sso_enforced": bool((org.get("sso") or {}).get("enforced")),
            "members_without_mfa": members_without_mfa}


@org_router.put("/security")
async def set_security_policy(payload: SecurityPolicy, request: Request, current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    db, org = await _org_for(current_user)
    if payload.require_mfa and not current_user.mfa_enabled:
        raise HTTPException(status_code=400, detail="Turn on two-factor authentication for your own account first")
    await db["organizations"].update_one({"_id": org["_id"]}, {"$set": {"require_mfa": payload.require_mfa}})
    await audit.record(db, org_id=str(org["_id"]), action="org.security_policy_changed", actor=current_user,
                       request=request, target_type="organization", target_id=str(org["_id"]),
                       metadata={"require_mfa": payload.require_mfa, "previous": bool(org.get("require_mfa"))})
    return {"require_mfa": payload.require_mfa}


@org_router.get("/data-settings")
async def get_data_settings(current_user: User = Depends(get_current_user)):
    _, org = await _org_for(current_user)
    ds = org.get("data_settings") or {}
    return {
        "retention_days": data_lifecycle.retention_days_for(org),
        "default_retention_days": settings.DEFAULT_RETENTION_DAYS,
        "audit_retention_days": settings.AUDIT_RETENTION_DAYS,
        "store_context_excerpts": ds.get("store_context_excerpts", settings.TEAM_CONTEXT_STORE_EXCERPTS),
    }


@org_router.put("/data-settings")
async def set_data_settings(payload: DataSettings, request: Request, current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    db, org = await _org_for(current_user)
    update = {"data_settings.retention_days": payload.retention_days}
    if payload.store_context_excerpts is not None:
        update["data_settings.store_context_excerpts"] = payload.store_context_excerpts
    await db["organizations"].update_one({"_id": org["_id"]}, {"$set": update})
    await audit.record(db, org_id=str(org["_id"]), action="org.data_settings_changed", actor=current_user,
                       request=request, target_type="organization", target_id=str(org["_id"]),
                       metadata=payload.model_dump(exclude_none=True))
    return await get_data_settings(current_user)


@org_router.post("/export")
async def export_org(request: Request, current_user: User = Depends(get_current_user)):
    if not can(current_user.role, "org:export"):
        raise HTTPException(status_code=403, detail="Only organization admins can export organization data")
    db, org = await _org_for(current_user)
    archive = await data_lifecycle.build_export(db, str(org["_id"]))
    await audit.record(db, org_id=str(org["_id"]), action="org.data_exported", actor=current_user, request=request,
                       metadata={"bytes": len(archive)})
    stamp = datetime.utcnow().strftime("%Y%m%d")
    return Response(archive, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="novascan-export-{stamp}.zip"'})


@org_router.delete("")
async def delete_org(payload: DeleteOrg, request: Request, response: Response,
                     current_user: User = Depends(get_current_user)):
    db, org = await _org_for(current_user)
    if str(org.get("owner_id")) != str(current_user.id):
        raise HTTPException(status_code=403, detail="Only the organization owner can delete it")
    if payload.confirm_name.strip() != (org.get("name") or "").strip():
        raise HTTPException(status_code=400, detail="Type the organization's name exactly to confirm")
    counts = await data_lifecycle.delete_organization(db, str(org["_id"]), {"email": current_user.email})
    sessions.clear_refresh_cookie(response)
    return {"status": "deleted", "counts": counts}


@user_router.get("/export")
async def export_me(current_user: User = Depends(get_current_user)):
    db = get_database()
    user = await db["users"].find_one({"email": current_user.email})
    return await data_lifecycle.export_user(db, user)


@user_router.delete("")
async def delete_me(payload: DeleteAccount, request: Request, response: Response,
                    current_user: User = Depends(get_current_user)):
    if payload.confirm_email.strip().lower() != current_user.email.lower():
        raise HTTPException(status_code=400, detail="Type your email address exactly to confirm")
    db = get_database()
    user = await db["users"].find_one({"email": current_user.email})
    if user.get("current_org_id"):
        org = await db["organizations"].find_one({"_id": {"$in": data_lifecycle.org_values(user["current_org_id"])}})
        if org and str(org.get("owner_id")) == str(user["_id"]):
            raise HTTPException(status_code=400, detail="You own an organization. Transfer ownership or delete the organization first.")
        await audit.record(db, org_id=str(user["current_org_id"]), action="member.account_deleted",
                           actor=current_user, request=request, target_type="user", target_id=str(user["_id"]))
    await data_lifecycle.delete_user(db, user)
    sessions.clear_refresh_cookie(response)
    return {"status": "deleted"}


# --- Policy as code ----------------------------------------------------------

class PolicyText(BaseModel):
    content: str = Field(default="", max_length=64 * 1024)


@org_router.get("/policy")
async def get_org_policy(current_user: User = Depends(get_current_user)):
    import yaml
    _, org = await _org_for(current_user)
    policy = org.get("policy") or {}
    return {"policy": policy, "yaml": yaml.safe_dump(policy, sort_keys=False) if policy else "",
            "default_threshold": settings.DEFAULT_MERGE_BLOCK_THRESHOLD}


@org_router.put("/policy")
async def set_org_policy(payload: PolicyText, request: Request, current_user: User = Depends(get_current_user)):
    import yaml
    from app.services.policy import validate
    _require_admin(current_user)
    db, org = await _org_for(current_user)
    try:
        data = yaml.safe_load(payload.content) if payload.content.strip() else {}
    except yaml.YAMLError:
        raise HTTPException(status_code=422, detail="That isn't valid YAML")
    _, errors = validate(data, org=True)
    if errors:
        raise HTTPException(status_code=422, detail={"code": "invalid_policy", "message": "; ".join(errors), "errors": errors})
    await db["organizations"].update_one({"_id": org["_id"]}, {"$set": {"policy": data or {}}})
    await audit.record(db, org_id=str(org["_id"]), action="org.policy_changed", actor=current_user, request=request,
                       target_type="organization", target_id=str(org["_id"]), metadata={"policy": data or {}})
    return {"policy": data or {}}


@org_router.post("/policy/validate")
async def validate_repo_policy(payload: PolicyText, current_user: User = Depends(get_current_user)):
    """Check a .novascan.yml and show the policy it would produce for this organization."""
    from app.services.policy import effective, parse
    _, org = await _org_for(current_user)
    parsed, errors = parse(payload.content)
    result = effective(org.get("policy") or {}, {}, payload.content)
    return {"valid": not errors, "errors": result.errors, "parsed": parsed, "effective": result.summary()}


# --- Notification preferences ------------------------------------------------

class NotificationPrefs(BaseModel):
    high_risk_email: Optional[bool] = None
    weekly_digest: Optional[bool] = None
    min_score: Optional[int] = Field(default=None, ge=1, le=10)


@user_router.get("/notifications")
async def get_notification_prefs(current_user: User = Depends(get_current_user)):
    from app.services.notifications import preferences
    user = await get_database()["users"].find_one({"email": current_user.email})
    return preferences(user)


@user_router.put("/notifications")
async def set_notification_prefs(payload: NotificationPrefs, current_user: User = Depends(get_current_user)):
    from app.services.notifications import preferences
    db = get_database()
    updates = {f"notification_preferences.{k}": v for k, v in payload.model_dump(exclude_none=True).items()}
    if updates:
        await db["users"].update_one({"email": current_user.email}, {"$set": updates})
    return preferences(await db["users"].find_one({"email": current_user.email}))
