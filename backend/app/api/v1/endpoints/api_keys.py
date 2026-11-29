"""Manage organization API keys (admins)."""
from datetime import datetime, timedelta
from typing import List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from app.api.v1.endpoints.auth import get_current_user
from app.core import api_keys
from app.core.database import get_database
from app.core.permissions import can
from app.models.user import User
from app.services import audit

router = APIRouter()
MAX_KEYS_PER_ORG = 50


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: List[str] = Field(min_length=1)
    expires_in_days: Optional[int] = Field(default=90, ge=1, le=730)

    @field_validator("scopes")
    @classmethod
    def known_scopes(cls, values: List[str]) -> List[str]:
        unknown = [v for v in values if v not in api_keys.SCOPES]
        if unknown:
            raise ValueError(f"Unknown scope(s): {', '.join(unknown)}")
        return sorted(set(values))


def _require(user: User) -> str:
    if not can(user.role, "api_keys:manage"):
        raise HTTPException(status_code=403, detail="Only organization admins can manage API keys")
    if not user.current_org_id:
        raise HTTPException(status_code=400, detail="Create an organization first")
    return str(user.current_org_id)


def _view(key: dict) -> dict:
    return {
        "id": str(key["_id"]),
        "name": key.get("name"),
        "prefix": f"{api_keys.KEY_PREFIX}{key.get('prefix')}_…",
        "scopes": key.get("scopes") or [],
        "created_at": key.get("created_at"),
        "created_by": key.get("created_by_email"),
        "expires_at": key.get("expires_at"),
        "last_used_at": key.get("last_used_at"),
        "revoked_at": key.get("revoked_at"),
    }


@router.get("/scopes")
async def list_scopes(current_user: User = Depends(get_current_user)):
    return {"scopes": [{"id": k, "description": v} for k, v in api_keys.SCOPES.items()]}


@router.get("/")
async def list_keys(current_user: User = Depends(get_current_user)):
    org_id = _require(current_user)
    rows = await get_database()["api_keys"].find({"org_id": org_id, "revoked_at": None}).sort("created_at", -1).to_list(200)
    return {"keys": [_view(k) for k in rows]}


@router.post("/")
async def create_key(payload: ApiKeyCreate, request: Request, current_user: User = Depends(get_current_user)):
    org_id = _require(current_user)
    db = get_database()
    if await db["api_keys"].count_documents({"org_id": org_id, "revoked_at": None}) >= MAX_KEYS_PER_ORG:
        raise HTTPException(status_code=400, detail=f"An organization can have at most {MAX_KEYS_PER_ORG} active keys")
    raw, prefix, key_hash = api_keys.generate()
    now = datetime.utcnow()
    key = {
        "_id": ObjectId(), "org_id": org_id, "name": payload.name.strip(), "prefix": prefix, "key_hash": key_hash,
        "scopes": payload.scopes, "created_at": now, "created_by": current_user.id,
        "created_by_email": current_user.email,
        "expires_at": now + timedelta(days=payload.expires_in_days) if payload.expires_in_days else None,
        "last_used_at": None, "revoked_at": None,
    }
    await db["api_keys"].insert_one(key)
    await audit.record(db, org_id=org_id, action="api_key.created", actor=current_user, request=request,
                       target_type="api_key", target_id=str(key["_id"]),
                       metadata={"name": key["name"], "scopes": payload.scopes, "key_prefix": prefix})
    return {**_view(key), "key": raw, "note": "Copy this key now. It won't be shown again."}


@router.delete("/{key_id}")
async def revoke_key(key_id: str, request: Request, current_user: User = Depends(get_current_user)):
    org_id = _require(current_user)
    if not ObjectId.is_valid(key_id):
        raise HTTPException(status_code=404, detail="API key not found")
    db = get_database()
    key = await db["api_keys"].find_one({"_id": ObjectId(key_id), "org_id": org_id, "revoked_at": None})
    if not key:
        raise HTTPException(status_code=404, detail="API key not found")
    await db["api_keys"].update_one({"_id": key["_id"]}, {"$set": {"revoked_at": datetime.utcnow(),
                                                                   "revoked_by": current_user.email}})
    await audit.record(db, org_id=org_id, action="api_key.revoked", actor=current_user, request=request,
                       target_type="api_key", target_id=key_id, metadata={"name": key.get("name")})
    return {"status": "revoked"}
