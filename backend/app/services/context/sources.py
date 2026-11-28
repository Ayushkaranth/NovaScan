"""Fetch team context from Slack, Jira and NovaScan standups at PR time.

Fetching on demand (rather than ingesting every message as it arrives) keeps
NovaScan's zero-data-retention promise: messages are read with the project's
own tokens, ranked in memory and dropped once the PR is scored.
"""
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import httpx
from bson import ObjectId

from app.services.context.retrieval import ContextItem

logger = logging.getLogger(__name__)

SLACK_HISTORY_LIMIT = 200
JIRA_RECENT_LIMIT = 30
JIRA_KEY_LIMIT = 6


# --- Slack ------------------------------------------------------------------

async def fetch_slack(client: httpx.AsyncClient, token: str, channel: str, since: datetime) -> List[ContextItem]:
    headers = {"Authorization": f"Bearer {token}"}
    channel_label = channel
    try:
        info = await client.get("https://slack.com/api/conversations.info", headers=headers, params={"channel": channel})
        name = ((info.json() or {}).get("channel") or {}).get("name")
        if name:
            channel_label = f"#{name}"
    except Exception:
        pass
    response = await client.get(
        "https://slack.com/api/conversations.history",
        headers=headers,
        params={"channel": channel, "oldest": f"{since.timestamp():.6f}", "limit": SLACK_HISTORY_LIMIT},
    )
    data = response.json() if response.status_code == 200 else {}
    if not data.get("ok"):
        raise RuntimeError(f"Slack history unavailable: {data.get('error') or response.status_code}")
    items = []
    for msg in data.get("messages", []):
        if msg.get("bot_id") or msg.get("subtype") in ("bot_message", "channel_join", "channel_leave"):
            continue
        text = (msg.get("text") or "").strip()
        if len(text) < 12:
            continue
        ts = msg.get("ts") or ""
        try:
            at = datetime.utcfromtimestamp(float(ts))
        except ValueError:
            at = None
        profile = msg.get("user_profile") or {}
        items.append(ContextItem(
            source="slack",
            source_id=ts,
            title=f"Slack {channel_label}",
            text=text,
            author=profile.get("real_name") or profile.get("display_name") or None,
            at=at,
            meta={"channel": channel, "user": msg.get("user"), "reply_count": msg.get("reply_count", 0)},
        ))
    return items


async def slack_permalink(client: httpx.AsyncClient, token: str, channel: str, ts: str) -> Optional[str]:
    try:
        response = await client.get(
            "https://slack.com/api/chat.getPermalink",
            headers={"Authorization": f"Bearer {token}"},
            params={"channel": channel, "message_ts": ts},
        )
        data = response.json()
        return data.get("permalink") if data.get("ok") else None
    except Exception:
        return None


# --- Jira -------------------------------------------------------------------

def _adf_text(node) -> str:
    """Flatten Atlassian Document Format (API v3 rich text) to plain text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return " ".join(_adf_text(n) for n in node)
    if isinstance(node, dict):
        if node.get("type") == "text":
            return node.get("text", "")
        return " ".join(_adf_text(n) for n in node.get("content", []) or [])
    return ""


def _jira_api(creds: Dict) -> Optional[Dict]:
    if creds.get("jira_cloud_id") and creds.get("jira_oauth_token"):
        return {
            "base": f"https://api.atlassian.com/ex/jira/{creds['jira_cloud_id']}/rest/api/3",
            "headers": {"Authorization": f"Bearer {creds['jira_oauth_token']}", "Accept": "application/json"},
            "auth": None,
            "site": (creds.get("jira_url") or "").rstrip("/"),
        }
    if creds.get("jira_url") and creds.get("jira_email") and creds.get("jira_token"):
        site = creds["jira_url"].rstrip("/")
        if not site.startswith("http"):
            site = f"https://{site}"
        return {"base": f"{site}/rest/api/3", "headers": {"Accept": "application/json"},
                "auth": (creds["jira_email"], creds["jira_token"]), "site": site}
    return None


def _parse_jira_date(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        # "2026-11-27T10:15:30.000+0000"
        parsed = datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S")
        offset = value[23:] if len(value) > 23 else ""
        if len(offset) == 5 and offset[0] in "+-":
            sign = 1 if offset[0] == "+" else -1
            parsed -= sign * timedelta(hours=int(offset[1:3]), minutes=int(offset[3:5]))
        return parsed
    except ValueError:
        return None


def _issue_item(issue: Dict, site: str) -> ContextItem:
    fields = issue.get("fields") or {}
    comments = ((fields.get("comment") or {}).get("comments") or [])[-3:]
    comment_text = " ".join(f"Comment: {_adf_text(c.get('body'))}" for c in comments)
    status = (fields.get("status") or {}).get("name")
    priority = (fields.get("priority") or {}).get("name")
    key = issue.get("key", "")
    label = f"Jira {key}" + (f" [{status}]" if status else "") + (f" priority {priority}" if priority else "")
    return ContextItem(
        source="jira",
        source_id=key,
        title=label,
        text=f"{fields.get('summary') or ''}. {_adf_text(fields.get('description'))[:1500]} {comment_text[:800]}",
        author=((fields.get("assignee") or {}).get("displayName")),
        at=_parse_jira_date(fields.get("updated")),
        url=f"{site}/browse/{key}" if site and key else None,
        meta={"status": status, "priority": priority},
    )


async def fetch_jira(client: httpx.AsyncClient, creds: Dict, keys: List[str], since: datetime) -> List[ContextItem]:
    api = _jira_api(creds)
    if not api:
        return []
    fields = "summary,description,status,priority,updated,assignee,comment"
    items: Dict[str, ContextItem] = {}
    for key in keys[:JIRA_KEY_LIMIT]:
        response = await client.get(f"{api['base']}/issue/{key}", headers=api["headers"], auth=api["auth"], params={"fields": fields})
        if response.status_code == 200:
            item = _issue_item(response.json(), api["site"])
            items[item.source_id] = item
    project_key = creds.get("jira_project_key")
    if project_key:
        days = max(1, (datetime.utcnow() - since).days)
        response = await client.get(
            f"{api['base']}/search/jql",
            headers=api["headers"], auth=api["auth"],
            params={"jql": f'project = "{project_key}" AND updated >= -{days}d ORDER BY updated DESC',
                    "fields": fields, "maxResults": JIRA_RECENT_LIMIT},
        )
        if response.status_code == 200:
            for issue in response.json().get("issues", []):
                item = _issue_item(issue, api["site"])
                items.setdefault(item.source_id, item)
        else:
            logger.info("Jira search unavailable (HTTP %s)", response.status_code)
    return list(items.values())


# --- Meetings / standups ------------------------------------------------------

def _ids(value) -> List:
    values = [str(value)]
    if ObjectId.is_valid(str(value)):
        values.append(ObjectId(str(value)))
    return values


async def fetch_meetings(db, org_id: str, project_id: str, team_id: Optional[str], since: datetime) -> List[ContextItem]:
    if db is None:
        return []
    scopes = [{"project_id": {"$in": _ids(project_id)}}]
    if team_id:
        scopes.append({"team_id": {"$in": _ids(team_id)}, "organization_id": {"$in": _ids(org_id)}})
    records = await db["standups"].find({"$or": scopes, "date": {"$gte": since}}).sort("date", -1).to_list(length=30)
    items = []
    for rec in records:
        tasks = "; ".join(str(t.get("title") or t.get("task") or "") for t in rec.get("tasks") or [] if isinstance(t, dict))
        blockers = "; ".join(
            (f"{b['user_name']}: " if b.get("user_name") else "") + str(b.get("issue") or b.get("description") or b.get("title") or "")
            for b in rec.get("blockers") or [] if isinstance(b, dict)
        )
        text = f"{rec.get('summary') or ''} Tasks: {tasks}. Blockers: {blockers}."
        when = rec.get("date") if isinstance(rec.get("date"), datetime) else None
        items.append(ContextItem(
            source="meeting",
            source_id=str(rec.get("_id")),
            title=f"Standup {when.strftime('%Y-%m-%d') if when else ''}".strip() + (f" ({rec.get('source_name')})" if rec.get("source_name") else ""),
            text=text,
            at=when,
            meta={"team_id": rec.get("team_id")},
        ))
    return items
