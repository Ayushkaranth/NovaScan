"""GitLab merge request support (gitlab.com and self-managed).

Connection model: a project access token (role Developer, scopes ``api``) for
one GitLab project, plus a webhook secret NovaScan generates. NovaScan:

* reads the MR diff and commit history,
* posts a ``NovaScan Risk Review`` commit status (failed at or above the
  threshold). With "Pipelines must succeed" enabled on the GitLab project, a
  failed status blocks the merge, the same way a required GitHub check does,
* keeps one MR comment up to date with the explanation,
* records approvals on merge as change-management evidence.
"""
import hashlib
import hmac
import logging
from datetime import datetime
from typing import Dict, List, Optional
from urllib.parse import quote

import httpx

from app.core.config import settings
from app.services.integration.github_checks import CHECK_NAME, decide_conclusion, explanation_lines

logger = logging.getLogger(__name__)

NOTE_MARKER = "<!-- novascan-risk-review -->"
_STATE = {"failure": "failed", "success": "success", "neutral": "success"}


def hash_secret(secret: str) -> str:
    return hashlib.sha256((secret or "").encode()).hexdigest()


def verify_webhook_token(received: str, stored_hash: str) -> bool:
    return bool(received and stored_hash) and hmac.compare_digest(hash_secret(received), stored_hash)


def to_unified_diff(changes: List[Dict]) -> str:
    """Convert GitLab's per-file diff objects to `git diff` text the scanners understand."""
    out = []
    for change in changes:
        old_path = change.get("old_path") or change.get("new_path")
        new_path = change.get("new_path") or old_path
        body = change.get("diff") or ""
        if not body:
            continue
        minus = "/dev/null" if change.get("new_file") else f"a/{old_path}"
        plus = "/dev/null" if change.get("deleted_file") else f"b/{new_path}"
        out.append(f"diff --git a/{old_path} b/{new_path}\n--- {minus}\n+++ {plus}\n{body.rstrip()}")
    return "\n".join(out)


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


class GitLabClient:
    def __init__(self, base_url: str, token: str, project: str, client: httpx.AsyncClient):
        self.base = (base_url or "https://gitlab.com").rstrip("/") + "/api/v4"
        self.project = quote(str(project), safe="")
        self.headers = {"PRIVATE-TOKEN": token}
        self.client = client

    async def _get(self, path: str, **params) -> httpx.Response:
        return await self.client.get(f"{self.base}{path}", headers=self.headers, params=params or None)

    async def project_info(self) -> Dict:
        response = await self._get(f"/projects/{self.project}")
        if response.status_code != 200:
            raise RuntimeError(f"GitLab project lookup failed (HTTP {response.status_code}); check the URL, path and token")
        return response.json()

    async def merge_request_diff(self, iid: int) -> str:
        changes: List[Dict] = []
        for page in range(1, 6):
            response = await self._get(f"/projects/{self.project}/merge_requests/{iid}/diffs", page=page, per_page=100)
            if response.status_code == 404 and page == 1:
                # GitLab < 15.7: fall back to the older changes endpoint.
                legacy = await self._get(f"/projects/{self.project}/merge_requests/{iid}/changes")
                if legacy.status_code == 200:
                    changes = legacy.json().get("changes", [])
                break
            if response.status_code != 200:
                logger.warning("GitLab MR diffs returned %s for %s!%s", response.status_code, self.project, iid)
                break
            batch = response.json()
            changes.extend(batch)
            if len(batch) < 100:
                break
        return to_unified_diff(changes)

    async def set_status(self, sha: str, state: str, description: str, target_url: Optional[str]) -> bool:
        body = {"state": state, "name": CHECK_NAME, "description": description[:255]}
        if target_url:
            body["target_url"] = target_url
        response = await self.client.post(f"{self.base}/projects/{self.project}/statuses/{sha}", headers=self.headers, json=body)
        if response.status_code not in (200, 201):
            logger.warning("GitLab commit status failed (%s): %s", response.status_code, response.text[:200])
            return False
        return True

    async def upsert_note(self, iid: int, body: str, note_id: Optional[int] = None) -> Optional[int]:
        base = f"{self.base}/projects/{self.project}/merge_requests/{iid}/notes"
        if not note_id:
            response = await self._get(f"/projects/{self.project}/merge_requests/{iid}/notes", per_page=100, sort="desc")
            if response.status_code == 200:
                note_id = next((n["id"] for n in response.json() if NOTE_MARKER in (n.get("body") or "")), None)
        if note_id:
            response = await self.client.put(f"{base}/{note_id}", headers=self.headers, json={"body": body})
        else:
            response = await self.client.post(base, headers=self.headers, json={"body": body})
        if response.status_code not in (200, 201):
            logger.warning("GitLab MR note failed (%s): %s", response.status_code, response.text[:200])
            return None
        return response.json().get("id")

    async def approvals(self, iid: int) -> Dict:
        response = await self._get(f"/projects/{self.project}/merge_requests/{iid}/approvals")
        if response.status_code != 200:
            return {"reviews_available": False}
        approvers = sorted({(a.get("user") or {}).get("username") for a in response.json().get("approved_by", []) if a.get("user")})
        return {"reviews_available": True, "approvers": approvers, "approval_count": len(approvers)}

    def commit_fetcher(self):
        async def fetch(path: str, since: datetime) -> List[Dict]:
            response = await self._get(f"/projects/{self.project}/repository/commits", path=path,
                                       since=since.strftime("%Y-%m-%dT%H:%M:%SZ"), per_page=100)
            if response.status_code != 200:
                raise RuntimeError(f"GitLab commits API returned {response.status_code}")
            return [{
                "sha": c.get("id"),
                "message": c.get("title") or "",
                "author_name": c.get("author_name"),
                "author_email": c.get("author_email"),
                "date": _parse_iso(c.get("authored_date") or c.get("created_at")),
            } for c in response.json()]
        return fetch


def dashboard_url(scan_id: Optional[str]) -> Optional[str]:
    return f"{settings.FRONTEND_URL.rstrip('/')}/dashboard/risks?scan={scan_id}" if scan_id else None


def build_status(analysis: Dict, threshold: int, feedback: Optional[Dict] = None) -> Dict:
    verdict = (feedback or {}).get("verdict")
    conclusion = decide_conclusion(analysis, threshold, verdict)
    score = analysis.get("risk_score")
    if verdict == "false_positive":
        description = f"Overridden as false positive by {(feedback or {}).get('by', 'reviewer')} (score {score}/10)"
    elif score is None:
        description = "Analysis unavailable: not blocking"
    else:
        description = f"Risk {score}/10 (blocks at {threshold})"
    return {"conclusion": conclusion, "state": _STATE[conclusion], "description": description}


def build_note(analysis: Dict, threshold: int, scan_id: Optional[str], feedback: Optional[Dict] = None) -> str:
    status = build_status(analysis, threshold, feedback)
    icon = {"failed": "🚫", "success": "✅"}[status["state"]]
    lines = [NOTE_MARKER, f"## {icon} {CHECK_NAME}: {status['description']}", "",
             f"**Why:** {analysis.get('reason') or analysis.get('summary') or 'n/a'}"]
    if analysis.get("action_needed"):
        lines += ["", f"**Action needed:** {analysis['action_needed']}"]
    recs = analysis.get("recommendations") or []
    if recs:
        lines += ["", "**Recommendations:**"] + [f"- {r}" for r in recs[:5]]
    findings = analysis.get("scanner_findings") or []
    if findings:
        lines += ["", f"### Deterministic findings ({len(findings)})", "", "| Severity | Scanner | Rule | Location |", "|---|---|---|---|"]
        lines += [f"| {f['severity']} | {f['scanner']} | `{f['rule_id']}` | `{f['path']}:{f['line']}` |" for f in findings[:20]]
    lines += explanation_lines(analysis)
    link = dashboard_url(scan_id)
    if link:
        lines += ["", f"Wrong call? [Mark it as a false positive in NovaScan]({link}). That unblocks the merge and is recorded in the audit trail."]
    return "\n".join(lines)[:60000]
