"""Bitbucket Cloud integration: connect a repository, receive pull request webhooks."""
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
from app.services.integration import bitbucket as bb
from app.services.integration import gitlab as gl
from app.services.integration.oauth_token_manager import oauth_token_manager
from app.services.jobs import enqueue
from app.services.pipeline.pr_analysis import PRInput, run_pr_analysis

logger = logging.getLogger(__name__)
router = APIRouter()
PROVIDER = "bitbucket"


def webhook_url(project_id: str) -> str:
    return f"{settings.BASE_URL.rstrip('/')}{settings.API_V1_STR}/bitbucket/webhook/{project_id}"


class BitbucketConnect(BaseModel):
    repository: str = Field(..., min_length=3, max_length=200, description="workspace/repo-slug")
    access_token: str = Field(..., min_length=10, max_length=500)


@router.post("/projects/{project_id}/connect")
async def connect(project_id: str, body: BitbucketConnect, request: Request, current_user: User = Depends(get_current_user)):
    project = await _managed_project(project_id, current_user)
    repo = body.repository.strip().strip("/")
    if repo.count("/") != 1:
        raise HTTPException(status_code=422, detail="Use workspace/repository, e.g. acme/api")
    async with httpx.AsyncClient(timeout=20.0) as client:
        try:
            info = await bb.BitbucketClient(body.access_token, repo, client).repository()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except httpx.HTTPError:
            raise HTTPException(status_code=502, detail="Couldn't reach Bitbucket")
    secret = secrets.token_urlsafe(32)
    await oauth_token_manager.save_connection(str(project["organization_id"]), str(project["_id"]), PROVIDER, {
        "access_token": body.access_token,
        "webhook_secret": secret,  # encrypted at rest; needed to verify HMAC signatures
        "repository_full_name": info.get("full_name") or repo,
        "web_url": ((info.get("links") or {}).get("html") or {}).get("href"),
        "account_name": info.get("full_name") or repo,
    })
    await audit.record(get_database(), org_id=str(project["organization_id"]), action="integration.connected",
                       actor=current_user, request=request, target_type="project", target_id=str(project["_id"]),
                       metadata={"provider": PROVIDER, "repository": info.get("full_name") or repo})
    return {
        "status": "connected",
        "repository": info.get("full_name") or repo,
        "webhook_url": webhook_url(str(project["_id"])),
        "webhook_secret": secret,  # shown once
        "next_steps": [
            "In Bitbucket open Repository settings > Webhooks > Add webhook.",
            "Paste the URL and the secret, choose triggers Pull request: Created, Updated and Merged, and save.",
            "To block merges on high risk, add a branch restriction or merge check requiring passing builds.",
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
    if db is None:
        return None
    raw = await db["oauth_connections"].find_one({"provider": PROVIDER, "project_id": str(project_id)})
    if not raw:
        return None
    return await oauth_token_manager.get_connection(raw["org_id"], str(project_id), PROVIDER)


@router.post("/webhook/{project_id}")
async def webhook(project_id: str, request: Request):
    body = await request.body()
    conn = await load_connection(project_id)
    if not conn or not bb.verify_signature(conn.get("webhook_secret"), body, request.headers.get("X-Hub-Signature", "")):
        raise HTTPException(status_code=401, detail="Invalid Bitbucket webhook signature")
    event = request.headers.get("X-Event-Key", "")
    payload = await request.json()
    await get_database()["oauth_connections"].update_one(
        {"provider": PROVIDER, "project_id": str(project_id)}, {"$set": {"last_event_at": datetime.utcnow()}})
    if event == "pullrequest:fulfilled":
        return await record_merge(conn, payload)
    if event in ("pullrequest:created", "pullrequest:updated"):
        pr = payload.get("pullrequest") or {}
        job_id = await enqueue(
            "bitbucket.pull_request", {"project_id": str(project_id), "event": payload},
            org_id=str(conn.get("org_id")), idempotency_key=request.headers.get("X-Request-UUID"),
            description=f"{conn.get('repository_full_name')}#{pr.get('id')}",
        )
        return {"status": "accepted", "job_id": job_id}
    return {"status": "ignored"}


async def process_pull_request(conn: dict, payload: dict) -> dict:
    from app.api.v1.endpoints.webhooks import dispatch_notifications, get_org_credentials, save_scan_to_db

    pr = payload.get("pullrequest") or {}
    pr_id = pr.get("id")
    repo = conn.get("repository_full_name")
    head = ((pr.get("source") or {}).get("commit") or {}).get("hash")
    author = pr.get("author") or {}
    org_id, project_id = conn["org_id"], conn["project_id"]
    creds = await get_org_credentials(org_id, None, project_id, include_github_token=False) or {}
    async with httpx.AsyncClient(timeout=30.0) as client:
        api = bb.BitbucketClient(conn["access_token"], repo, client)
        diff_text = await api.pull_request_diff(pr_id)
        pr_input = PRInput(
            org_id=str(org_id), project_id=str(project_id), provider=PROVIDER, repo=repo, number=pr_id,
            title=pr.get("title") or "Untitled", body=pr.get("description") or "",
            author=author.get("nickname") or author.get("display_name") or "",
            author_identities=[author.get("nickname"), author.get("display_name"), author.get("account_id")],
            branch=((pr.get("source") or {}).get("branch") or {}).get("name") or "",
        )
        repo_text, repo_file = await api.policy_file(head)
        policy = await policy_sources.build_policy(org_id, project_id, repo_text, repo_file)
        risk = await run_pr_analysis(pr_input, diff_text, creds, None, policy=policy)
        url = ((pr.get("links") or {}).get("html") or {}).get("href")
        scan_id = await save_scan_to_db(org_id, repo, pr_id, risk, url, pr_title=pr_input.title, pr_author=pr_input.author,
                                        project_id=project_id, head_sha=head, provider=PROVIDER)
        if head and policy.merge_gate_enabled:
            await publish_review(api, {**risk, "summary": risk.get("reason")}, pr_id, head, policy.threshold, scan_id)
    deliveries = await dispatch_notifications(creds, risk, {
        "summary": f"PR #{pr_id} in {repo}", "title": pr_input.title, "url": url, "repo": repo, "pr_id": pr_id,
        "author": pr_input.author, "scan_id": str(scan_id) if scan_id else None}, org_id)
    if scan_id and deliveries:
        await get_database()["scans"].update_one({"_id": scan_id}, {"$set": {"deliveries": deliveries}})
    return {"status": "processed", "scan_id": str(scan_id) if scan_id else None}


async def publish_review(api: bb.BitbucketClient, analysis: dict, pr_id: int, head: str, threshold: int, scan_id,
                         feedback: Optional[dict] = None, comment_id: Optional[int] = None) -> dict:
    status = gl.build_status(analysis, threshold, feedback)
    posted = await api.set_status(head, status["state"], status["description"], gl.dashboard_url(str(scan_id) if scan_id else None))
    note = gl.build_note(analysis, threshold, str(scan_id) if scan_id else None, feedback).replace(gl.NOTE_MARKER, "")
    comment = await api.upsert_comment(pr_id, note, comment_id)
    record = {"provider": PROVIDER, "conclusion": status["conclusion"], "state": status["state"], "posted": posted,
              "comment_id": comment, "threshold": threshold, "head_sha": head}
    if scan_id:
        await get_database()["scans"].update_one({"_id": scan_id}, {"$set": {"check_run": record}})
    return record


async def record_merge(conn: dict, payload: dict) -> dict:
    pr = payload.get("pullrequest") or {}
    db = get_database()
    latest = await db["scans"].find_one({"org_id": str(conn["org_id"]), "repo": conn.get("repository_full_name"),
                                         "pr_id": pr.get("id")}, sort=[("timestamp", -1)])
    if not latest:
        return {"status": "ignored"}
    approvers = [((p.get("user") or {}).get("nickname") or (p.get("user") or {}).get("display_name"))
                 for p in pr.get("participants") or [] if p.get("approved")]
    merge = {"reviews_available": True, "approvers": [a for a in approvers if a], "approval_count": len(approvers),
             "merged_at": bb.parse_iso(pr.get("updated_on")) or datetime.utcnow(),
             "merged_by": ((pr.get("closed_by") or {}).get("nickname")),
             "merge_commit_sha": (pr.get("merge_commit") or {}).get("hash"),
             "base_branch": ((pr.get("destination") or {}).get("branch") or {}).get("name")}
    await db["scans"].update_one({"_id": latest["_id"]}, {"$set": {"merge": merge}})
    return {"status": "processed", "evidence": "merge"}


async def sync_after_feedback(scan: dict) -> None:
    check = scan.get("check_run") or {}
    conn = await load_connection(scan.get("project_id"))
    if not conn or not check.get("head_sha"):
        return
    async with httpx.AsyncClient(timeout=20.0) as client:
        api = bb.BitbucketClient(conn["access_token"], conn.get("repository_full_name"), client)
        await publish_review(api, {**scan, "reason": scan.get("summary")}, scan["pr_id"], check["head_sha"],
                             int(check.get("threshold") or settings.DEFAULT_MERGE_BLOCK_THRESHOLD), scan["_id"],
                             feedback=scan.get("feedback"), comment_id=check.get("comment_id"))
