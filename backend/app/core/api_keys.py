"""Organization API keys for the public REST API.

Format: ``nsk_<8-char prefix>_<secret>``. Only the prefix (for display and
lookup) and a SHA-256 of the whole key are stored, so a database leak does not
leak usable keys. Each key has explicit scopes and an optional expiry.
"""
import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Tuple

from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from app.core import ratelimit
from app.core.database import get_database
from app.core.request_context import client_ip, org_id_var

KEY_PREFIX = "nsk_"

SCOPES = {
    "projects:read": "List projects and their merge-gate settings",
    "scans:read": "Read PR risk assessments and scanner findings",
    "feedback:write": "Mark alerts as useful or false positive",
    "compliance:read": "Read SOC 2 / ISO 27001 change-management evidence",
    "audit:read": "Read the organization audit log",
    "meetings:write": "Submit meeting transcripts for analysis",
}

_bearer = HTTPBearer(auto_error=False, description="Organization API key: `Authorization: Bearer nsk_...`")
_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Alternative to the Authorization header")


@dataclass
class ApiPrincipal:
    key_id: str
    org_id: str
    name: str
    scopes: List[str] = field(default_factory=list)
    actor_type: str = "api_key"

    # Shape-compatible with User for audit.record and shared helpers.
    @property
    def id(self) -> str:
        return f"api_key:{self.key_id}"

    @property
    def email(self) -> Optional[str]:
        return None

    @property
    def full_name(self) -> str:
        return f"API key “{self.name}”"

    @property
    def current_org_id(self) -> str:
        return self.org_id


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def generate() -> Tuple[str, str, str]:
    """Return (raw key shown once, display prefix, hash to store)."""
    prefix = secrets.token_hex(4)
    raw = f"{KEY_PREFIX}{prefix}_{secrets.token_urlsafe(32)}"
    return raw, prefix, hash_key(raw)


def _parse(raw: str) -> Optional[str]:
    if not raw or not raw.startswith(KEY_PREFIX):
        return None
    parts = raw[len(KEY_PREFIX):].split("_", 1)
    return parts[0] if len(parts) == 2 and len(parts[0]) == 8 else None


async def authenticate(request: Request,
                       bearer: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
                       header_key: Optional[str] = Depends(_header)) -> ApiPrincipal:
    raw = header_key or (bearer.credentials if bearer else None)
    prefix = _parse(raw or "")
    unauthorized = HTTPException(status_code=401, detail="Invalid or missing API key",
                                 headers={"WWW-Authenticate": "Bearer"})
    if not prefix:
        raise unauthorized
    await ratelimit.enforce(f"apikey-auth:{client_ip(request)}", 300, 60)
    db = get_database()
    key = await db["api_keys"].find_one({"prefix": prefix, "revoked_at": None})
    if not key or not hmac.compare_digest(key.get("key_hash", ""), hash_key(raw)):
        raise unauthorized
    if key.get("expires_at") and key["expires_at"] < datetime.utcnow():
        raise HTTPException(status_code=401, detail="This API key has expired")
    await ratelimit.enforce(f"apikey:{key['_id']}", int(key.get("rate_limit_per_minute") or 600), 60,
                            "API key rate limit exceeded")
    now = datetime.utcnow()
    last = key.get("last_used_at")
    if not last or (now - last).total_seconds() > 60:
        await db["api_keys"].update_one({"_id": key["_id"]}, {"$set": {"last_used_at": now,
                                                                       "last_used_ip": client_ip(request)}})
    org_id_var.set(key["org_id"])
    return ApiPrincipal(key_id=str(key["_id"]), org_id=key["org_id"], name=key.get("name") or "API key",
                        scopes=list(key.get("scopes") or []))


def require_scope(scope: str):
    if scope not in SCOPES:
        raise ValueError(f"Unknown scope {scope}")

    async def dependency(principal: ApiPrincipal = Depends(authenticate)) -> ApiPrincipal:
        if scope not in principal.scopes:
            raise HTTPException(status_code=403, detail=f"This API key is missing the {scope} scope")
        return principal
    return dependency
