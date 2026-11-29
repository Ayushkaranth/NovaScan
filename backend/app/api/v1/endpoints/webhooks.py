from fastapi import APIRouter, Request, BackgroundTasks, HTTPException
from app.services import audit
from app.services.jobs import enqueue
import time
import json
import os
import logging
import httpx
import re
import hmac
import hashlib
from typing import Optional
from datetime import datetime
from dotenv import load_dotenv
from bson import ObjectId

from app.services.intelligence.llm_engine import analyze_code
from app.services.delivery.notion_bot import notion_bot
from app.core.database import get_database 
from app.services.delivery.email_service import send_manager_to_employee_alert
from app.core.config import settings
from app.core.crypto import decrypt_key
from app.services.integration.oauth_token_manager import oauth_token_manager
from app.services import policy_sources
from app.services.integration.github_app import github_app_configured
from app.services.integration import github_checks
from app.services.feedback import record_feedback, scan_id_query
from app.services.intelligence.history_signals import github_commit_fetcher
from app.services.pipeline.pr_analysis import (PRInput, run_pr_analysis,
                                               diff_unavailable_result as _diff_unavailable_result,
                                               organization_ai_config as _organization_ai_config)
from slack_sdk import WebClient

# Load Environment Variables
load_dotenv()

# Configure Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter()

# --- HELPER: GET CREDENTIALS (PROJECT-AWARE) ---
async def get_org_credentials(org_id: str, repo_full_name: str = None, project_id: str = None, include_github_token: bool = True):
    """Fetch integration secrets from the matching project only; never org-wide."""
    try:
        db = get_database()
        project = None
        if project_id:
            project_id_values = [str(project_id)]
            if ObjectId.is_valid(str(project_id)):
                project_id_values.append(ObjectId(str(project_id)))
            org_id_values = [str(org_id)]
            if ObjectId.is_valid(str(org_id)):
                org_id_values.append(ObjectId(str(org_id)))
            query = {
                "_id": {"$in": project_id_values},
                "organization_id": {"$in": org_id_values},
            }
            project = await db["projects"].find_one(query)
        elif repo_full_name:
            owner, _, repo_name = repo_full_name.partition("/")
            org_id_values = [str(org_id)]
            if ObjectId.is_valid(str(org_id)):
                org_id_values.append(ObjectId(str(org_id)))
            project = await db["projects"].find_one({
                "organization_id": {"$in": org_id_values},
                "repo_owner": {"$regex": f"^{re.escape(owner)}$", "$options": "i"},
                "repo_name": {"$regex": f"^{re.escape(repo_name)}$", "$options": "i"},
            })

        if not project:
            logger.warning(
                "No project found for integration event (org_id=%s, project_id=%s, repo=%s)",
                org_id,
                project_id,
                repo_full_name,
            )
            return None
        if repo_full_name:
            expected_repo = f"{project.get('repo_owner', '')}/{project.get('repo_name', '')}"
            if expected_repo.casefold() != repo_full_name.casefold():
                logger.warning("Ignoring repo event that does not match project '%s'", project.get("name"))
                return None

        settings_data = project.get("settings", {})
        oauth_credentials = await oauth_token_manager.credentials_for_project(
            org_id, str(project["_id"]), include_github=include_github_token
        )
        # GitHub API access must come from the repo-scoped GitHub App token.
        github_token = oauth_credentials.get("github_token")
        return {
            "project_id": str(project["_id"]),
            "github_token": github_token,
            "slack_token": oauth_credentials.get("slack_token") or settings_data.get("slack_bot_token"),
            "slack_channel": oauth_credentials.get("slack_channel") or settings_data.get("slack_channel"),
            "slack_incoming_webhook_url": oauth_credentials.get("slack_incoming_webhook_url"),
            "jira_url": oauth_credentials.get("jira_url") or settings_data.get("jira_url"),
            "jira_cloud_id": oauth_credentials.get("jira_cloud_id"),
            "jira_oauth_token": oauth_credentials.get("jira_oauth_token"),
            "jira_project_key": settings_data.get("jira_project_key", "SCRUM"),
            "jira_email": settings_data.get("jira_email"),
            "jira_token": settings_data.get("jira_api_token"),
            "jira_project_key": settings_data.get("jira_project_key", "SCRUM"),
            "notion_token": oauth_credentials.get("notion_token") or settings_data.get("notion_token"),
            "notion_database_id": oauth_credentials.get("notion_database_id") if oauth_credentials.get("notion_oauth_connected") else settings_data.get("notion_database_id"),
            "notion_parent_page_id": oauth_credentials.get("notion_parent_page_id") or settings_data.get("notion_parent_page_id"),
            "notion_parent_page_name": oauth_credentials.get("notion_parent_page_name"),
            "notion_parent_page_url": oauth_credentials.get("notion_parent_page_url"),
            "merge_gate_enabled": settings_data.get("merge_gate_enabled", True),
            "merge_block_threshold": int(settings_data.get("merge_block_threshold") or settings.DEFAULT_MERGE_BLOCK_THRESHOLD),
        }
    except Exception as e:
        logger.error(f"❌ Error fetching credentials: {e}")
        return None

# --- HELPER: SAVE SCAN TO DB (FIXED) ---
async def save_scan_to_db(org_id, repo, pr_id, risk_data, pr_url, pr_title="Untitled", pr_author="Unknown", project_id=None, head_sha=None, provider="github"):
    try:
        db = get_database()
        collection = db.get_collection("scans")
        scan_record = {
            "org_id": str(org_id),
            "project_id": str(project_id) if project_id else None,
            "repo": repo,
            "pr_id": pr_id,
            "pr_title": pr_title,     
            "author": pr_author,      
            "risk_score": risk_data.get("risk_score"),
            "analysis_status": risk_data.get("analysis_status", "complete"),
            "is_risky": risk_data.get("is_risky", False),
            "summary": risk_data.get("reason", "No summary"),
            "timestamp": datetime.utcnow(),
            "pr_url": pr_url,
            "head_sha": head_sha,
            # Analysis metadata only; no source code is persisted (ZDR).
            "action_needed": risk_data.get("action_needed"),
            "recommendations": risk_data.get("recommendations") or [],
            "impact": risk_data.get("impact"),
            "affected_areas": risk_data.get("affected_areas") or [],
            "llm_risk_score": risk_data.get("llm_risk_score"),
            "score_source": risk_data.get("score_source", "llm"),
            "scanner_findings": risk_data.get("scanner_findings") or [],
            "scanner_counts": risk_data.get("scanner_counts") or {},
            "suppressed_rules": risk_data.get("suppressed_rules") or [],
            # Explainability: what moved the score and why (metadata, plus short cited excerpts).
            "score_breakdown": risk_data.get("score_breakdown") or {},
            "score_without_context": risk_data.get("score_without_context"),
            "team_context": risk_data.get("team_context"),
            "history_signals": risk_data.get("history_signals"),
            "similar_feedback": risk_data.get("similar_feedback") or [],
            "sensitive_areas": risk_data.get("sensitive_areas") or {},
            "changed_files": risk_data.get("changed_files") or [],
            "ai_coverage": risk_data.get("ai_coverage"),
            "calibration": risk_data.get("calibration"),
            "policy": risk_data.get("policy"),
            "provider": provider,
        }
        result = await collection.insert_one(scan_record)
        logger.info("Scan saved: %s by %s", pr_title, pr_author)
        if (risk_data.get("risk_score") or 0) >= 7:
            await enqueue("notifications.high_risk", {"scan_id": str(result.inserted_id)}, org_id=str(org_id),
                          idempotency_key=str(result.inserted_id))
        return result.inserted_id
    except Exception as e:
        logger.error(f"❌ DB Save Error: {e}")

async def _fetch_pull_request_diff(token: str, repo_full_name: str, pr_number: int, diff_url: Optional[str]) -> str:
    """Fetch a PR diff, falling back to GitHub's pull-files API when needed."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.v3.diff",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        if diff_url:
            response = await client.get(diff_url, headers=headers)
            if response.status_code == 200 and response.text.strip():
                return response.text
            logger.warning("GitHub PR diff URL returned %s for %s#%s", response.status_code, repo_full_name, pr_number)

        response = await client.get(
            f"https://api.github.com/repos/{repo_full_name}/pulls/{pr_number}/files",
            headers={**headers, "Accept": "application/vnd.github+json"},
            params={"per_page": 100},
        )
        if response.status_code != 200:
            logger.error("GitHub PR files API returned %s for %s#%s: %s", response.status_code, repo_full_name, pr_number, response.text[:300])
            return ""
        patches = []
        for item in response.json():
            patch = item.get("patch")
            if patch:
                patches.append(f"### {item.get('filename', 'changed file')}\n{patch}")
        return "\n\n".join(patches)


async def analyze_pull_request(diff_text: str, title: str, body: str, org_id: str, pr_input: Optional[PRInput] = None,
                              creds: Optional[dict] = None, commit_fetcher=None) -> dict:
    """Deterministic scanners, team context, history and feedback, then the LLM. See pr_analysis."""
    pr_input = pr_input or PRInput(org_id=str(org_id), project_id=None, provider="github", repo="", number=0, title=title, body=body)
    return await run_pr_analysis(pr_input, diff_text, creds, commit_fetcher)


def _github_pr_input(org_id: str, project_id: Optional[str], repo_name: str, pr: dict) -> PRInput:
    user = pr.get("user") or {}
    return PRInput(
        org_id=str(org_id), project_id=str(project_id) if project_id else None, provider="github", repo=repo_name,
        number=pr.get("number") or 0, title=pr.get("title") or "Untitled", body=pr.get("body") or "",
        author=user.get("login") or "", author_identities=[user.get("login") or ""],
        branch=(pr.get("head") or {}).get("ref") or "", additions=pr.get("additions") or 0,
        deletions=pr.get("deletions") or 0, changed_files=pr.get("changed_files") or 0,
    )


async def _github_analysis(org_id: str, project_id: Optional[str], repo_name: str, pr: dict, diff_text: str, creds: dict) -> dict:
    pr_input = _github_pr_input(org_id, project_id, repo_name, pr)
    async with httpx.AsyncClient(timeout=20.0) as client:
        fetcher = github_commit_fetcher(creds["github_token"], repo_name, client) if creds.get("github_token") else None
        repo_text, repo_file = (None, None)
        if creds.get("github_token"):
            repo_text, repo_file = await policy_sources.github_policy_file(
                client, creds["github_token"], repo_name, (pr.get("head") or {}).get("sha"))
        policy = await policy_sources.build_policy(org_id, project_id, repo_text, repo_file)
        return await run_pr_analysis(pr_input, diff_text, creds, fetcher, policy=policy)


# Register the static GitHub App route before the legacy /github/{org_id}
# route below. Otherwise, the path segment "app" is consumed as org_id.
async def _run_logged(func, *args):
    try:
        await func(*args)
    except Exception:
        logger.exception("Background PR analysis failed")


@router.post("/github/app")
async def handle_github_app_webhook(request: Request, background_tasks: BackgroundTasks):
    """Verify and route GitHub App events to the exact linked project repository."""
    webhook_secret = getattr(settings, "GITHUB_WEBHOOK_SECRET", None)
    if not (webhook_secret and github_app_configured()):
        return {"status": "disabled"}
    body = await request.body()
    if not verify_github_signature(webhook_secret, body, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(status_code=401, detail="Invalid GitHub webhook signature")
    event_type = request.headers.get("X-GitHub-Event")
    payload = json.loads(body)
    if event_type == "marketplace_purchase":
        return await _record_marketplace_purchase(payload)
    if event_type not in ("pull_request", "check_run"):
        return {"status": "ignored"}
    installation_id = str((payload.get("installation") or {}).get("id") or "")
    repo = payload.get("repository") or {}
    repo_name, repo_id = repo.get("full_name") or "", str(repo.get("id") or "")
    if not (installation_id and repo_name and repo_id):
        return {"status": "skipped", "message": "Missing installation or repository identity"}
    db = get_database()
    if db is None:
        return {"status": "error", "message": "Database unavailable"}
    matches = await db["oauth_connections"].find({
        "provider": "github", "installation_id": installation_id, "repository_id": repo_id,
    }).to_list(100)
    for connection in matches:
        if (connection.get("repository_full_name") or "").casefold() == repo_name.casefold():
            if event_type == "check_run":
                return await _process_check_run_action(str(connection["org_id"]), connection, payload)
            if payload.get("action") in ("opened", "synchronize", "reopened"):
                # Analysis can take longer than GitHub's 10 s webhook timeout: queue it durably
                # (retried on failure, deduplicated by GitHub's delivery id) and reply now.
                job_id = await enqueue(
                    "github.pull_request",
                    {"org_id": str(connection["org_id"]), "project_id": str(connection["project_id"]),
                     "connection_id": str(connection["_id"]), "event": payload},
                    org_id=str(connection["org_id"]),
                    idempotency_key=request.headers.get("X-GitHub-Delivery"),
                    description=f"{repo_name}#{(payload.get('pull_request') or {}).get('number')}",
                )
                return {"status": "accepted", "job_id": job_id}
            return await _process_github_app_event(
                str(connection["org_id"]), str(connection["project_id"]), payload, connection
            )
    return {"status": "ignored", "message": "Repository is not linked to a NovaScan project"}


# --- WEBHOOK HANDLER ---
async def _legacy_webhook_secret(org_id: str, project_id: Optional[str], payload: dict) -> Optional[str]:
    """Find the per-project secret NovaScan set on a repository webhook (legacy OAuth App installs)."""
    if not project_id:
        repo_full_name = (payload.get("repository") or {}).get("full_name") or ""
        owner, _, name = repo_full_name.partition("/")
        db = get_database()
        if db is None or not (owner and name):
            return None
        org_values = [str(org_id)] + ([ObjectId(str(org_id))] if ObjectId.is_valid(str(org_id)) else [])
        project = await db["projects"].find_one({
            "organization_id": {"$in": org_values},
            "repo_owner": {"$regex": f"^{re.escape(owner)}$", "$options": "i"},
            "repo_name": {"$regex": f"^{re.escape(name)}$", "$options": "i"},
        })
        if not project:
            return None
        project_id = str(project["_id"])
    conn = await oauth_token_manager.get_connection(org_id, project_id, "github")
    return (conn or {}).get("webhook_secret")


def verify_github_signature(secret: Optional[str], body: bytes, signature: str) -> bool:
    if not (secret and signature):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


# --- LEGACY REPOSITORY WEBHOOK (OAuth App installs) ---
@router.post("/github/{org_id}")
@router.post("/github/{org_id}/{project_id}")
async def handle_github_webhook(org_id: str, request: Request, background_tasks: BackgroundTasks, project_id: Optional[str] = None):
    """Repository webhooks created by the legacy OAuth App flow. Every delivery must be signed
    with the per-project secret NovaScan set when it installed the hook; unsigned calls are rejected."""
    body_content = await request.body()
    try:
        payload = json.loads(body_content or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON")
    secret = await _legacy_webhook_secret(org_id, project_id, payload)
    if not verify_github_signature(secret, body_content, request.headers.get("X-Hub-Signature-256", "")):
        if not secret:
            logger.warning("Rejected legacy GitHub webhook for org %s: no webhook secret on file. Reconnect GitHub "
                           "for this project (or install the NovaScan GitHub App) to re-sign the hook.", org_id)
        raise HTTPException(status_code=401, detail="Invalid or missing GitHub webhook signature")

    event_type = request.headers.get("X-GitHub-Event")
    if event_type == "pull_request" and payload.get("action") in ["opened", "synchronize", "reopened"]:
        job_id = await enqueue(
            "github.legacy_pull_request", {"org_id": org_id, "project_id": project_id, "event": payload},
            org_id=org_id, idempotency_key=request.headers.get("X-GitHub-Delivery"),
            description=f"{(payload.get('repository') or {}).get('full_name')}#{(payload.get('pull_request') or {}).get('number')}",
        )
        return {"status": "accepted", "job_id": job_id}
    return {"status": "ignored"}


async def _process_legacy_pull_request(org_id: str, project_id: Optional[str], payload: dict):
    pr = payload.get("pull_request") or {}
    pr_number = pr.get("number")
    repo_full_name = (payload.get("repository") or {}).get("full_name")
    title = pr.get("title", "Untitled")
    user_login = (pr.get("user") or {}).get("login", "Unknown")
    logger.info("Processing PR #%s (%s) for org %s", pr_number, repo_full_name, org_id)

    creds = await get_org_credentials(org_id, repo_full_name, project_id)
    if not creds:
        logger.error("No credentials found for %s; skipping analysis", repo_full_name)
        return
    diff_text = ""
    if creds.get("github_token"):
        diff_text = await _fetch_pull_request_diff(creds["github_token"], repo_full_name, pr_number, pr.get("diff_url"))
    risk_analysis = await _github_analysis(org_id, creds.get("project_id"), repo_full_name, pr, diff_text, creds)
    scan_id = await save_scan_to_db(
        org_id, repo_full_name, pr_number, risk_analysis, pr.get("html_url"),
        pr_title=title, pr_author=user_login, project_id=creds.get("project_id"),
        head_sha=(pr.get("head") or {}).get("sha"),
    )
    deliveries = await dispatch_notifications(creds, risk_analysis, {
        "summary": f"PR #{pr_number} in {repo_full_name}", "title": title, "url": pr.get("html_url"),
        "repo": repo_full_name, "pr_id": pr_number, "author": user_login, "scan_id": str(scan_id) if scan_id else None,
    }, org_id)
    if scan_id and deliveries:
        await get_database()["scans"].update_one({"_id": scan_id}, {"$set": {"deliveries": deliveries, "deliveries_updated_at": datetime.utcnow()}})


async def _process_github_app_event(org_id: str, project_id: str, payload: dict, connection: Optional[dict] = None):
    action = payload.get("action")
    pr = payload.get("pull_request") or {}
    if action == "closed" and pr.get("merged"):
        return await _record_merge_evidence(org_id, project_id, payload)
    if action not in ("opened", "synchronize", "reopened"):
        return {"status": "ignored"}
    repo_name = (payload.get("repository") or {}).get("full_name")
    if not (pr.get("number") and repo_name):
        return {"status": "skipped", "message": "Missing pull request or repository"}
    creds = await get_org_credentials(org_id, repo_name, project_id)
    if not creds or not creds.get("github_token"):
        return {"status": "error", "message": "Project/repository credentials could not be resolved for this installation"}
    diff_text = await _fetch_pull_request_diff(
        creds["github_token"], repo_name, pr["number"], pr.get("diff_url")
    )
    risk = await _github_analysis(org_id, project_id, repo_name, pr, diff_text, creds)
    author = (pr.get("user") or {}).get("login", "Unknown")
    head_sha = (pr.get("head") or {}).get("sha")
    scan_id = await save_scan_to_db(org_id, repo_name, pr["number"], risk, pr.get("html_url"), pr_title=pr.get("title", "Untitled"), pr_author=author, project_id=project_id, head_sha=head_sha)

    # Post the verdict as a GitHub check so it can gate merges.
    policy = risk.get("policy") or {}
    threshold = int(policy.get("threshold") or creds["merge_block_threshold"])
    gate_on = policy.get("merge_gate_enabled", creds.get("merge_gate_enabled", True))
    if connection and head_sha and gate_on:
        check_payload = github_checks.build_check_payload(
            risk, head_sha=head_sha, threshold=threshold, scan_id=str(scan_id) if scan_id else None,
        )
        check = await github_checks.publish_check_run(
            connection["installation_id"], connection["repository_id"], repo_name, check_payload,
        )
        if check and scan_id:
            await get_database()["scans"].update_one({"_id": scan_id}, {"$set": {"check_run": {**check, "threshold": threshold}}})

    deliveries = await dispatch_notifications(creds, risk, {
        "summary": f"PR #{pr['number']} in {repo_name}", "title": pr.get("title", "Untitled"),
        "url": pr.get("html_url"), "repo": repo_name, "pr_id": pr["number"], "author": author,
        "scan_id": str(scan_id) if scan_id else None,
    }, org_id)
    if scan_id and deliveries:
        await get_database()["scans"].update_one({"_id": scan_id}, {"$set": {"deliveries": deliveries, "deliveries_updated_at": datetime.utcnow()}})
    return {"status": "processed"}


async def _record_merge_evidence(org_id: str, project_id: str, payload: dict):
    """On merge, attach reviewer approvals to the PR's latest scan (change-management evidence)."""
    pr = payload.get("pull_request") or {}
    repo_name = (payload.get("repository") or {}).get("full_name")
    evidence = {"reviews_available": False}
    creds = await get_org_credentials(org_id, repo_name, project_id)
    if creds and creds.get("github_token"):
        try:
            evidence = await github_checks.fetch_review_evidence(creds["github_token"], repo_name, pr["number"])
        except Exception:
            logger.exception("Could not fetch review evidence for %s#%s", repo_name, pr.get("number"))
    merged_at = pr.get("merged_at")
    try:
        merged_at = datetime.strptime(merged_at, "%Y-%m-%dT%H:%M:%SZ") if merged_at else datetime.utcnow()
    except ValueError:
        merged_at = datetime.utcnow()
    merge = {
        **evidence,
        "merged_at": merged_at,
        "merged_by": (pr.get("merged_by") or {}).get("login"),
        "merge_commit_sha": pr.get("merge_commit_sha"),
        "base_branch": (pr.get("base") or {}).get("ref"),
    }
    db = get_database()
    latest = await db["scans"].find_one(
        {"org_id": str(org_id), "repo": repo_name, "pr_id": pr.get("number")}, sort=[("timestamp", -1)],
    )
    if not latest:
        return {"status": "ignored", "message": "No NovaScan analysis exists for this PR"}
    await db["scans"].update_one({"_id": latest["_id"]}, {"$set": {"merge": merge}})
    return {"status": "processed", "evidence": "merge"}


async def _process_check_run_action(org_id: str, connection: dict, payload: dict):
    """Handle the "False positive" / "Useful alert" buttons on the NovaScan check."""
    if payload.get("action") != "requested_action":
        return {"status": "ignored"}
    check_run = payload.get("check_run") or {}
    if check_run.get("name") != github_checks.CHECK_NAME or not check_run.get("external_id"):
        return {"status": "ignored"}
    identifier = (payload.get("requested_action") or {}).get("identifier")
    verdict = {github_checks.ACTION_FALSE_POSITIVE: "false_positive", github_checks.ACTION_USEFUL: "useful"}.get(identifier)
    if not verdict:
        return {"status": "ignored"}
    actor = (payload.get("sender") or {}).get("login") or "github-user"
    scan = await record_feedback(check_run["external_id"], verdict, actor, source="github_check", org_id=org_id)
    if not scan:
        return {"status": "error", "message": "Scan not found"}
    await _republish_check(scan, connection, payload["repository"]["full_name"], check_run.get("id"), check_run.get("head_sha"))
    return {"status": "processed", "verdict": verdict}


async def _republish_check(scan: dict, connection: dict, repo_full_name: str, check_run_id=None, head_sha=None):
    """Re-render the NovaScan check after feedback (a false positive unblocks the merge)."""
    threshold = int((scan.get("check_run") or {}).get("threshold") or settings.DEFAULT_MERGE_BLOCK_THRESHOLD)
    check_run_id = check_run_id or (scan.get("check_run") or {}).get("id")
    if not check_run_id:
        return None
    updated = github_checks.build_check_payload(
        {**scan, "reason": scan.get("summary")}, head_sha=head_sha or scan.get("head_sha") or "",
        threshold=threshold, scan_id=str(scan["_id"]), feedback=scan.get("feedback"),
    )
    result = await github_checks.publish_check_run(
        connection["installation_id"], connection["repository_id"], repo_full_name, updated, check_run_id=check_run_id,
    )
    if result:
        await get_database()["scans"].update_one({"_id": scan["_id"]}, {"$set": {"check_run": {**result, "threshold": threshold}}})
    return result


async def sync_check_after_feedback(scan: dict) -> None:
    """Called when feedback arrives from the dashboard or Slack rather than GitHub."""
    provider = (scan.get("check_run") or {}).get("provider") if scan else None
    if provider in ("bitbucket", "azure_devops"):
        from app.api.v1.endpoints import azure_devops, bitbucket
        try:
            await (bitbucket if provider == "bitbucket" else azure_devops).sync_after_feedback(scan)
        except Exception:
            logger.exception("Could not update the %s status after feedback", provider)
        return
    if scan and (scan.get("check_run") or {}).get("provider") == "gitlab":
        from app.api.v1.endpoints.gitlab import sync_gitlab_after_feedback
        try:
            await sync_gitlab_after_feedback(scan)
        except Exception:
            logger.exception("Could not update the GitLab status after feedback")
        return
    if not (scan and (scan.get("check_run") or {}).get("id") and scan.get("project_id")):
        return
    connection = await get_database()["oauth_connections"].find_one({
        "provider": "github", "project_id": {"$in": [str(scan["project_id"])] + ([ObjectId(str(scan["project_id"]))] if ObjectId.is_valid(str(scan["project_id"])) else [])},
    })
    if connection and connection.get("installation_id") and connection.get("repository_id"):
        try:
            await _republish_check(scan, connection, scan.get("repo"))
        except Exception:
            logger.exception("Could not update the GitHub check after feedback")


async def _record_marketplace_purchase(payload: dict):
    """Record GitHub Marketplace plan changes for the purchasing account."""
    purchase = payload.get("marketplace_purchase") or {}
    account = purchase.get("account") or {}
    if not account.get("login"):
        return {"status": "skipped"}
    db = get_database()
    if db is None:
        return {"status": "error", "message": "Database unavailable"}
    plan = purchase.get("plan") or {}
    await db["marketplace_accounts"].update_one(
        {"account_id": account.get("id")},
        {"$set": {
            "account_id": account.get("id"),
            "account_login": account.get("login"),
            "account_type": account.get("type"),
            "plan_id": plan.get("id"),
            "plan_name": plan.get("name"),
            "unit_count": purchase.get("unit_count"),
            "on_free_trial": purchase.get("on_free_trial"),
            "status": "cancelled" if payload.get("action") == "cancelled" else "active",
            "last_action": payload.get("action"),
            "updated_at": datetime.utcnow(),
        }},
        upsert=True,
    )
    return {"status": "processed"}


def _slack_channel_url(channel_id: Optional[str]) -> Optional[str]:
    if channel_id and re.fullmatch(r"[CGD][A-Z0-9]+", channel_id.upper()):
        return f"https://app.slack.com/archives/{channel_id}"
    return None


async def dispatch_notifications(creds, risk_data, event_data, org_id: str, existing_delivery=None):
    """
    Handles alerts. Now uses the 'creds' dictionary which contains the correct tokens.
    """
    db = get_database()
    existing_delivery = existing_delivery or {}
    notion_url = (existing_delivery.get("notion") or {}).get("url")
    jira_url = (existing_delivery.get("jira") or {}).get("url")
    slack_url = (existing_delivery.get("slack") or {}).get("url")
    notion_done = (existing_delivery.get("notion") or {}).get("status") == "created"
    jira_done = (existing_delivery.get("jira") or {}).get("status") == "created"
    slack_done = (existing_delivery.get("slack") or {}).get("status") == "sent"
    notion_error = (existing_delivery.get("notion") or {}).get("error")
    slack_error = (existing_delivery.get("slack") or {}).get("error")
    if slack_done and not slack_url:
        slack_url = _slack_channel_url(creds.get("slack_channel"))

    # Lookup Org just for Manager Info (Tokens are already in 'creds')
    query = {"$or": [{"_id": org_id}, {"_id": ObjectId(org_id) if ObjectId.is_valid(org_id) else None}]}
    org = await db["organizations"].find_one(query)
    
    manager_name = "Project Manager"
    manager_email = settings.SMTP_USER # Default
    
    if org:
        manager = await db["users"].find_one({"_id": org.get("manager_id")})
        if manager:
            manager_name = manager.get("full_name", "Project Manager")
            manager_email = manager.get("email")

    risk_score = int(risk_data.get("risk_score", 0) or 0)

    # --- 1. Create a Notion audit report for medium or higher risk ---
    if risk_score >= 4 and not notion_done and not notion_url and creds.get("notion_token") and (creds.get("notion_parent_page_id") or creds.get("notion_database_id")):
        notion_res = await notion_bot.create_incident_report(
            analysis=risk_data,
            event_summary=event_data["summary"],
            pr_url=event_data["url"],
            notion_token=creds.get("notion_token"),
            database_id=creds.get("notion_database_id"),
            parent_page_id=creds.get("notion_parent_page_id"),
            report_context=event_data,
            database_status_type=creds.get("notion_database_status_type") or "status",
        )
        if notion_res and notion_res.get("url"):
            notion_url = notion_res.get("url")
            notion_done = True
            logger.info(f"📄 Notion report created: {notion_url}")
        elif notion_res and notion_res.get("error"):
            notion_error = notion_res["error"]
    elif risk_score >= 4:
        logger.info("ℹ️ Notion skipped (Tokens missing in Project settings)")

    # --- 2. Raise Slack and Jira alerts for medium/high scores ---
    
    if risk_score >= 4:
        # Slack
        if not slack_done and not slack_url and creds.get("slack_token") and creds.get("slack_channel"):
            slack_result = await send_slack_alert(creds, event_data["repo"], event_data["pr_id"], risk_data, notion_url, org_id, scan_id=event_data.get("scan_id"))
            if isinstance(slack_result, dict):
                slack_url = slack_result.get("url")
                slack_done = slack_result.get("status") == "sent"
                slack_error = slack_result.get("error")
            else:
                slack_url = slack_result
                slack_done = bool(slack_url)
        
        # Jira
        if not jira_done and not jira_url and creds.get("jira_oauth_token") and creds.get("jira_cloud_id"):
            jira_url = await create_jira_ticket_oauth(creds, event_data["repo"], event_data["pr_id"], event_data["title"], risk_data, event_data["url"], notion_url)
            jira_done = bool(jira_url)
        elif not jira_done and not jira_url and creds.get("jira_url") and creds.get("jira_token"):
            jira_url = create_jira_ticket(creds, event_data["repo"], event_data["pr_id"], event_data["title"], risk_data, event_data["url"], notion_url)
            jira_done = bool(jira_url)

    # --- 3. High Risk Email ---
    if risk_score >= 6:
        # Simple lookup for now
        employees = [] # Add your employee lookup logic here if needed
        # await send_manager_to_employee_alert(...) 
        pass

    return {
        "notion": {"url": notion_url, "status": "created" if notion_done else ("failed" if notion_error else "unavailable"), "error": notion_error},
        "jira": {"url": jira_url, "status": "created" if jira_done else "unavailable"},
        "slack": {"url": slack_url, "status": "sent" if slack_done else ("failed" if slack_error else "unavailable"), "error": slack_error},
    }
        
async def send_slack_alert(creds, repo, pr_id, risk_data, notion_url, org_id, scan_id=None):
    client = WebClient(token=creds["slack_token"])
    main_text = f"🚨 NovaScan Risk Alert: PR #{pr_id} in {repo}"

    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": "🚨 NovaScan Risk Alert"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*Repo:* {repo} | *PR:* #{pr_id}\n*Score:* {risk_data.get('risk_score')}/10\n*Reason:* {risk_data.get('reason')}"}}
    ]
    citations = ((risk_data.get("team_context") or {}).get("citations") or [])[:3]
    if citations:
        refs = "\n".join(
            f"• {'<' + c['url'] + '|' + c['title'] + '>' if c.get('url') else c.get('title')} ({c.get('effect')}): {c.get('why') or ''}"[:300]
            for c in citations
        )
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Team context considered:*\n{refs}"}]})

    action_elements = []
    if notion_url:
        action_elements.append({"type": "button", "text": {"type": "plain_text", "text": "📄 View Notion Report"}, "url": notion_url, "style": "primary"})
    else:
        action_elements.append({"type": "button", "text": {"type": "plain_text", "text": "📝 Generate Report Manually"}, "style": "danger", "action_id": "trigger_notion_pm", "value": f"{org_id}|https://github.com/{repo}/pull/{pr_id}"})
    if scan_id:
        action_elements.append({"type": "button", "text": {"type": "plain_text", "text": "👍 Useful"}, "action_id": SLACK_ACTION_USEFUL, "value": scan_id})
        action_elements.append({"type": "button", "text": {"type": "plain_text", "text": "🚫 False positive"}, "action_id": SLACK_ACTION_FP, "value": scan_id})

    if action_elements:
        blocks.append({"type": "actions", "elements": action_elements})

    try:
        response = client.chat_postMessage(channel=creds["slack_channel"], text=main_text, blocks=blocks)
        permalink = None
        if response.get("channel") and response.get("ts"):
            try:
                permalink = client.chat_getPermalink(channel=response["channel"], message_ts=response["ts"]).get("permalink")
                return {"url": permalink, "status": "sent"}
            except Exception:
                logger.info("Slack message sent but permalink lookup failed")
                return {"url": None, "status": "sent"}
        logger.info("Slack alert sent")
        return {"url": None, "status": "sent"}
    except Exception as e:
        logger.error(f"❌ Slack Error: {e}")
        slack_response = getattr(e, "response", None)
        slack_api_error = slack_response.get("error") if hasattr(slack_response, "get") else None
        if slack_api_error == "not_in_channel" and creds.get("slack_incoming_webhook_url"):
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    webhook_response = await client.post(
                        creds["slack_incoming_webhook_url"],
                        json={"text": main_text, "blocks": blocks},
                    )
                if webhook_response.status_code == 200 and webhook_response.text.strip() == "ok":
                    logger.info("Slack alert delivered through the project's incoming webhook")
                    return {"url": _slack_channel_url(creds.get("slack_channel")), "status": "sent"}
                return {"url": None, "status": "failed", "error": f"Slack incoming webhook returned HTTP {webhook_response.status_code}"}
            except Exception as webhook_exc:
                logger.error("Slack incoming webhook fallback failed: %s", webhook_exc)
                return {"url": None, "status": "failed", "error": str(webhook_exc)[:300]}
        if slack_api_error == "not_in_channel":
            return {
                "url": None,
                "status": "failed",
                "error": "NovaScan bot is not in the configured Slack channel. Invite the NovaScan app to that channel, then retry delivery.",
            }
        return {"url": None, "status": "failed", "error": str(e)[:300]}

def create_jira_ticket(creds, repo, pr_id, pr_title, risk_data, pr_url, notion_url=None):
    try:
        from jira import JIRA
        jira = JIRA(server=creds["jira_url"], basic_auth=(creds["jira_email"], creds["jira_token"]))
        
        desc = f"Risk Score: {risk_data.get('risk_score')}/10\nReason: {risk_data.get('reason')}\nPR Link: {pr_url}"
        if notion_url:
            desc += f"\nDetailed Report: {notion_url}"

        issue_dict = {
            'project': {'key': creds["jira_project_key"]}, 
            'summary': f"[Risk Detected] PR #{pr_id}: {pr_title}",
            'description': desc,
            'issuetype': {'name': 'Task'},
        }
        issue = jira.create_issue(fields=issue_dict)
        logger.info("Jira ticket created: %s", issue.key)
        return f"{creds['jira_url'].rstrip('/')}/browse/{issue.key}"
    except Exception as e:
        logger.error(f"❌ Jira Error: {e}")


async def create_jira_ticket_oauth(creds, repo, pr_id, pr_title, risk_data, pr_url, notion_url=None):
    cloud_id = creds.get("jira_cloud_id")
    token = creds.get("jira_oauth_token")
    if not cloud_id or not token:
        return None
    description = f"Risk Score: {risk_data.get('risk_score')}/10\nReason: {risk_data.get('reason')}\nPR Link: {pr_url}"
    if notion_url:
        description += f"\nDetailed Report: {notion_url}"
    payload = {
        "fields": {
            "project": {"key": creds.get("jira_project_key", "KAN")},
            "summary": f"[Risk Detected] PR #{pr_id}: {pr_title}",
            "description": {
                "type": "doc",
                "version": 1,
                "content": [{"type": "paragraph", "content": [{"type": "text", "text": description}]}],
            },
            "issuetype": {"name": "Task"},
        }
    }
    endpoint = f"https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/3/issue"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                endpoint,
                json=payload,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
            )
        if response.status_code in (200, 201):
            logger.info("Jira issue created for project %s", creds.get("jira_project_key", "KAN"))
            issue_key = response.json().get("key")
            site_url = (creds.get("jira_url") or "").rstrip("/")
            return f"{site_url}/browse/{issue_key}" if site_url and issue_key else None
        else:
            logger.warning("Jira OAuth issue create failed (%s): %s", response.status_code, response.text[:300])
    except Exception as exc:
        logger.exception("Jira OAuth issue create failed: %s", exc)
    return None

# --- INTERACTIVE HANDLER ---
SLACK_ACTION_USEFUL = "novascan_feedback_useful"
SLACK_ACTION_FP = "novascan_feedback_fp"


def verify_slack_signature(signing_secret: str, timestamp: str, body: bytes, signature: str, now: Optional[float] = None) -> bool:
    """Slack request signing (v0): HMAC-SHA256 over "v0:{ts}:{body}", 5-minute replay window."""
    if not (signing_secret and timestamp and signature):
        return False
    try:
        if abs((now or time.time()) - int(timestamp)) > 60 * 5:
            return False
    except ValueError:
        return False
    base = b"v0:" + timestamp.encode() + b":" + body
    expected = "v0=" + hmac.new(signing_secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


async def _handle_slack_feedback(payload: dict, action: dict, background_tasks: BackgroundTasks):
    verdict = "useful" if action["action_id"] == SLACK_ACTION_USEFUL else "false_positive"
    scan_id = action.get("value") or ""
    db = get_database()
    scan = await db["scans"].find_one(scan_id_query(scan_id)) if db is not None else None
    if not scan:
        return {"status": "error"}
    # The clicking workspace must be the one connected to this scan's project.
    slack_conn = await db["oauth_connections"].find_one({"provider": "slack", "project_id": {"$in": [str(scan.get("project_id")), ObjectId(str(scan["project_id"])) if ObjectId.is_valid(str(scan.get("project_id"))) else None]}})
    expected_team = (slack_conn or {}).get("team_id")
    if expected_team and expected_team != (payload.get("team") or {}).get("id"):
        logger.warning("Rejected Slack feedback from a workspace not linked to this project")
        return {"status": "error"}
    user = payload.get("user") or {}
    actor = f"slack:{user.get('username') or user.get('name') or user.get('id')}"
    updated = await record_feedback(scan_id, verdict, actor, source="slack", org_id=scan.get("org_id"))
    await enqueue("feedback.sync_check", {"scan_id": str(updated["_id"])}, org_id=str(scan.get("org_id")))
    await audit.record(db, org_id=scan.get("org_id"), action="scan.feedback", target_type="scan", target_id=str(updated["_id"]),
                       actor={"actor_type": "integration", "name": actor}, metadata={"verdict": verdict, "source": "slack"})
    if payload.get("response_url"):
        label = "useful" if verdict == "useful" else "a false positive"
        await enqueue("slack.ephemeral", {"response_url": payload["response_url"],
                                          "text": f"Thanks. Recorded this alert as {label}."})
    return {"status": "ok"}


async def _slack_ephemeral(response_url: str, text: str):
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(response_url, json={"response_type": "ephemeral", "replace_original": False, "text": text})
    except Exception:
        logger.info("Could not post Slack ephemeral confirmation")


@router.post("/slack/actions")
async def handle_slack_interactive(request: Request, background_tasks: BackgroundTasks):
    body = await request.body()
    signing_secret = settings.SLACK_SIGNING_SECRET
    signed = verify_slack_signature(
        signing_secret or "", request.headers.get("X-Slack-Request-Timestamp", ""), body,
        request.headers.get("X-Slack-Signature", ""),
    )
    if signing_secret and not signed:
        raise HTTPException(status_code=401, detail="Invalid Slack signature")
    try:
        form_data = await request.form()
        payload = json.loads(form_data["payload"])
        action = payload["actions"][0]

        if action["action_id"] in (SLACK_ACTION_USEFUL, SLACK_ACTION_FP):
            if not signed:
                # Feedback edits the audit trail and can unblock merges: never accept it unsigned.
                logger.error("Slack feedback ignored: set SLACK_SIGNING_SECRET to enable signed Slack actions")
                return {"status": "error", "message": "Slack signing secret not configured"}
            return await _handle_slack_feedback(payload, action, background_tasks)

        if action["action_id"] == "trigger_notion_pm":
            if not signing_secret:
                logger.warning("Accepting unsigned Slack action; configure SLACK_SIGNING_SECRET")
            raw_value = action["value"]
            if "|" not in raw_value: return {"status": "error"}
            org_id, pr_url = raw_value.split("|", 1)

            # Use REPO NAME from URL to find credentials
            repo_name_from_url = pr_url.split("github.com/")[1].split("/pull")[0]
            creds = await get_org_credentials(org_id, repo_name_from_url)

            if not creds: return {"status": "error"}

            background_tasks.add_task(
                notion_bot.create_incident_report,
                analysis={"reason": f"Manual Trigger by {payload['user']['username']}", "risk_score": 8},
                event_summary="Developer Initiated Report",
                pr_url=pr_url,
                notion_token=creds.get("notion_token"),
                database_id=creds.get("notion_database_id")
            )
            return {"status": "ok"}
    except Exception as e:
        logger.error(f"❌ Error handling Slack interaction: {e}")
        return {"status": "error"}
    return {"status": "ok"}
