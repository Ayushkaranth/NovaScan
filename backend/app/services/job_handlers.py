"""Job handlers and schedules. Imported once at startup to register them."""
import logging
from typing import Any, Dict

from bson import ObjectId

from app.core.database import get_database
from app.services.jobs import job, schedule

logger = logging.getLogger(__name__)


def _oid(value: str) -> Any:
    return ObjectId(value) if ObjectId.is_valid(str(value)) else value


@job("github.pull_request", timeout=900)
async def github_pull_request(payload: Dict[str, Any]):
    from app.api.v1.endpoints.webhooks import _process_github_app_event
    db = get_database()
    connection = await db["oauth_connections"].find_one({"_id": _oid(payload["connection_id"])})
    if not connection:
        return {"skipped": "connection removed"}
    await _process_github_app_event(payload["org_id"], payload["project_id"], payload["event"], connection)
    return {"pr": (payload["event"].get("pull_request") or {}).get("number")}


@job("github.legacy_pull_request", timeout=900)
async def github_legacy_pull_request(payload: Dict[str, Any]):
    from app.api.v1.endpoints.webhooks import _process_legacy_pull_request
    await _process_legacy_pull_request(payload["org_id"], payload.get("project_id"), payload["event"])
    return {"pr": (payload["event"].get("pull_request") or {}).get("number")}


@job("gitlab.merge_request", timeout=900)
async def gitlab_merge_request(payload: Dict[str, Any]):
    from app.api.v1.endpoints.gitlab import _load_connection, process_merge_request
    conn = await _load_connection(payload["project_id"])
    if not conn:
        return {"skipped": "connection removed"}
    await process_merge_request(conn, payload["event"])
    return {"mr": (payload["event"].get("object_attributes") or {}).get("iid")}


@job("bitbucket.pull_request", timeout=900)
async def bitbucket_pull_request(payload: Dict[str, Any]):
    from app.api.v1.endpoints.bitbucket import load_connection, process_pull_request
    conn = await load_connection(payload["project_id"])
    if not conn:
        return {"skipped": "connection removed"}
    await process_pull_request(conn, payload["event"])
    return {"pr": (payload["event"].get("pullrequest") or {}).get("id")}


@job("azure_devops.pull_request", timeout=900)
async def azure_devops_pull_request(payload: Dict[str, Any]):
    from app.api.v1.endpoints.azure_devops import load_connection, process_pull_request
    conn = await load_connection(payload["project_id"])
    if not conn:
        return {"skipped": "connection removed"}
    await process_pull_request(conn, payload["event"])
    return {"pr": (payload["event"].get("resource") or {}).get("pullRequestId")}


@job("feedback.sync_check", timeout=120)
async def feedback_sync_check(payload: Dict[str, Any]):
    from app.api.v1.endpoints.webhooks import scan_id_query, sync_check_after_feedback
    scan = await get_database()["scans"].find_one(scan_id_query(payload["scan_id"]))
    if scan:
        await sync_check_after_feedback(scan)


@job("slack.ephemeral", max_attempts=3, timeout=30)
async def slack_ephemeral(payload: Dict[str, Any]):
    from app.api.v1.endpoints.webhooks import _slack_ephemeral
    await _slack_ephemeral(payload["response_url"], payload["text"])


@job("retention.apply", max_attempts=3, timeout=3600)
async def retention_apply(payload: Dict[str, Any]):
    from app.services.data_lifecycle import apply_retention
    return await apply_retention(get_database())


@job("notifications.high_risk", max_attempts=4, timeout=120)
async def notifications_high_risk(payload: Dict[str, Any]):
    from app.services.notifications import send_high_risk_alert
    return await send_high_risk_alert(get_database(), payload["scan_id"])


@job("notifications.weekly_digest", max_attempts=3, timeout=3600)
async def notifications_weekly_digest(payload: Dict[str, Any]):
    from app.services.notifications import send_weekly_digests
    return await send_weekly_digests(get_database())


schedule("retention-daily", "retention.apply", daily_at_hour=3)
schedule("weekly-digest", "notifications.weekly_digest", every_seconds=3600)
