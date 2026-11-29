"""GitLab integration: connect a project, receive merge request webhooks."""
import logging
import secrets
from datetime import datetime
from typing import Optional

import httpx
from bson import ObjectId
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from app.services import audit
from app.services.jobs import enqueue
from pydantic import BaseModel, Field

from app.api.v1.endpoints.auth import get_current_user
from app.core.config import settings
from app.core.database import get_database
from app.models.user import User
from app.services.integration import gitlab as gl
from app.services.integration.oauth_token_manager import oauth_token_manager
from app.services.pipeline.pr_analysis import PRInput, run_pr_analysis
from app.services import policy_sources

logger = logging.getLogger(__name__)
router = APIRouter()


def _ids(value) -> list:
    values = [str(value)]
    if ObjectId.is_valid(str(value)):
        values.append(ObjectId(str(value)))
    return values


def webhook_url(project_id: str) -> str:
    return f"{settings.BASE_URL.rstrip('/')}{settings.API_V1_STR}/gitlab/webhook/{project_id}"


async def _managed_project(project_id: str, user: User) -> dict:
    db = get_database()
    project = await db["projects"].find_one({"_id": {"$in": _ids(project_id)}})
    if not project or str(project.get("organization_id")) != str(user.current_org_id):
        raise HTTPException(status_code=404, detail="Project not found")
    is_admin = user.role in ("admin", "hr")
    is_manager = user.role == "manager" and str(project.get("manager_id")) == str(user.id)
    if not (is_admin or is_manager):
        raise HTTPException(status_code=403, detail="Only organization admins or the project's manager can manage GitLab")
    return project


class GitLabConnectRequest(BaseModel):
    base_url: str = Field(default="https://gitlab.com", max_length=300)
    project_path: str = Field(..., min_length=1, max_length=300, description="group/subgroup/project or numeric ID")
    access_token: str = Field(..., min_length=10, max_length=300)


@router.post("/projects/{project_id}/connect")
async def connect_gitlab(project_id: str, body: GitLabConnectRequest, current_user: User = Depends(get_current_user)):
    project = await _managed_project(project_id, current_user)
    base_url = body.base_url.strip().rstrip("/")
    if not base_url.startswith("https://") and not base_url.startswith("http://localhost"):
        raise HTTPException(status_code=422, detail="GitLab URL must use https://")
    async with httpx.AsyncClient(timeout=20.0) as client:
        try:
            info = await gl.GitLabClient(base_url, body.access_token, body.project_path.strip(), client).project_info()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    secret = secrets.token_urlsafe(32)
    await oauth_token_manager.save_connection(str(project["organization_id"]), str(project["_id"]), "gitlab", {
        "access_token": body.access_token,
        "base_url": base_url,
        "gitlab_project_id": info.get("id"),
        "path_with_namespace": info.get("path_with_namespace"),
        "web_url": info.get("web_url"),
        "webhook_secret_sha256": gl.hash_secret(secret),
        "account_name": info.get("path_with_namespace"),
    })
    return {
        "status": "connected",
        "project": info.get("path_with_namespace"),
        "webhook_url": webhook_url(str(project["_id"])),
        # Shown once; only its hash is stored.
        "webhook_secret": secret,
        "next_steps": [
            "In GitLab, open Settings > Webhooks > Add new webhook.",
            "Paste the webhook URL and the secret token, tick 'Merge request events', keep SSL verification on, and save.",
            "To block merges on high risk, enable Settings > Merge requests > 'Pipelines must succeed'.",
        ],
    }


@router.get("/projects/{project_id}")
async def gitlab_status(project_id: str, current_user: User = Depends(get_current_user)):
    db = get_database()
    project = await db["projects"].find_one({"_id": {"$in": _ids(project_id)}})
    if not project or str(project.get("organization_id")) != str(current_user.current_org_id):
        raise HTTPException(status_code=404, detail="Project not found")
    conn = await oauth_token_manager.get_connection(str(project["organization_id"]), str(project["_id"]), "gitlab")
    if not conn:
        return {"connected": False, "webhook_url": webhook_url(str(project["_id"]))}
    return {
        "connected": True,
        "project": conn.get("path_with_namespace"),
        "base_url": conn.get("base_url"),
        "web_url": conn.get("web_url"),
        "connected_at": conn.get("connected_at"),
        "last_event_at": conn.get("last_event_at"),
        "webhook_url": webhook_url(str(project["_id"])),
    }


@router.delete("/projects/{project_id}")
async def disconnect_gitlab(project_id: str, current_user: User = Depends(get_current_user)):
    project = await _managed_project(project_id, current_user)
    await oauth_token_manager.delete_connection(str(project["organization_id"]), str(project["_id"]), "gitlab")
    await audit.record(get_database(), org_id=str(project["organization_id"]), action="integration.disconnected",
                       actor=current_user, target_type="project", target_id=str(project["_id"]),
                       metadata={"provider": "gitlab"})
    return {"status": "disconnected"}


# --- Webhook -----------------------------------------------------------------

async def _load_connection(project_id: str) -> Optional[dict]:
    db = get_database()
    if db is None:
        return None
    raw = await db["oauth_connections"].find_one({"provider": "gitlab", "project_id": str(project_id)})
    if not raw:
        return None
    return await oauth_token_manager.get_connection(raw["org_id"], str(project_id), "gitlab")


@router.post("/webhook/{project_id}")
async def gitlab_webhook(project_id: str, request: Request, background_tasks: BackgroundTasks):
    conn = await _load_connection(project_id)
    if not conn or not gl.verify_webhook_token(request.headers.get("X-Gitlab-Token", ""), conn.get("webhook_secret_sha256", "")):
        raise HTTPException(status_code=401, detail="Invalid GitLab webhook token")
    if request.headers.get("X-Gitlab-Event") != "Merge Request Hook":
        return {"status": "ignored"}
    payload = await request.json()
    attrs = payload.get("object_attributes") or {}
    action = attrs.get("action")
    await get_database()["oauth_connections"].update_one(
        {"provider": "gitlab", "project_id": str(project_id)}, {"$set": {"last_event_at": datetime.utcnow()}})
    if action == "merge":
        return await record_gitlab_merge(conn, payload)
    # "update" also fires for title/label edits; only re-analyze when commits changed.
    if action in ("open", "reopen") or (action == "update" and attrs.get("oldrev")):
        job_id = await enqueue(
            "gitlab.merge_request", {"project_id": str(project_id), "event": payload},
            org_id=str(conn.get("org_id") or "") or None,
            idempotency_key=request.headers.get("X-Gitlab-Event-UUID"),
            description=f"{(payload.get('project') or {}).get('path_with_namespace')}!{attrs.get('iid')}",
        )
        return {"status": "accepted", "job_id": job_id}
    return {"status": "ignored"}


async def _run_logged(func, *args):
    try:
        await func(*args)
    except Exception:
        logger.exception("GitLab merge request analysis failed")


async def process_merge_request(conn: dict, payload: dict) -> dict:
    from app.api.v1.endpoints.webhooks import dispatch_notifications, get_org_credentials, save_scan_to_db

    attrs = payload.get("object_attributes") or {}
    user = payload.get("user") or {}
    org_id, project_id = conn["org_id"], conn["project_id"]
    iid = attrs.get("iid")
    head_sha = (attrs.get("last_commit") or {}).get("id")
    path = conn.get("path_with_namespace") or (payload.get("project") or {}).get("path_with_namespace")
    creds = await get_org_credentials(org_id, None, project_id, include_github_token=False) or {}
    async with httpx.AsyncClient(timeout=20.0) as client:
        api = gl.GitLabClient(conn.get("base_url"), conn["access_token"], conn.get("gitlab_project_id") or path, client)
        diff_text = await api.merge_request_diff(iid)
        pr_input = PRInput(
            org_id=str(org_id), project_id=str(project_id), provider="gitlab", repo=path, number=iid,
            title=attrs.get("title") or "Untitled", body=attrs.get("description") or "",
            author=user.get("username") or "", author_identities=[user.get("username"), user.get("name"), user.get("email")],
            branch=attrs.get("source_branch") or "",
        )
        repo_text, repo_file = await policy_sources.gitlab_policy_file(api, head_sha)
        policy = await policy_sources.build_policy(org_id, project_id, repo_text, repo_file)
        risk = await run_pr_analysis(pr_input, diff_text, creds, api.commit_fetcher(), policy=policy)
        scan_id = await save_scan_to_db(org_id, path, iid, risk, attrs.get("url"), pr_title=pr_input.title,
                                        pr_author=pr_input.author, project_id=project_id, head_sha=head_sha, provider="gitlab")
        if head_sha and policy.merge_gate_enabled:
            await publish_gitlab_review(api, {**risk, "summary": risk.get("reason")}, iid, head_sha, policy.threshold, scan_id)
    deliveries = await dispatch_notifications(creds, risk, {
        "summary": f"MR !{iid} in {path}", "title": pr_input.title, "url": attrs.get("url"), "repo": path,
        "pr_id": iid, "author": pr_input.author, "scan_id": str(scan_id) if scan_id else None,
    }, org_id)
    if scan_id and deliveries:
        await get_database()["scans"].update_one({"_id": scan_id}, {"$set": {"deliveries": deliveries, "deliveries_updated_at": datetime.utcnow()}})
    return {"status": "processed", "scan_id": str(scan_id) if scan_id else None}


async def publish_gitlab_review(api: gl.GitLabClient, analysis: dict, iid: int, head_sha: str, threshold: int,
                                scan_id, feedback: Optional[dict] = None, note_id: Optional[int] = None) -> dict:
    status = gl.build_status(analysis, threshold, feedback)
    posted = await api.set_status(head_sha, status["state"], status["description"], gl.dashboard_url(str(scan_id) if scan_id else None))
    note = await api.upsert_note(iid, gl.build_note(analysis, threshold, str(scan_id) if scan_id else None, feedback), note_id)
    record = {"provider": "gitlab", "conclusion": status["conclusion"], "state": status["state"], "posted": posted,
              "note_id": note, "threshold": threshold, "head_sha": head_sha}
    if scan_id:
        await get_database()["scans"].update_one({"_id": scan_id}, {"$set": {"check_run": record}})
    return record


async def record_gitlab_merge(conn: dict, payload: dict) -> dict:
    attrs = payload.get("object_attributes") or {}
    path = conn.get("path_with_namespace")
    db = get_database()
    latest = await db["scans"].find_one({"org_id": str(conn["org_id"]), "repo": path, "pr_id": attrs.get("iid")}, sort=[("timestamp", -1)])
    if not latest:
        return {"status": "ignored", "message": "No NovaScan analysis exists for this merge request"}
    async with httpx.AsyncClient(timeout=20.0) as client:
        api = gl.GitLabClient(conn.get("base_url"), conn["access_token"], conn.get("gitlab_project_id") or path, client)
        try:
            evidence = await api.approvals(attrs.get("iid"))
        except Exception:
            evidence = {"reviews_available": False}
    merge = {
        **evidence,
        "merged_at": gl._parse_iso(attrs.get("merged_at") or attrs.get("updated_at")) or datetime.utcnow(),
        "merged_by": (payload.get("user") or {}).get("username"),
        "merge_commit_sha": attrs.get("merge_commit_sha"),
        "base_branch": attrs.get("target_branch"),
    }
    await db["scans"].update_one({"_id": latest["_id"]}, {"$set": {"merge": merge}})
    return {"status": "processed", "evidence": "merge"}


async def sync_gitlab_after_feedback(scan: dict) -> None:
    """Dashboard/Slack feedback on a GitLab scan: re-post the status (a false positive unblocks)."""
    check = scan.get("check_run") or {}
    if check.get("provider") != "gitlab" or not scan.get("project_id"):
        return
    raw = await get_database()["oauth_connections"].find_one({"provider": "gitlab", "project_id": str(scan["project_id"])})
    if not raw:
        return
    conn = await oauth_token_manager.get_connection(raw["org_id"], str(scan["project_id"]), "gitlab")
    async with httpx.AsyncClient(timeout=20.0) as client:
        api = gl.GitLabClient(conn.get("base_url"), conn["access_token"], conn.get("gitlab_project_id") or scan.get("repo"), client)
        await publish_gitlab_review(api, {**scan, "reason": scan.get("summary")}, scan["pr_id"],
                                    check.get("head_sha") or scan.get("head_sha"), int(check.get("threshold") or settings.DEFAULT_MERGE_BLOCK_THRESHOLD),
                                    scan["_id"], feedback=scan.get("feedback"), note_id=check.get("note_id"))
