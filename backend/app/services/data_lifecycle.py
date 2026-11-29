"""Organization data lifecycle: retention, export and deletion.

ORG_COLLECTIONS lists every collection that holds organization data and the
field linking it to the org. Export, deletion and retention all read it, so a
new collection only has to be added here.
"""
import io
import json
import zipfile
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from bson import ObjectId

from app.core.config import settings

ORG_COLLECTIONS: List[Tuple[str, str]] = [
    ("projects", "organization_id"),
    ("scans", "org_id"),
    ("teams", "organization_id"),
    ("standups", "organization_id"),
    ("standup_tasks", "organization_id"),
    ("calendar_events", "organization_id"),
    ("google_calendar_connections", "org_id"),
    ("oauth_connections", "org_id"),
    ("raw_events", "org_id"),
    ("events", "org_id"),
    ("calibration_models", "org_id"),
    ("org_invites", "org_id"),
    ("api_keys", "org_id"),
    ("jobs", "org_id"),
    ("sessions", "org_id"),
    ("audit_logs", "org_id"),
]

# Collections whose rows age out under the org's retention setting, by timestamp field.
RETENTION_COLLECTIONS: List[Tuple[str, str, str]] = [
    ("scans", "org_id", "timestamp"),
    ("events", "org_id", "timestamp"),
    ("raw_events", "org_id", "received_at"),
]

# Never included in an export.
_EXPORT_SKIP = {"sessions", "jobs", "oauth_connections", "google_calendar_connections", "api_keys"}
_SECRET_MARKERS = ("password", "secret", "token", "key_hash", "private_key", "encrypted", "mfa_", "code_verifier",
                   "refresh_hash", "api_key")


def org_values(org_id: Any) -> List[Any]:
    text = str(org_id)
    return [text] + ([ObjectId(text)] if ObjectId.is_valid(text) else [])


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("[redacted]" if any(m in str(k).lower() for m in _SECRET_MARKERS) else _redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


def _json_default(value: Any) -> Any:
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat() + "Z"
    if isinstance(value, bytes):
        return None
    return str(value)


async def _org_member_ids(db, org_id: str) -> List[Any]:
    users = await db["users"].find({"current_org_id": {"$in": org_values(org_id)}}, {"_id": 1}).to_list(100_000)
    return [u["_id"] for u in users]


async def build_export(db, org_id: str) -> bytes:
    """A zip with one JSON file per collection, secrets redacted."""
    buffer = io.BytesIO()
    values = org_values(org_id)
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        org = await db["organizations"].find_one({"_id": {"$in": values}})
        archive.writestr("organization.json", json.dumps(_redact(org or {}), default=_json_default, indent=2))
        members = await db["users"].find({"current_org_id": {"$in": values}}).to_list(100_000)
        archive.writestr("members.json", json.dumps(
            [_redact({k: v for k, v in m.items() if k not in ("profile_image",)}) for m in members],
            default=_json_default, indent=2))
        counts = {"members": len(members)}
        for name, field in ORG_COLLECTIONS:
            if name in _EXPORT_SKIP:
                continue
            rows = await db[name].find({field: {"$in": values}}).to_list(500_000)
            counts[name] = len(rows)
            archive.writestr(f"{name}.json", json.dumps(_redact(rows), default=_json_default, indent=2))
        archive.writestr("manifest.json", json.dumps({
            "organization_id": str(org_id), "exported_at": datetime.utcnow().isoformat() + "Z",
            "format": "NovaScan organization export v1", "counts": counts,
            "note": "Credentials, tokens and session data are excluded. Source code is never stored by NovaScan.",
        }, indent=2))
    return buffer.getvalue()


async def delete_organization(db, org_id: str, deleted_by: Dict[str, Any]) -> Dict[str, int]:
    """Permanently delete an organization and everything linked to it."""
    values = org_values(org_id)
    org = await db["organizations"].find_one({"_id": {"$in": values}})
    counts: Dict[str, int] = {}
    project_ids: List[Any] = []
    for p in await db["projects"].find({"organization_id": {"$in": values}}, {"_id": 1}).to_list(100_000):
        project_ids += org_values(p["_id"])
    for name, field in ORG_COLLECTIONS:
        result = await db[name].delete_many({field: {"$in": values}})
        counts[name] = getattr(result, "deleted_count", 0)
    if project_ids:
        # Older standups and connections were keyed by project only.
        for name in ("standups", "oauth_connections", "scans", "events"):
            result = await db[name].delete_many({"project_id": {"$in": project_ids + [str(p) for p in project_ids]}})
            counts[name] = counts.get(name, 0) + getattr(result, "deleted_count", 0)
    member_ids = await _org_member_ids(db, org_id)
    for uid in member_ids:
        await db["notifications"].delete_many({"user_id": {"$in": [uid, str(uid)]}})
        await db["sessions"].update_many({"user_id": str(uid), "revoked_at": None},
                                         {"$set": {"revoked_at": datetime.utcnow(), "revoked_reason": "org_deleted"}})
    await db["users"].update_many({"current_org_id": {"$in": values}},
                                  {"$unset": {"current_org_id": ""}, "$set": {"role": None}})
    counts["members_detached"] = len(member_ids)
    await db["organizations"].delete_many({"_id": {"$in": values}})
    # A tombstone (no customer data) so deletion itself is provable later.
    await db["org_deletions"].insert_one({
        "org_id": str(org_id), "name": (org or {}).get("name"), "deleted_at": datetime.utcnow(),
        "deleted_by": deleted_by.get("email"), "counts": counts,
    })
    return counts


def retention_days_for(org: Dict[str, Any]) -> int:
    value = ((org or {}).get("data_settings") or {}).get("retention_days")
    return settings.DEFAULT_RETENTION_DAYS if value is None else int(value)


async def apply_retention(db, now: Optional[datetime] = None) -> Dict[str, int]:
    """Delete data older than each org's retention window. Run daily."""
    now = now or datetime.utcnow()
    deleted: Dict[str, int] = {}
    async for org in db["organizations"].find({}, {"_id": 1, "data_settings": 1}):
        days = retention_days_for(org)
        if days <= 0:
            continue
        cutoff = now - timedelta(days=days)
        for name, field, ts_field in RETENTION_COLLECTIONS:
            result = await db[name].delete_many({field: {"$in": org_values(org["_id"])}, ts_field: {"$lt": cutoff}})
            deleted[name] = deleted.get(name, 0) + getattr(result, "deleted_count", 0)
    if settings.AUDIT_RETENTION_DAYS > 0:
        result = await db["audit_logs"].delete_many({"created_at": {"$lt": now - timedelta(days=settings.AUDIT_RETENTION_DAYS)}})
        deleted["audit_logs"] = getattr(result, "deleted_count", 0)
    for name in ("sso_states", "sso_login_codes"):
        await db[name].delete_many({"expires_at": {"$lt": now}})
    await db["sessions"].delete_many({"expires_at": {"$lt": now - timedelta(days=30)}})
    return deleted


async def export_user(db, user: Dict[str, Any]) -> Dict[str, Any]:
    """Personal data export (GDPR art. 15/20)."""
    uid = user["_id"]
    notifications = await db["notifications"].find({"user_id": {"$in": [uid, str(uid)]}}).to_list(10_000)
    sessions = await db["sessions"].find({"user_id": str(uid)}).to_list(1000)
    activity = await db["audit_logs"].find({"actor_id": str(uid)}).sort("_id", -1).to_list(5000)
    return json.loads(json.dumps({
        "profile": _redact({k: v for k, v in user.items()}),
        "sessions": [{k: s.get(k) for k in ("created_at", "last_used_at", "ip", "user_agent", "auth_method", "revoked_at")}
                     for s in sessions],
        "notifications": _redact(notifications),
        "activity": [{k: a.get(k) for k in ("created_at", "action", "target_type", "target_id", "ip")} for a in activity],
        "exported_at": datetime.utcnow(),
    }, default=_json_default))


async def delete_user(db, user: Dict[str, Any]) -> None:
    """Erase a user. Audit entries keep the event but lose the personal details."""
    uid = user["_id"]
    await db["sessions"].delete_many({"user_id": str(uid)})
    await db["notifications"].delete_many({"user_id": {"$in": [uid, str(uid)]}})
    await db["audit_logs"].update_many({"actor_id": str(uid)},
                                       {"$set": {"actor_email": None, "actor_name": "Deleted user", "ip": None,
                                                 "user_agent": None}})
    if user.get("current_org_id"):
        values = [uid, str(uid)]
        await db["organizations"].update_many({"_id": {"$in": org_values(user["current_org_id"])}}, {"$pull": {
            "admin_ids": {"$in": values}, "manager_ids": {"$in": values}, "employee_ids": {"$in": values}}})
        await db["projects"].update_many({"organization_id": {"$in": org_values(user["current_org_id"])}},
                                         {"$pull": {"employee_ids": {"$in": values}}})
    await db["users"].delete_one({"_id": uid})


def iter_collections() -> Iterable[str]:
    return [name for name, _ in ORG_COLLECTIONS]
