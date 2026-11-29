"""Azure DevOps (Azure Repos) integration: connect a repository, receive service hook events."""
import logging
import secrets
from datetime import datetime
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.v1.endpoints.auth import get_current_user
from app.api.v1.endpoints.gitlab import _ids, _managed_project
from app.core.config import settings
from app.core.database import get_database
from app.models.user import User
from app.services import audit, policy_sources
from app.services.integration import azure_devops as ado
from app.services.integration import gitlab as gl
from app.services.integration.oauth_token_manager import oauth_token_manager
from app.services.jobs import enqueue
from app.services.pipeline.pr_analysis import PRInput, run_pr_analysis

logger = logging.getLogger(__name__)
router = APIRouter()
PROVIDER = "azure_devops"


def webhook_url(project_id: str) -> str:
    return f"{settings.BASE_URL.rstrip('/')}{settings.API_V1_STR}/azure-devops/webhook/{project_id}"


class AzureConnect(BaseModel):
    organization_url: str = Field(..., min_length=10, max_length=300, description="https://dev.azure.com/your-org")
    project: str = Field(..., min_length=1, max_length=200)
    repository: str = Field(..., min_length=1, max_length=200)
    access_token: str = Field(..., min_length=20, max_length=500)


def _client(conn: dict, client: httpx.AsyncClient) -> ado.AzureDevOpsClient:
    return ado.AzureDevOpsClient(conn["organization_url"], conn["azure_project"], conn.get("repository_id") or conn["repository"],
                                 conn["access_token"], client)


@router.post("/projects/{project_id}/connect")
async def connect(project_id: str, body: AzureConnect, request: Request, current_user: User = Depends(get_current_user)):
    project = await _managed_project(project_id, current_user)
    org_url = body.organization_url.strip().rstrip("/")
    if not org_url.startswith("https://"):
        raise HTTPException(status_code=422, detail="The organization URL must use https://")
    async with httpx.AsyncClient(timeout=20.0) as client:
        try:
            info = await ado.AzureDevOpsClient(org_url, body.project.strip(), body.repository.strip(), body.access_token, client).repository_info()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except httpx.HTTPError:
            raise HTTPException(status_code=502, detail="Couldn't reach Azure DevOps")
    secret = secrets.token_urlsafe(32)
    full_name = f"{body.project.strip()}/{info.get('name') or body.repository.strip()}"
    await oauth_token_manager.save_connection(str(project["organization_id"]), str(project["_id"]), PROVIDER, {
        "access_token": body.access_token,
        "organization_url": org_url,
        "azure_project": body.project.strip(),
        "repository": info.get("name") or body.repository.strip(),
        "repository_id": info.get("id"),
        "repository_full_name": full_name,
        "web_url": info.get("webUrl"),
        "webhook_secret_sha256": ado.hash_secret(secret),
        "account_name": full_name,
    })
    await audit.record(get_database(), org_id=str(project["organization_id"]), action="integration.connected",
                       actor=current_user, request=request, target_type="project", target_id=str(project["_id"]),
                       metadata={"provider": PROVIDER, "repository": full_name})
    return {
        "status": "connected",
        "repository": full_name,
        "webhook_url": webhook_url(str(project["_id"])),
        "basic_auth_username": "novascan",
        "basic_auth_password": secret,  # shown once; only its hash is stored
        "next_steps": [
            "In Azure DevOps open Project settings > Service hooks > Create subscription > Web Hooks.",
            "Add three subscriptions for this repository: Pull request created, Pull request updated, Pull request merge attempted.",
            "Use the URL above, Basic authentication with username novascan and the password above, and Resource version 1.0.",
            "To block merges on high risk, add a branch policy status check requiring novascan/risk-review.",
        ],
    }


@router.get("/projects/{project_id}")
async def connection_status(project_id: str, current_user: User = Depends(get_current_user)):
    db = get_database()
    project = await db["projects"].find_one({"_id": {"$in": _ids(project_id)}})
    if not project or str(project.get("organization_id")) != str(current_user.current_org_id):
        raise HTTPException(status_code=404, detail="Project not found")
    conn = await oauth_token_manager.get_connection(str(project["organization_id"]), str(project["_id"]), PROVIDER)
    if not conn:
        return {"connected": False, "webhook_url": webhook_url(str(project["_id"]))}
    return {"connected": True, "repository": conn.get("repository_full_name"), "web_url": conn.get("web_url"),
            "connected_at": conn.get("connected_at"), "last_event_at": conn.get("last_event_at"),
            "webhook_url": webhook_url(str(project["_id"]))}


@router.delete("/projects/{project_id}")
async def disconnect(project_id: str, request: Request, current_user: User = Depends(get_current_user)):
    project = await _managed_project(project_id, current_user)
    await oauth_token_manager.delete_connection(str(project["organization_id"]), str(project["_id"]), PROVIDER)
    await audit.record(get_database(), org_id=str(project["organization_id"]), action="integration.disconnected",
                       actor=current_user, request=request, target_type="project", target_id=str(project["_id"]),
                       metadata={"provider": PROVIDER})
    return {"status": "disconnected"}


async def load_connection(project_id: str) -> Optional[dict]:
    db = get_database()
    if db is None or not project_id:
        return None
    raw = await db["oauth_connections"].find_one({"provider": PROVIDER, "project_id": str(project_id)})
    if not raw:
        return None
    return await oauth_token_manager.get_connection(raw["org_id"], str(project_id), PROVIDER)


@router.post("/webhook/{project_id}")
async def webhook(project_id: str, request: Request):
    conn = await load_connection(project_id)
    if not conn or not ado.verify_basic_auth(request.headers.get("Authorization", ""), conn.get("webhook_secret_sha256", "")):
        raise HTTPException(status_code=401, detail="Invalid Azure DevOps service hook credentials")
    payload = await request.json()
    event = payload.get("eventType") or ""
    resource = payload.get("resource") or {}
    repo_id = (resource.get("repository") or {}).get("id")
    if conn.get("repository_id") and repo_id and repo_id != conn["repository_id"]:
        return {"status": "ignored", "message": "Event is for a different repository"}
    await get_database()["oauth_connections"].update_one(
        {"provider": PROVIDER, "project_id": str(project_id)}, {"$set": {"last_event_at": datetime.utcnow()}})
    if event == "git.pullrequest.merged" or (event == "git.pullrequest.updated" and resource.get("status") == "completed"):
        return await record_merge(conn, payload)
    if event in ("git.pullrequest.created", "git.pullrequest.updated") and resource.get("status", "active") == "active":
        job_id = await enqueue(
            "azure_devops.pull_request", {"project_id": str(project_id), "event": payload},
            org_id=str(conn.get("org_id")), idempotency_key=payload.get("id"),
            description=f"{conn.get('repository_full_name')}!{resource.get('pullRequestId')}",
        )
        return {"status": "accepted", "job_id": job_id}
    return {"status": "ignored"}


async def process_pull_request(conn: dict, payload: dict) -> dict:
    from app.api.v1.endpoints.webhooks import dispatch_notifications, get_org_credentials, save_scan_to_db

    pr = payload.get("resource") or {}
    pr_id = pr.get("pullRequestId")
    repo = conn.get("repository_full_name")
    source = (pr.get("lastMergeSourceCommit") or {}).get("commitId")
    target = (pr.get("lastMergeTargetCommit") or {}).get("commitId")
    author = pr.get("createdBy") or {}
    org_id, project_id = conn["org_id"], conn["project_id"]
    creds = await get_org_credentials(org_id, None, project_id, include_github_token=False) or {}
    async with httpx.AsyncClient(timeout=30.0) as client:
        api = _client(conn, client)
        diff_text = await api.pull_request_diff(pr_id, source, target) if source and target else ""
        pr_input = PRInput(
            org_id=str(org_id), project_id=str(project_id), provider=PROVIDER, repo=repo, number=pr_id,
            title=pr.get("title") or "Untitled", body=pr.get("description") or "",
            author=author.get("uniqueName") or author.get("displayName") or "",
            author_identities=[author.get("uniqueName"), author.get("displayName")],
            branch=(pr.get("sourceRefName") or "").replace("refs/heads/", ""),
        )
        repo_text, repo_file = await api.policy_file(source)
        policy = await policy_sources.build_policy(org_id, project_id, repo_text, repo_file)
        risk = await run_pr_analysis(pr_input, diff_text, creds, None, policy=policy)
        url = f"{(conn.get('web_url') or '').rstrip('/')}/pullrequest/{pr_id}" if conn.get("web_url") else None
        scan_id = await save_scan_to_db(org_id, repo, pr_id, risk, url, pr_title=pr_input.title, pr_author=pr_input.author,
                                        project_id=project_id, head_sha=source, provider=PROVIDER)
        if policy.merge_gate_enabled:
            await publish_review(api, {**risk, "summary": risk.get("reason")}, pr_id, source, policy.threshold, scan_id)
    deliveries = await dispatch_notifications(creds, risk, {
        "summary": f"PR !{pr_id} in {repo}", "title": pr_input.title, "url": url, "repo": repo, "pr_id": pr_id,
        "author": pr_input.author, "scan_id": str(scan_id) if scan_id else None}, org_id)
    if scan_id and deliveries:
        await get_database()["scans"].update_one({"_id": scan_id}, {"$set": {"deliveries": deliveries}})
    return {"status": "processed", "scan_id": str(scan_id) if scan_id else None}


async def publish_review(api: ado.AzureDevOpsClient, analysis: dict, pr_id: int, head: Optional[str], threshold: int,
                         scan_id, feedback: Optional[dict] = None, thread_id: Optional[int] = None) -> dict:
    status = gl.build_status(analysis, threshold, feedback)
    posted = await api.set_status(pr_id, status["state"], status["description"], gl.dashboard_url(str(scan_id) if scan_id else None))
    note = gl.build_note(analysis, threshold, str(scan_id) if scan_id else None, feedback).replace(gl.NOTE_MARKER, "")
    thread = await api.upsert_thread(pr_id, note, thread_id)
    record = {"provider": PROVIDER, "conclusion": status["conclusion"], "state": status["state"], "posted": posted,
              "thread_id": thread, "threshold": threshold, "head_sha": head}
    if scan_id:
        await get_database()["scans"].update_one({"_id": scan_id}, {"$set": {"check_run": record}})
    return record


async def record_merge(conn: dict, payload: dict) -> dict:
    pr = payload.get("resource") or {}
    db = get_database()
    latest = await db["scans"].find_one({"org_id": str(conn["org_id"]), "repo": conn.get("repository_full_name"),
                                         "pr_id": pr.get("pullRequestId")}, sort=[("timestamp", -1)])
    if not latest:
        return {"status": "ignored"}
    approvers = [r.get("uniqueName") or r.get("displayName") for r in pr.get("reviewers") or [] if (r.get("vote") or 0) >= 5]
    merge = {"reviews_available": True, "approvers": [a for a in approvers if a], "approval_count": len(approvers),
             "merged_at": ado.parse_iso(pr.get("closedDate")) or datetime.utcnow(),
             "merged_by": (pr.get("closedBy") or {}).get("uniqueName"),
             "merge_commit_sha": (pr.get("lastMergeCommit") or {}).get("commitId"),
             "base_branch": (pr.get("targetRefName") or "").replace("refs/heads/", "")}
    await db["scans"].update_one({"_id": latest["_id"]}, {"$set": {"merge": merge}})
    return {"status": "processed", "evidence": "merge"}


async def sync_after_feedback(scan: dict) -> None:
    check = scan.get("check_run") or {}
    conn = await load_connection(scan.get("project_id"))
    if not conn:
        return
    async with httpx.AsyncClient(timeout=20.0) as client:
        await publish_review(_client(conn, client), {**scan, "reason": scan.get("summary")}, scan["pr_id"], check.get("head_sha"),
                             int(check.get("threshold") or settings.DEFAULT_MERGE_BLOCK_THRESHOLD), scan["_id"],
                             feedback=scan.get("feedback"), thread_id=check.get("thread_id"))
