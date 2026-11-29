"""Bitbucket Cloud pull request support.

Connection: a repository access token (scopes: Repositories read and write,
Pull requests read and write) and a webhook secret NovaScan generates.
NovaScan reads the PR diff, posts a ``NovaScan Risk Review`` build status (a
failed status blocks the merge when "Require passing builds" is on), keeps one
PR comment up to date, and records approvals on merge.
"""
import hashlib
import hmac
from datetime import datetime
from typing import Dict, Optional

import httpx

from app.core.config import settings

API = "https://api.bitbucket.org/2.0"
STATUS_KEY = "NOVASCAN-RISK-REVIEW"
_STATE = {"failed": "FAILED", "success": "SUCCESSFUL"}


def verify_signature(secret: Optional[str], body: bytes, header: str) -> bool:
    """Bitbucket signs webhook bodies with HMAC-SHA256: ``X-Hub-Signature: sha256=<hex>``."""
    if not (secret and header and header.startswith("sha256=")):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


def parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


class BitbucketClient:
    def __init__(self, token: str, full_name: str, client: httpx.AsyncClient):
        self.repo = full_name.strip("/")
        self.client = client
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    def _url(self, path: str) -> str:
        return f"{API}/repositories/{self.repo}{path}"

    async def repository(self) -> Dict:
        resp = await self.client.get(self._url(""), headers=self.headers)
        if resp.status_code in (401, 403):
            raise ValueError("Bitbucket rejected the access token. Check its scopes and that it belongs to this repository.")
        if resp.status_code == 404:
            raise ValueError("Repository not found. Use the workspace/repository slug, e.g. acme/api.")
        resp.raise_for_status()
        return resp.json()

    async def pull_request_diff(self, pr_id: int) -> str:
        resp = await self.client.get(self._url(f"/pullrequests/{pr_id}/diff"), headers={**self.headers, "Accept": "text/plain"},
                                     follow_redirects=True)
        resp.raise_for_status()
        return resp.text

    async def policy_file(self, commit: Optional[str]):
        from app.services.policy import ALT_FILENAMES, MAX_BYTES
        if not commit:
            return None, None
        for name in ALT_FILENAMES:
            try:
                resp = await self.client.get(self._url(f"/src/{commit}/{name}"), headers=self.headers, follow_redirects=True)
            except httpx.HTTPError:
                return None, None
            if resp.status_code == 404:
                continue
            if resp.status_code >= 300:
                return None, None
            return resp.text[:MAX_BYTES + 1], name
        return None, None

    async def set_status(self, commit: str, state: str, description: str, url: Optional[str]) -> bool:
        body = {"key": STATUS_KEY, "state": _STATE.get(state, "SUCCESSFUL"), "name": "NovaScan Risk Review",
                "description": description[:255], "url": url or settings.FRONTEND_URL}
        resp = await self.client.post(self._url(f"/commit/{commit}/statuses/build"), headers=self.headers, json=body)
        return resp.status_code < 300

    async def upsert_comment(self, pr_id: int, markdown: str, comment_id: Optional[int] = None) -> Optional[int]:
        body = {"content": {"raw": markdown}}
        if comment_id:
            resp = await self.client.put(self._url(f"/pullrequests/{pr_id}/comments/{comment_id}"), headers=self.headers, json=body)
            if resp.status_code < 300:
                return comment_id
        resp = await self.client.post(self._url(f"/pullrequests/{pr_id}/comments"), headers=self.headers, json=body)
        return resp.json().get("id") if resp.status_code < 300 else None

    async def approvals(self, pr_id: int) -> Dict:
        resp = await self.client.get(self._url(f"/pullrequests/{pr_id}"), headers=self.headers)
        if resp.status_code >= 300:
            return {"reviews_available": False}
        participants = resp.json().get("participants") or []
        approvers = [(p.get("user") or {}).get("nickname") or (p.get("user") or {}).get("display_name")
                     for p in participants if p.get("approved")]
        return {"reviews_available": True, "approvers": [a for a in approvers if a], "approval_count": len(approvers)}
