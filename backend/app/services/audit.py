"""Organization audit log: who did what, when, from where.

Writes never raise: an audit failure must not break the action being
audited. Entries are append-only through the API (there is no update or
delete endpoint); retention is enforced by the scheduled cleanup job.
"""
import logging
from datetime import datetime
from typing import Any, Dict, Optional

from bson import ObjectId
from starlette.requests import Request

from app.core.request_context import client_ip, request_id_var, request_var, user_agent

logger = logging.getLogger(__name__)

# Keys that must never land in an audit entry, at any depth.
_REDACT = ("password", "secret", "token", "api_key", "private_key", "client_secret", "code")


def _clean(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            key = str(k)
            if any(marker in key.lower() for marker in _REDACT) and not key.lower().endswith(("_id", "_count", "_prefix", "_set")):
                out[key] = "[redacted]"
            else:
                out[key] = _clean(v, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [_clean(v, depth + 1) for v in list(value)[:50]]
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, str) and len(value) > 500:
        return value[:500] + "…"
    return value


def _actor_fields(actor: Any) -> Dict[str, Any]:
    if actor is None:
        return {"actor_type": "system", "actor_id": None, "actor_email": None}
    if isinstance(actor, str):
        return {"actor_type": "system", "actor_id": None, "actor_email": None, "actor_name": actor}
    if isinstance(actor, dict):
        return {
            "actor_type": actor.get("actor_type", "user"),
            "actor_id": str(actor.get("_id") or actor.get("id") or "") or None,
            "actor_email": actor.get("email"),
            "actor_name": actor.get("name") or actor.get("full_name"),
        }
    return {
        "actor_type": getattr(actor, "actor_type", "user"),
        "actor_id": str(getattr(actor, "id", "") or "") or None,
        "actor_email": getattr(actor, "email", None),
        "actor_name": getattr(actor, "full_name", None),
    }


async def record(db, *, org_id: Optional[str], action: str, actor: Any = None,
                 target_type: Optional[str] = None, target_id: Optional[str] = None,
                 metadata: Optional[Dict[str, Any]] = None, request: Optional[Request] = None,
                 outcome: str = "success") -> None:
    if db is None:
        return
    if request is None:
        request = request_var.get()
    try:
        entry = {
            "_id": ObjectId(),
            "org_id": str(org_id) if org_id else None,
            "action": action,
            "outcome": outcome,
            "target_type": target_type,
            "target_id": str(target_id) if target_id is not None else None,
            "metadata": _clean(metadata or {}),
            "ip": client_ip(request) if request is not None else None,
            "user_agent": user_agent(request) if request is not None else None,
            "request_id": request_id_var.get(),
            "created_at": datetime.utcnow(),
        }
        entry.update(_actor_fields(actor))
        await db["audit_logs"].insert_one(entry)
    except Exception:  # pragma: no cover - logged, never raised
        logger.exception("Failed to write audit entry", extra={"audit_action": action})


def serialize(entry: Dict[str, Any]) -> Dict[str, Any]:
    created = entry.get("created_at")
    return {
        "id": str(entry.get("_id")),
        "action": entry.get("action"),
        "outcome": entry.get("outcome", "success"),
        "actor_type": entry.get("actor_type"),
        "actor_id": entry.get("actor_id"),
        "actor_email": entry.get("actor_email"),
        "actor_name": entry.get("actor_name"),
        "target_type": entry.get("target_type"),
        "target_id": entry.get("target_id"),
        "metadata": entry.get("metadata") or {},
        "ip": entry.get("ip"),
        "user_agent": entry.get("user_agent"),
        "request_id": entry.get("request_id"),
        "created_at": created.isoformat() + "Z" if hasattr(created, "isoformat") else created,
    }
