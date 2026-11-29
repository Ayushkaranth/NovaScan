"""Email notifications: high-risk PR alerts and the weekly digest.

Preferences live on the user (``notification_preferences``):
  high_risk_email  – email me when a PR scores at or above ``min_score``
  min_score        – default 7
  weekly_digest    – Monday summary of the last 7 days
Defaults: admins and managers get both; HR gets the digest; employees and
viewers opt in. Every email has a one-click unsubscribe link.
"""
import logging
from datetime import datetime, timedelta
from html import escape
from typing import Any, Dict, List, Optional

from bson import ObjectId

from app.core import sessions
from app.core.config import settings
from app.services.delivery.email_service import render_email, send_email

logger = logging.getLogger(__name__)

DEFAULTS = {
    "admin": {"high_risk_email": True, "weekly_digest": True},
    "manager": {"high_risk_email": True, "weekly_digest": True},
    "hr": {"high_risk_email": False, "weekly_digest": True},
    "employee": {"high_risk_email": False, "weekly_digest": False},
    "viewer": {"high_risk_email": False, "weekly_digest": False},
}
KINDS = ("high_risk_email", "weekly_digest")


def preferences(user: Dict[str, Any]) -> Dict[str, Any]:
    base = {"min_score": 7, **DEFAULTS.get(user.get("role") or "", {"high_risk_email": False, "weekly_digest": False})}
    base.update({k: v for k, v in (user.get("notification_preferences") or {}).items() if k in (*KINDS, "min_score")})
    return base


def unsubscribe_url(user: Dict[str, Any], kind: str) -> str:
    token = sessions.encode({"sub": user["email"], "uid": str(user["_id"]), "typ": "unsub", "kind": kind}, 60 * 24 * 60)
    return f"{settings.BASE_URL.rstrip('/')}{settings.API_V1_STR}/auth/unsubscribe?token={token}"


def _ids(value: Any) -> List[Any]:
    text = str(value)
    return [text] + ([ObjectId(text)] if ObjectId.is_valid(text) else [])


def _dashboard(path: str = "") -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}{path}"


async def _members(db, org_id: str) -> List[Dict[str, Any]]:
    return await db["users"].find({"current_org_id": {"$in": _ids(org_id)}, "is_active": {"$ne": False}}).to_list(5000)


async def send_high_risk_alert(db, scan_id: str) -> Dict[str, Any]:
    scan = await db["scans"].find_one({"_id": {"$in": _ids(scan_id)}})
    if not scan or scan.get("risk_score") is None:
        return {"sent": 0, "skipped": "no scan"}
    score = int(scan["risk_score"])
    project = await db["projects"].find_one({"_id": {"$in": _ids(scan.get("project_id"))}}) if scan.get("project_id") else None
    assigned = {str(project.get("manager_id"))} | {str(e) for e in project.get("employee_ids") or []} if project else set()
    recipients = []
    for user in await _members(db, scan["org_id"]):
        prefs = preferences(user)
        if not prefs.get("high_risk_email") or score < int(prefs.get("min_score") or 7):
            continue
        # Admins hear about everything; everyone else only about their projects.
        if user.get("role") != "admin" and project and str(user["_id"]) not in assigned:
            continue
        recipients.append(user)
    sent = 0
    title = scan.get("pr_title") or f"PR #{scan.get('pr_id')}"
    for user in recipients:
        html = render_email(
            f"Risk {score}/10: {title}",
            [f"{scan.get('repo')} · #{scan.get('pr_id')} by {scan.get('author') or 'unknown'}",
             scan.get("summary") or "",
             f"Suggested action: {scan.get('action_needed')}" if scan.get("action_needed") else ""],
            "Review in NovaScan", _dashboard(f"/dashboard/risks?scan={scan['_id']}"),
            footer=f"You get these because you're on this project. Unsubscribe: {unsubscribe_url(user, 'high_risk_email')}",
        )
        text = f"Risk {score}/10: {title}\n{scan.get('pr_url') or ''}\n\n{scan.get('summary') or ''}\n\nUnsubscribe: {unsubscribe_url(user, 'high_risk_email')}"
        if await send_email([user["email"]], f"[NovaScan] Risk {score}/10 · {title}"[:150], html, text):
            sent += 1
    return {"sent": sent, "recipients": len(recipients)}


async def digest_stats(db, org_id: str, since: datetime, until: datetime) -> Dict[str, Any]:
    scans = await db["scans"].find({"org_id": {"$in": _ids(org_id)}, "timestamp": {"$gte": since, "$lt": until}}).to_list(50_000)
    scored = [s for s in scans if s.get("risk_score") is not None]
    blocked = [s for s in scans if (s.get("check_run") or {}).get("conclusion") == "failure"]
    useful = sum(1 for s in scans if (s.get("feedback") or {}).get("verdict") == "useful")
    false_pos = sum(1 for s in scans if (s.get("feedback") or {}).get("verdict") == "false_positive")
    secrets = sum(1 for s in scans for f in s.get("scanner_findings") or [] if f.get("scanner") == "secrets")
    top = sorted(scored, key=lambda s: s["risk_score"], reverse=True)[:3]
    return {
        "scanned": len(scans),
        "high_risk": sum(1 for s in scored if s["risk_score"] >= 7),
        "blocked": len(blocked),
        "secrets": secrets,
        "failed": sum(1 for s in scans if s.get("analysis_status") == "failed"),
        "precision": round(useful / (useful + false_pos), 2) if useful + false_pos else None,
        "labels": useful + false_pos,
        "top": [{"title": s.get("pr_title"), "repo": s.get("repo"), "pr": s.get("pr_id"), "score": s["risk_score"],
                 "id": str(s["_id"])} for s in top],
    }


def _digest_email(org_name: str, stats: Dict[str, Any], unsubscribe: str) -> tuple:
    lines = [
        f"{stats['scanned']} pull requests reviewed, {stats['high_risk']} high risk, {stats['blocked']} blocked by the merge gate.",
    ]
    if stats["secrets"]:
        lines.append(f"{stats['secrets']} committed secret(s) caught.")
    if stats["precision"] is not None:
        lines.append(f"Alert precision: {int(stats['precision'] * 100)}% from {stats['labels']} reviewer labels.")
    if stats["failed"]:
        lines.append(f"{stats['failed']} analysis run(s) failed; check Deliveries.")
    table = ""
    if stats["top"]:
        table = '<table style="margin:12px 0;font-size:14px;">' + "".join(
            f'<tr><td style="padding:6px 0;">{t["score"]}/10</td><td style="padding:6px 12px;color:#4b5563;">'
            f'{escape(t["repo"] or "")} #{t["pr"]} · {escape((t["title"] or "")[:80])}</td></tr>' for t in stats["top"]) + "</table>"
    html = render_email(f"{org_name}: your week in NovaScan", lines, "Open the Risk Feed", _dashboard("/dashboard/risks"),
                        footer=f"Weekly digest. Unsubscribe: {unsubscribe}", extra_html=table)
    text = "\n".join(lines) + "\n\n" + "\n".join(f"{t['score']}/10 {t['repo']} #{t['pr']} {t['title']}" for t in stats["top"]) \
        + f"\n\nUnsubscribe: {unsubscribe}"
    return html, text


async def send_weekly_digests(db, now: Optional[datetime] = None, force: bool = False) -> Dict[str, Any]:
    """Runs hourly; sends at the configured weekday and hour, once per ISO week per org."""
    if not settings.WEEKLY_DIGEST_ENABLED:
        return {"sent": 0, "skipped": "disabled"}
    now = now or datetime.utcnow()
    if not force and (now.weekday() != settings.WEEKLY_DIGEST_WEEKDAY or now.hour != settings.WEEKLY_DIGEST_HOUR):
        return {"sent": 0, "skipped": "not digest time"}
    week = now.strftime("%G-W%V")
    sent = orgs = 0
    async for org in db["organizations"].find({"last_digest_week": {"$ne": week}}, {"name": 1}):
        claimed = await db["organizations"].find_one_and_update(
            {"_id": org["_id"], "last_digest_week": {"$ne": week}}, {"$set": {"last_digest_week": week}})
        if not claimed:
            continue  # another worker took it
        stats = await digest_stats(db, str(org["_id"]), now - timedelta(days=7), now)
        if stats["scanned"] == 0:
            continue
        orgs += 1
        for user in await _members(db, str(org["_id"])):
            if not preferences(user).get("weekly_digest"):
                continue
            html, text = _digest_email(org.get("name") or "Your organization", stats, unsubscribe_url(user, "weekly_digest"))
            if await send_email([user["email"]], f"NovaScan weekly: {stats['scanned']} PRs, {stats['high_risk']} high risk",
                                html, text):
                sent += 1
    return {"sent": sent, "orgs": orgs, "week": week}
