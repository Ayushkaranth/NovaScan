"""Load policy inputs: org policy, project settings and the repository file per provider."""
import base64
import logging
from typing import Any, Optional, Tuple
from urllib.parse import quote

import httpx
from bson import ObjectId

from app.core.database import get_database
from app.services.policy import ALT_FILENAMES, MAX_BYTES, EffectivePolicy, effective

logger = logging.getLogger(__name__)


def _ids(value: Any) -> list:
    text = str(value)
    return [text] + ([ObjectId(text)] if ObjectId.is_valid(text) else [])


async def build_policy(org_id: str, project_id: Optional[str], repo_text: Optional[str],
                       repo_file: Optional[str]) -> EffectivePolicy:
    db = get_database()
    org_policy, project_settings = {}, {}
    if db is not None:
        org = await db["organizations"].find_one({"_id": {"$in": _ids(org_id)}}, {"policy": 1})
        org_policy = (org or {}).get("policy") or {}
        if project_id:
            project = await db["projects"].find_one({"_id": {"$in": _ids(project_id)}}, {"settings": 1})
            project_settings = (project or {}).get("settings") or {}
    return effective(org_policy, project_settings, repo_text, repo_file)


async def github_policy_file(client: httpx.AsyncClient, token: str, repo: str,
                             ref: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """The policy file at the PR's head commit, so a PR can't use an old policy to skip review.

    Note: reading the file at the head means a PR may change its own policy; that
    change is visible in the diff and in the check output, and the org's
    ``max_threshold`` still caps it.
    """
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    for name in ALT_FILENAMES:
        try:
            resp = await client.get(f"https://api.github.com/repos/{repo}/contents/{name}",
                                    headers=headers, params={"ref": ref} if ref else None)
        except httpx.HTTPError:
            return None, None
        if resp.status_code == 404:
            continue
        if resp.status_code >= 400:
            logger.info("Could not read %s from %s (HTTP %s)", name, repo, resp.status_code)
            return None, None
        body = resp.json()
        if not isinstance(body, dict) or body.get("size", 0) > MAX_BYTES:
            return "", name  # present but unusable: parse() reports the size problem
        try:
            return base64.b64decode(body.get("content") or "").decode("utf-8"), name
        except (ValueError, UnicodeDecodeError):
            return "", name
    return None, None


async def gitlab_policy_file(api, ref: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    for name in ALT_FILENAMES:
        try:
            resp = await api.client.get(
                f"{api.base}/projects/{api.project}/repository/files/{quote(name, safe='')}/raw",
                headers=api.headers, params={"ref": ref} if ref else None)
        except httpx.HTTPError:
            return None, None
        if resp.status_code == 404:
            continue
        if resp.status_code >= 400:
            return None, None
        return resp.text[:MAX_BYTES + 1], name
    return None, None
