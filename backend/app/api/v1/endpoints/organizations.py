from fastapi import APIRouter, Depends, HTTPException, Body, Query, Request
from typing import Any, List, Dict, Optional
from pydantic import EmailStr, BaseModel, Field
from datetime import datetime, timedelta
from bson import ObjectId
import hashlib
import re
import secrets
from urllib.parse import urlencode

# Models
from app.models.organization import Organization, OrganizationCreate, OrganizationUpdate
from app.models.user import User

# Core & Utils
from app.api.v1.endpoints.auth import get_current_user
from app.core.database import get_database
from app.core import sessions
from app.core.config import settings
from app.core.permissions import INVITABLE_ROLES, can
from app.core.ratelimit import rate_limit
from app.services import audit
from app.services.delivery.email_service import send_invite_email

router = APIRouter()


def _id_values(value):
    """Include both legacy string IDs and Mongo ObjectIds in lookups."""
    if value is None:
        return []
    text = str(value)
    values = [text]
    if ObjectId.is_valid(text):
        values.append(ObjectId(text))
    return values

# --- Helper Schema ---
class MemberAddRequest(BaseModel):
    email: EmailStr
    name: str
    role: str = "employee"
    project_id: Optional[str] = None

class JoinOrgRequest(BaseModel):
    token: str 
    role: str = "employee"

# 1. CREATE ORGANIZATION
@router.post("/", response_model=Organization)
async def create_organization(
    org_in: OrganizationCreate,
    current_user: User = Depends(get_current_user)
):
    db = get_database()
    
    new_org = {
        "_id": str(ObjectId()),
        "name": org_in.name,
        "slug": org_in.slug,
        "logo": org_in.logo,
        "website_url": org_in.website_url,
        "linkedin_url": org_in.linkedin_url,
        "owner_id": current_user.id,
        "admin_ids": [current_user.id], 
        "manager_ids": [],
        "employee_ids": [],
        "created_at": datetime.utcnow()
    }

    await db["organizations"].insert_one(new_org)

    # Update User
    await db["users"].update_one(
        {"_id": current_user.id},
        {"$set": {"current_org_id": new_org["_id"], "role": "admin"}}
    )
    
    return new_org

# 2. ADD MEMBERS (by invitation)
@router.post("/members")
async def add_member_to_org(
    payload: MemberAddRequest,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    """Invite someone by email. They join when they accept the emailed link."""
    invite = await _create_invite(
        InviteCreate(email=payload.email, role=payload.role, project_id=payload.project_id, name=payload.name),
        request, current_user,
    )
    return {"status": "invited", "message": f"Invitation sent to {payload.email}", **invite}

# 3. REMOVE MEMBERS
@router.delete("/members/{user_id}")
async def remove_member_from_org(
    user_id: str,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    if current_user.role not in ("admin", "hr", "manager"):
        raise HTTPException(status_code=403, detail="You do not have permission to remove organization members")
    
    db = get_database()
    org_id = current_user.current_org_id

    id_query = {"$or": [{"_id": user_id}]}
    if ObjectId.is_valid(user_id):
        id_query["$or"].append({"_id": ObjectId(user_id)})
    target_user = await db["users"].find_one(id_query)
    if not target_user or str(target_user.get("current_org_id")) != str(org_id):
        raise HTTPException(status_code=404, detail="Organization member not found")
    if current_user.role == "manager" and target_user.get("role") not in ("employee", "viewer"):
        raise HTTPException(status_code=403, detail="Managers can remove employee members only")
    org = await _load_org(db, org_id)
    if org and str(org.get("owner_id")) == str(target_user["_id"]):
        raise HTTPException(status_code=400, detail="Transfer ownership before removing the organization owner")
    if current_user.role == "hr" and target_user.get("role") == "admin":
        raise HTTPException(status_code=403, detail="HR cannot remove admins")

    target_id = target_user["_id"]
    id_values = [target_id, str(target_id)]
    
    await db["organizations"].update_one(
        {"_id": org_id},
        {"$pull": {"admin_ids": {"$in": id_values}, "manager_ids": {"$in": id_values}, "employee_ids": {"$in": id_values}}}
    )
    
    await db["users"].update_one(
        {"_id": target_id},
        {"$unset": {"current_org_id": ""}, "$set": {"role": "user"}}
    )
    
    # Cleanup from projects
    await db["projects"].update_many(
        {"organization_id": org_id},
        {"$pull": {"employee_ids": {"$in": id_values}}}
    )
    # Access ends now, not when the current token expires.
    await sessions.revoke_all(db, str(target_id), "removed_from_org")
    await audit.record(db, org_id=org_id, action="member.removed", actor=current_user, request=request,
                       target_type="user", target_id=str(target_id),
                       metadata={"email": target_user.get("email"), "role": target_user.get("role")})

    return {"status": "success", "message": "Member removed"}

# 4. DASHBOARD (/me) - 🚨 FIXED 🚨
@router.get("/me")
async def get_my_organization_details(current_user: User = Depends(get_current_user)):
    db = get_database()
    
    if not current_user.current_org_id:
        return {"organization": None, "role": current_user.role, "stats": {}, "projects": []}
        
    # Robust Lookup (String OR ObjectId)
    org_query = {"_id": current_user.current_org_id}
    if ObjectId.is_valid(current_user.current_org_id):
        org_query = {"$or": [
            {"_id": current_user.current_org_id},
            {"_id": ObjectId(current_user.current_org_id)}
        ]}

    org = await db["organizations"].find_one(org_query)
    
    if not org:
        return {"organization": None, "role": current_user.role, "stats": {}, "projects": []}

    # 1. Convert Org ID to String (Prevents Crash)
    org["_id"] = str(org["_id"])

    # Determine projects based on Role
    project_query = {"organization_id": {"$in": _id_values(org["_id"])}}
    
    if current_user.role == "manager":
        project_query["$or"] = [
            {"manager_id": {"$in": _id_values(current_user.id)}},
            {"employee_ids": {"$in": _id_values(current_user.id)}},
        ]
    elif current_user.role == "employee":
        project_query["employee_ids"] = {"$in": _id_values(current_user.id)}
    
    projects = await db["projects"].find(project_query).to_list(100)
    
    # 2. Convert Project IDs to Strings (Prevents Crash)
    for p in projects:
        p["_id"] = str(p["_id"])
        if "organization_id" in p:
            p["organization_id"] = str(p["organization_id"])
        if "manager_id" in p:
            p["manager_id"] = str(p["manager_id"])
        if "employee_ids" in p:
            p["employee_ids"] = [str(value) for value in p["employee_ids"]]

    stats = {
        "total_admins": len(org.get("admin_ids", [])),
        "total_managers": len(org.get("manager_ids", [])),
        "total_employees": len(org.get("employee_ids", [])),
        "active_projects": len(projects)
    }

    org.pop("sso_client_secret", None)
    if isinstance(org.get("sso"), dict):
        org["sso"] = {k: v for k, v in org["sso"].items() if k != "client_secret"}
    return {
        "organization": org,
        "role": current_user.role,
        "is_owner": str(org.get("owner_id")) == str(current_user.id),
        "stats": stats,
        "projects": projects
    }

# 5. UPDATE ORGANIZATION
@router.put("/{org_id}")
async def update_organization(
    org_id: str,
    request: Request,
    org_update: OrganizationUpdate = Body(...),
    current_user: User = Depends(get_current_user)
):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Only Admins can update organization")

    db = get_database()
    
    if org_id != current_user.current_org_id:
        raise HTTPException(status_code=403, detail="Unauthorized")

    update_data = org_update.dict(exclude_unset=True)
    
    if not update_data:
         raise HTTPException(status_code=400, detail="No data provided")

    await db["organizations"].update_one(
        {"_id": org_id},
        {"$set": update_data}
    )
    await audit.record(db, org_id=org_id, action="org.updated", actor=current_user, request=request,
                       target_type="organization", target_id=org_id, metadata={"fields": sorted(update_data)})

    return {"status": "success", "message": "Organization updated"}

# 6. JOIN ORGANIZATION (retired)
@router.post("/join/{org_id}")
async def join_organization(org_id: str):
    """Joining by organization ID was replaced by email invitations."""
    raise HTTPException(status_code=410, detail="Joining by organization ID is no longer supported. "
                                                "Ask an admin to invite you, then open the link in the email.")

# 7. MEMBER LIST
@router.get("/members/list")
async def get_organization_members(
    search: Optional[str] = Query(default=None, min_length=1, max_length=100),
    member_ids: Optional[str] = Query(default=None, max_length=20000),
    limit: int = Query(default=1000, ge=1, le=2000),
    current_user: User = Depends(get_current_user),
):
    db = get_database()
    
    if not current_user.current_org_id:
        raise HTTPException(status_code=400, detail="No organization found")

    org = await db["organizations"].find_one({"_id": current_user.current_org_id})
    # Fallback lookup
    if not org and ObjectId.is_valid(current_user.current_org_id):
         org = await db["organizations"].find_one({"_id": ObjectId(current_user.current_org_id)})

    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    role_lists = (
        ("admin", org.get("admin_ids", [])),
        ("manager", org.get("manager_ids", [])),
        ("hr", org.get("hr_ids", [])),
        ("employee", org.get("employee_ids", [])),
    )
    role_by_id = {}
    raw_member_ids = []
    for role, ids in role_lists:
        for member_id in ids:
            key = str(member_id)
            role_by_id[key] = role
            raw_member_ids.append(member_id)
            if ObjectId.is_valid(key):
                raw_member_ids.append(ObjectId(key))

    # Some organization records predate dedicated HR role lists. Include HR
    # users attached directly through current_org_id so admins can assign them
    # as cross-team observers without losing older organization records.
    org_id_values = [str(org["_id"])]
    if ObjectId.is_valid(str(org["_id"])):
        org_id_values.append(ObjectId(str(org["_id"])))
    hr_users = await db["users"].find(
        {"current_org_id": {"$in": org_id_values}, "role": "hr"}, {"_id": 1}
    ).to_list(length=limit)
    for hr_user in hr_users:
        member_id = str(hr_user.get("_id"))
        role_by_id[member_id] = "hr"
        raw_member_ids.append(hr_user["_id"])

    # MongoDB distinguishes a string ID from an ObjectId with the same text.
    # Keep both forms in the query; deduplicating by str(value) silently
    # discarded the string form used by existing NovaScan user documents.
    unique_ids = []
    seen_typed_ids = set()
    for value in raw_member_ids:
        typed_key = (type(value).__name__, str(value))
        if typed_key not in seen_typed_ids:
            seen_typed_ids.add(typed_key)
            unique_ids.append(value)
    if member_ids:
        requested_ids = {value.strip() for value in member_ids.split(",") if value.strip()}
        unique_ids = [value for value in unique_ids if str(value) in requested_ids]
    user_query = {"_id": {"$in": unique_ids}}
    if search and search.strip():
        pattern = re.escape(search.strip())
        user_query["$or"] = [
            {"full_name": {"$regex": pattern, "$options": "i"}},
            {"name": {"$regex": pattern, "$options": "i"}},
            {"email": {"$regex": pattern, "$options": "i"}},
            {"role": {"$regex": pattern, "$options": "i"}},
        ]
    result_limit = min(limit, 50) if search else limit
    user_cursor = db["users"].find(
        user_query,
        {"_id": 1, "name": 1, "full_name": 1, "email": 1, "role": 1,
         "profile_image": 1, "picture": 1, "avatar": 1, "current_org_id": 1}
    ).sort([("full_name", 1), ("email", 1)]).limit(result_limit + (1 if search else 0))
    users = await user_cursor.to_list(length=result_limit + (1 if search else 0))
    has_more = bool(search and len(users) > result_limit)
    if has_more:
        users = users[:result_limit]

    organization_id = str(org["_id"])
    project_org_ids = [organization_id]
    if ObjectId.is_valid(organization_id):
        project_org_ids.append(ObjectId(organization_id))
    org_projects = await db["projects"].find(
        {"organization_id": {"$in": project_org_ids}},
        {"_id": 1, "name": 1, "manager_id": 1, "employee_ids": 1}
    ).to_list(length=1000)

    project_assignments: Dict[str, List[Dict[str, str]]] = {}
    for project in org_projects:
        project_id = str(project.get("_id", ""))
        project_info = {"id": project_id, "name": project.get("name") or "Untitled project"}
        assigned_ids = [project.get("manager_id"), *(project.get("employee_ids") or [])]
        for assigned_id in assigned_ids:
            if assigned_id is not None:
                project_assignments.setdefault(str(assigned_id), []).append(project_info)

    members = []
    seen = set()
    org_name = org.get("name") or ""
    for user in users:
        user_id = str(user.get("_id", ""))
        if not user_id or user_id in seen:
            continue
        seen.add(user_id)
        assignments = project_assignments.get(user_id, [])
        member = {
            "_id": user_id,
            "employee_id": f"#{user_id[-6:].upper()}" if len(user_id) >= 6 else f"#{user_id.upper()}",
            "name": user.get("full_name") or user.get("name") or "",
            "email": user.get("email") or "",
            "role": user.get("role") if user.get("role") in ("admin", "manager", "hr", "employee") else role_by_id.get(user_id, "employee"),
            "profile_image": user.get("profile_image") or user.get("picture") or user.get("avatar"),
            "organization_name": org_name,
            "projects": assignments,
            "project": ", ".join(item["name"] for item in assignments),
        }
        members.append(member)

    return {"members": members, "organization_name": org_name, "has_more": has_more}


# ---------------------------------------------------------------------------
# Invitations
# ---------------------------------------------------------------------------

INVITE_TTL_DAYS = 7
ROLE_LISTS = {"admin": "admin_ids", "manager": "manager_ids", "hr": "employee_ids",
              "employee": "employee_ids", "viewer": "employee_ids"}


class InviteCreate(BaseModel):
    email: EmailStr
    role: str = "employee"
    project_id: Optional[str] = None
    name: Optional[str] = Field(default=None, max_length=80)


class InviteAccept(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class MemberUpdate(BaseModel):
    role: Optional[str] = None
    name: Optional[str] = Field(default=None, max_length=80)


class OwnershipTransfer(BaseModel):
    new_owner_id: str


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def _load_org(db, org_id) -> Optional[Dict[str, Any]]:
    if not org_id:
        return None
    values: List[Any] = [str(org_id)]
    if ObjectId.is_valid(str(org_id)):
        values.append(ObjectId(str(org_id)))
    return await db["organizations"].find_one({"_id": {"$in": values}})


def _invite_status(invite: Dict[str, Any]) -> str:
    if invite.get("accepted_at"):
        return "accepted"
    if invite.get("revoked_at"):
        return "revoked"
    if invite.get("expires_at") and invite["expires_at"] < datetime.utcnow():
        return "expired"
    return "pending"


def _invite_view(invite: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(invite["_id"]),
        "email": invite.get("email"),
        "name": invite.get("name"),
        "role": invite.get("role"),
        "project_id": invite.get("project_id"),
        "invited_by": invite.get("invited_by_email"),
        "created_at": invite.get("created_at"),
        "expires_at": invite.get("expires_at"),
        "status": _invite_status(invite),
    }


def _check_can_grant(current_user: User, role: str) -> str:
    role = (role or "").strip().lower()
    if role not in INVITABLE_ROLES:
        raise HTTPException(status_code=422, detail=f"Role must be one of: {', '.join(INVITABLE_ROLES)}")
    if not can(current_user.role, "members:manage"):
        raise HTTPException(status_code=403, detail="Only admins and HR can manage members")
    if current_user.role == "hr" and role == "admin":
        raise HTTPException(status_code=403, detail="HR cannot grant admin access")
    return role


async def _send_invite(db, invite: Dict[str, Any], token: str, org: Dict[str, Any], inviter: User) -> str:
    accept_url = f"{settings.FRONTEND_URL.rstrip('/')}/invite?{urlencode({'token': token})}"
    sent = await send_invite_email(invite["email"], org.get("name") or "your organization",
                                   inviter.full_name or inviter.email, invite["role"], accept_url)
    await db["org_invites"].update_one({"_id": invite["_id"]}, {"$set": {"email_sent": bool(sent)}})
    return accept_url


def _id_query_values(value: str) -> List[Any]:
    return [value] + ([ObjectId(value)] if ObjectId.is_valid(value) else [])


async def _create_invite(payload: InviteCreate, request: Request, current_user: User) -> Dict[str, Any]:
    role = _check_can_grant(current_user, payload.role)
    db = get_database()
    org_id = current_user.current_org_id
    org = await _load_org(db, org_id)
    if not org:
        raise HTTPException(status_code=400, detail="Create an organization first")
    email = payload.email.strip().lower()

    if payload.project_id:
        project = await db["projects"].find_one({"_id": {"$in": _id_query_values(payload.project_id)}})
        if not project or str(project.get("organization_id")) != str(org_id):
            raise HTTPException(status_code=404, detail="Project not found in your organization")

    existing = await db["users"].find_one({"email": email})
    if existing and existing.get("current_org_id"):
        if str(existing["current_org_id"]) == str(org_id):
            raise HTTPException(status_code=409, detail="This person is already a member")
        raise HTTPException(status_code=409, detail="This account already belongs to another organization")

    # One live invite per email: revoke any older pending one.
    await db["org_invites"].update_many(
        {"org_id": str(org_id), "email": email, "accepted_at": None, "revoked_at": None},
        {"$set": {"revoked_at": datetime.utcnow(), "revoked_reason": "superseded"}},
    )
    token = secrets.token_urlsafe(32)
    invite = {
        "_id": ObjectId(),
        "org_id": str(org_id),
        "email": email,
        "name": (payload.name or "").strip() or None,
        "role": role,
        "project_id": payload.project_id,
        "token_hash": _hash_token(token),
        "invited_by": current_user.id,
        "invited_by_email": current_user.email,
        "created_at": datetime.utcnow(),
        "expires_at": datetime.utcnow() + timedelta(days=INVITE_TTL_DAYS),
        "accepted_at": None,
        "revoked_at": None,
    }
    await db["org_invites"].insert_one(invite)
    accept_url = await _send_invite(db, invite, token, org, current_user)
    await audit.record(db, org_id=org_id, action="member.invited", actor=current_user, request=request,
                       target_type="invite", target_id=str(invite["_id"]), metadata={"email": email, "role": role})
    invite = await db["org_invites"].find_one({"_id": invite["_id"]})
    view = _invite_view(invite)
    # Returned to the admin so the link can be shared when email isn't configured.
    view["accept_url"] = accept_url
    view["email_sent"] = bool(invite.get("email_sent"))
    return view


@router.post("/invites")
async def create_invite(payload: InviteCreate, request: Request, current_user: User = Depends(get_current_user)):
    return await _create_invite(payload, request, current_user)


@router.get("/invites")
async def list_invites(include_closed: bool = False, current_user: User = Depends(get_current_user)):
    if not can(current_user.role, "members:manage"):
        raise HTTPException(status_code=403, detail="Only admins and HR can view invitations")
    db = get_database()
    rows = await db["org_invites"].find({"org_id": str(current_user.current_org_id)}).sort("created_at", -1).to_list(500)
    views = [_invite_view(r) for r in rows]
    if not include_closed:
        views = [v for v in views if v["status"] == "pending"]
    return {"invites": views}


async def _org_invite_or_404(db, invite_id: str, current_user: User) -> Dict[str, Any]:
    if not can(current_user.role, "members:manage") or not ObjectId.is_valid(invite_id):
        raise HTTPException(status_code=404, detail="Invitation not found")
    invite = await db["org_invites"].find_one({"_id": ObjectId(invite_id), "org_id": str(current_user.current_org_id)})
    if not invite:
        raise HTTPException(status_code=404, detail="Invitation not found")
    return invite


@router.delete("/invites/{invite_id}")
async def revoke_invite(invite_id: str, request: Request, current_user: User = Depends(get_current_user)):
    db = get_database()
    invite = await _org_invite_or_404(db, invite_id, current_user)
    if _invite_status(invite) != "pending":
        raise HTTPException(status_code=404, detail="Invitation not found")
    await db["org_invites"].update_one({"_id": invite["_id"]}, {"$set": {"revoked_at": datetime.utcnow()}})
    await audit.record(db, org_id=current_user.current_org_id, action="member.invite_revoked", actor=current_user,
                       request=request, target_type="invite", target_id=invite_id, metadata={"email": invite["email"]})
    return {"status": "revoked"}


@router.post("/invites/{invite_id}/resend")
async def resend_invite(invite_id: str, request: Request, current_user: User = Depends(get_current_user)):
    db = get_database()
    invite = await _org_invite_or_404(db, invite_id, current_user)
    if _invite_status(invite) not in ("pending", "expired"):
        raise HTTPException(status_code=404, detail="Invitation not found")
    # New token each time; the old link stops working.
    token = secrets.token_urlsafe(32)
    await db["org_invites"].update_one({"_id": invite["_id"]}, {"$set": {
        "token_hash": _hash_token(token), "expires_at": datetime.utcnow() + timedelta(days=INVITE_TTL_DAYS)}})
    org = await _load_org(db, current_user.current_org_id)
    accept_url = await _send_invite(db, invite, token, org, current_user)
    await audit.record(db, org_id=current_user.current_org_id, action="member.invite_resent", actor=current_user,
                       request=request, target_type="invite", target_id=invite_id)
    invite = await db["org_invites"].find_one({"_id": invite["_id"]})
    return {**_invite_view(invite), "accept_url": accept_url, "email_sent": bool(invite.get("email_sent"))}


async def _invite_by_token(db, token: str) -> Dict[str, Any]:
    invite = await db["org_invites"].find_one({"token_hash": _hash_token(token)})
    if not invite or _invite_status(invite) != "pending":
        raise HTTPException(status_code=404, detail="This invitation is invalid or has expired. Ask for a new one.")
    return invite


def _mask_email(email: str) -> str:
    name, _, domain = email.partition("@")
    return (name[:2] + "*" * max(1, len(name) - 2)) + "@" + domain


@router.get("/invites/lookup", dependencies=[Depends(rate_limit("invite-lookup", 30, 300))])
async def lookup_invite(token: str = Query(..., min_length=20, max_length=200)):
    """Public preview of an invite so the accept page can show what you're joining."""
    db = get_database()
    invite = await _invite_by_token(db, token)
    org = await _load_org(db, invite["org_id"])
    return {"organization_name": (org or {}).get("name"), "role": invite["role"],
            "email_hint": _mask_email(invite["email"]), "expires_at": invite["expires_at"],
            "sso_required": bool(((org or {}).get("sso") or {}).get("enforced"))}


@router.post("/invites/accept", dependencies=[Depends(rate_limit("invite-accept", 20, 300))])
async def accept_invite(payload: InviteAccept, request: Request, current_user: User = Depends(get_current_user)):
    db = get_database()
    invite = await _invite_by_token(db, payload.token)
    if invite["email"].lower() != current_user.email.lower():
        raise HTTPException(status_code=403, detail=f"This invitation is for {_mask_email(invite['email'])}. "
                                                    "Sign in with that email to accept it.")
    if current_user.current_org_id and str(current_user.current_org_id) != invite["org_id"]:
        raise HTTPException(status_code=409, detail="You already belong to another organization")
    org = await _load_org(db, invite["org_id"])
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    # Claim the invite atomically so it can't be used twice.
    claimed = await db["org_invites"].find_one_and_update(
        {"_id": invite["_id"], "accepted_at": None, "revoked_at": None},
        {"$set": {"accepted_at": datetime.utcnow(), "accepted_by": current_user.id}},
    )
    if not claimed:
        raise HTTPException(status_code=404, detail="This invitation was already used")

    await _set_membership(db, org, current_user.id, invite["role"])
    updates = {"current_org_id": str(org["_id"]), "role": invite["role"]}
    if invite.get("name") and not current_user.full_name:
        updates["full_name"] = invite["name"]
    await db["users"].update_one({"_id": current_user.id}, {"$set": updates})
    if invite.get("project_id"):
        await db["projects"].update_one({"_id": {"$in": _id_query_values(invite["project_id"])}},
                                        {"$addToSet": {"employee_ids": current_user.id}})
    await audit.record(db, org_id=str(org["_id"]), action="member.joined", actor=current_user, request=request,
                       target_type="invite", target_id=str(invite["_id"]), metadata={"role": invite["role"]})
    user = await db["users"].find_one({"_id": current_user.id})
    return {"status": "joined", "organization_name": org.get("name"), "role": invite["role"],
            "access_token": sessions.access_token_for(user, current_user.session_id)}


async def _set_membership(db, org: Dict[str, Any], user_id: str, role: str) -> None:
    values = [user_id, str(user_id)] + ([ObjectId(str(user_id))] if ObjectId.is_valid(str(user_id)) else [])
    await db["organizations"].update_one({"_id": org["_id"]}, {"$pull": {
        "admin_ids": {"$in": values}, "manager_ids": {"$in": values}, "employee_ids": {"$in": values}}})
    await db["organizations"].update_one({"_id": org["_id"]}, {"$addToSet": {ROLE_LISTS[role]: str(user_id)}})


# ---------------------------------------------------------------------------
# Member roles & ownership
# ---------------------------------------------------------------------------

@router.put("/members/{user_id}")
async def update_member(user_id: str, payload: MemberUpdate, request: Request,
                        current_user: User = Depends(get_current_user)):
    db = get_database()
    org = await _load_org(db, current_user.current_org_id)
    target = await db["users"].find_one({"_id": {"$in": _id_query_values(user_id)}})
    if not org or not target or str(target.get("current_org_id")) != str(org["_id"]):
        raise HTTPException(status_code=404, detail="Organization member not found")

    updates: Dict[str, Any] = {}
    if payload.name is not None and payload.name.strip():
        if not can(current_user.role, "members:manage"):
            raise HTTPException(status_code=403, detail="Only admins and HR can edit members")
        updates["full_name"] = payload.name.strip()

    old_role = target.get("role")
    if payload.role is not None and payload.role.strip().lower() != old_role:
        new_role = _check_can_grant(current_user, payload.role)
        if str(org.get("owner_id")) == str(target["_id"]):
            raise HTTPException(status_code=400, detail="The owner's role can't be changed. Transfer ownership first.")
        if current_user.role == "hr" and old_role == "admin":
            raise HTTPException(status_code=403, detail="HR cannot change an admin's role")
        if str(target["_id"]) == str(current_user.id):
            raise HTTPException(status_code=400, detail="You can't change your own role")
        updates["role"] = new_role
        await _set_membership(db, org, str(target["_id"]), new_role)

    if not updates:
        return {"status": "unchanged"}
    await db["users"].update_one({"_id": target["_id"]}, {"$set": updates})
    if "role" in updates:
        await audit.record(db, org_id=str(org["_id"]), action="member.role_changed", actor=current_user,
                           request=request, target_type="user", target_id=str(target["_id"]),
                           metadata={"email": target.get("email"), "from": old_role, "to": updates["role"]})
    if "full_name" in updates:
        await audit.record(db, org_id=str(org["_id"]), action="member.updated", actor=current_user,
                           request=request, target_type="user", target_id=str(target["_id"]),
                           metadata={"fields": ["full_name"]})
    return {"status": "success", "message": "Member updated"}


@router.post("/transfer-ownership")
async def transfer_ownership(payload: OwnershipTransfer, request: Request,
                             current_user: User = Depends(get_current_user)):
    db = get_database()
    org = await _load_org(db, current_user.current_org_id)
    if not org or str(org.get("owner_id")) != str(current_user.id):
        raise HTTPException(status_code=403, detail="Only the organization owner can transfer ownership")
    target = await db["users"].find_one({"_id": {"$in": _id_query_values(payload.new_owner_id)}})
    if not target or str(target.get("current_org_id")) != str(org["_id"]):
        raise HTTPException(status_code=404, detail="The new owner must be a member of this organization")
    await _set_membership(db, org, str(target["_id"]), "admin")
    await db["users"].update_one({"_id": target["_id"]}, {"$set": {"role": "admin"}})
    await db["organizations"].update_one({"_id": org["_id"]}, {"$set": {"owner_id": str(target["_id"])}})
    await audit.record(db, org_id=str(org["_id"]), action="org.ownership_transferred", actor=current_user,
                       request=request, target_type="user", target_id=str(target["_id"]),
                       metadata={"from": current_user.email, "to": target.get("email")})
    return {"status": "transferred", "owner_id": str(target["_id"])}
