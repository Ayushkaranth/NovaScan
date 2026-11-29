"""Azure DevOps (Azure Repos) pull request support.

Connection: a personal access token with Code (Read & status) and Pull
Request Threads (Read & write), plus a Service Hook that sends "Pull request
created", "Pull request updated" and "Pull request merged" events to NovaScan
with Basic authentication (NovaScan generates the password).

Azure DevOps has no unified-diff endpoint, so NovaScan lists the changed files
in the latest PR iteration and diffs each file's content between the target
and source commits in memory. Nothing is stored.
"""
import base64
import difflib
import hashlib
import hmac
import logging
from datetime import datetime
from typing import Dict, List, Optional
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

API_VERSION = "7.1"
STATUS_CONTEXT = {"name": "risk-review", "genre": "novascan"}
MAX_FILES = 80
MAX_FILE_BYTES = 200_000
_STATE = {"failed": "failed", "success": "succeeded"}


def hash_secret(secret: str) -> str:
    return hashlib.sha256((secret or "").encode()).hexdigest()


def verify_basic_auth(header: str, stored_hash: str) -> bool:
    """Service hooks send ``Authorization: Basic base64(user:password)``; the password is our secret."""
    if not (header and header.lower().startswith("basic ") and stored_hash):
        return False
    try:
        decoded = base64.b64decode(header[6:]).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return False
    _, _, password = decoded.partition(":")
    return bool(password) and hmac.compare_digest(hash_secret(password), stored_hash)


def unified_diff(path: str, old: Optional[str], new: Optional[str]) -> str:
    old_lines = (old or "").splitlines(keepends=True)
    new_lines = (new or "").splitlines(keepends=True)
    body = "".join(difflib.unified_diff(old_lines, new_lines, n=3,
                                        fromfile="/dev/null" if old is None else f"a/{path}",
                                        tofile="/dev/null" if new is None else f"b/{path}"))
    return f"diff --git a/{path} b/{path}\n{body}" if body else ""


def parse_iso(value: Optional[str]) -> Optional[datetime]:
    """Azure returns 7-digit fractional seconds; Python accepts at most 6."""
    if not value:
        return None
    text = value.rstrip("Z")
    if "." in text:
        whole, frac = text.split(".", 1)
        text = f"{whole}.{frac[:6]}"
    try:
        return datetime.fromisoformat(text).replace(tzinfo=None)
    except ValueError:
        return None


class AzureDevOpsClient:
    def __init__(self, organization_url: str, project: str, repository: str, token: str, client: httpx.AsyncClient):
        self.base = organization_url.rstrip("/")
        self.project = quote(project, safe="")
        self.repository = quote(repository, safe="")
        self.client = client
        auth = base64.b64encode(f":{token}".encode()).decode()
        self.headers = {"Authorization": f"Basic {auth}", "Accept": "application/json"}

    def _url(self, path: str) -> str:
        return f"{self.base}/{self.project}/_apis/git/repositories/{self.repository}{path}"

    async def _get(self, path: str, **params) -> httpx.Response:
        return await self.client.get(self._url(path), headers=self.headers, params={"api-version": API_VERSION, **params})

    async def repository_info(self) -> Dict:
        resp = await self._get("")
        if resp.status_code in (401, 203):
            raise ValueError("Azure DevOps rejected the personal access token")
        if resp.status_code == 404:
            raise ValueError("Repository not found. Check the organization URL, project and repository name.")
        resp.raise_for_status()
        return resp.json()

    async def _file(self, path: str, commit: str) -> Optional[str]:
        resp = await self.client.get(self._url("/items"), headers={**self.headers, "Accept": "text/plain"}, params={
            "path": path, "versionDescriptor.version": commit, "versionDescriptor.versionType": "commit",
            "api-version": API_VERSION, "includeContent": "true"})
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        if len(resp.content) > MAX_FILE_BYTES or b"\x00" in resp.content[:4000]:
            return None  # too large or binary
        return resp.text

    async def pull_request_diff(self, pr_id: int, source_commit: str, target_commit: str) -> str:
        iterations = (await self._get(f"/pullRequests/{pr_id}/iterations")).json().get("value") or []
        if not iterations:
            return ""
        last = iterations[-1]["id"]
        changes = (await self._get(f"/pullRequests/{pr_id}/iterations/{last}/changes", **{"$top": MAX_FILES})).json()
        parts: List[str] = []
        for entry in (changes.get("changeEntries") or [])[:MAX_FILES]:
            item = entry.get("item") or {}
            path = (item.get("path") or "").lstrip("/")
            if not path or item.get("isFolder") or item.get("gitObjectType") == "tree":
                continue
            kind = str(entry.get("changeType") or "").lower()
            old = None if "add" in kind else await self._file(path, target_commit)
            new = None if "delete" in kind else await self._file(path, source_commit)
            if old is None and new is None:
                continue
            diff = unified_diff(path, old, new)
            if diff:
                parts.append(diff)
        return "\n".join(parts)

    async def policy_file(self, commit: Optional[str]):
        from app.services.policy import ALT_FILENAMES
        for name in ALT_FILENAMES:
            try:
                text = await self._file(name, commit) if commit else None
            except httpx.HTTPError:
                return None, None
            if text is not None:
                return text, name
        return None, None

    async def set_status(self, pr_id: int, state: str, description: str, url: Optional[str]) -> bool:
        body = {"state": _STATE.get(state, "succeeded"), "description": description[:250], "context": STATUS_CONTEXT}
        if url:
            body["targetUrl"] = url
        resp = await self.client.post(self._url(f"/pullRequests/{pr_id}/statuses"), headers=self.headers, json=body,
                                      params={"api-version": f"{API_VERSION}-preview.1"})
        return resp.status_code < 300

    async def upsert_thread(self, pr_id: int, markdown: str, thread_id: Optional[int] = None) -> Optional[int]:
        params = {"api-version": API_VERSION}
        if thread_id:
            resp = await self.client.patch(self._url(f"/pullRequests/{pr_id}/threads/{thread_id}/comments/1"),
                                           headers=self.headers, params=params, json={"content": markdown})
            if resp.status_code < 300:
                return thread_id
        resp = await self.client.post(self._url(f"/pullRequests/{pr_id}/threads"), headers=self.headers, params=params,
                                      json={"comments": [{"parentCommentId": 0, "content": markdown, "commentType": 1}],
                                            "status": 4})  # 4 = closed: informational, doesn't need resolving
        return resp.json().get("id") if resp.status_code < 300 else None

    async def approvals(self, pr_id: int) -> Dict:
        resp = await self._get(f"/pullRequests/{pr_id}")
        if resp.status_code >= 300:
            return {"reviews_available": False}
        reviewers = resp.json().get("reviewers") or []
        approvers = [r.get("uniqueName") or r.get("displayName") for r in reviewers if (r.get("vote") or 0) >= 5]
        return {"reviews_available": True, "approvers": [a for a in approvers if a], "approval_count": len(approvers)}
