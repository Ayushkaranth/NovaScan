from fastapi import APIRouter, HTTPException, Body, Depends
import httpx
from datetime import datetime
from dotenv import load_dotenv
from app.api.v1.endpoints.auth import get_current_user, check_role
from app.models.user import User
from app.core.database import get_database
from typing import List, Dict, Any
from bson import ObjectId
from app.services.integration.oauth_token_manager import oauth_token_manager
import logging

logger = logging.getLogger(__name__)

load_dotenv()
router = APIRouter()

# 1. CREATE PROJECT (Shell)
@router.post("/project")
async def create_project_shell(
    name: str = Body(...),
    repo_owner: str = Body(...),
    repo_name: str = Body(...),
    current_user: User = Depends(get_current_user)
):
    if current_user.role not in ("admin", "manager", "hr"):
        raise HTTPException(status_code=403, detail="Only admins and managers can create projects")

    if not current_user.current_org_id:
        raise HTTPException(status_code=400, detail="You must belong to an Organization first")

    db = get_database()

    # 1. SAVE TO 'PROJECTS' COLLECTION
    new_project = {
        "organization_id": current_user.current_org_id,
        "name": name,
        "slug": name.lower().replace(" ", "-"),
        "repo_owner": repo_owner.strip(),
        "repo_name": repo_name.strip(),
        "created_by": current_user.id,
        "manager_id": current_user.id if current_user.role == "manager" else None,
        "employee_ids": [],
        "created_at": datetime.utcnow(),
        "settings": {"jira_project_key": "SCRUM"}
    }
    
    result = await db["projects"].insert_one(new_project)
    project_id = str(result.inserted_id)
    return {"status": "success", "project_id": project_id, "message": "Project created successfully"}

# 2. ASSIGN TEAM
@router.post("/assign-team")
async def assign_team(
    project_id: str = Body(..., alias="org_id"),
    manager_id: str = Body(...),
    employee_ids: List[str] = Body(...),
    hr_user: User = Depends(check_role("admin"))
):
    db = get_database()

    project = await db["projects"].find_one({"_id": ObjectId(project_id)})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    if project["organization_id"] != hr_user.current_org_id:
        raise HTTPException(status_code=403, detail="Project does not belong to your organization")

    await db["projects"].update_one(
        {"_id": ObjectId(project_id)},
        {
            "$set": {
                "manager_id": manager_id,
                "employee_ids": employee_ids
            }
        }
    )

    notif_list = []
    notif_list.append({
        "user_id": manager_id,
        "title": "New Assignment",
        "message": f"You are now managing {project['name']}.",
        "project_id": project_id,
        "created_at": datetime.utcnow(),
        "is_read": False
    })
    
    for emp_id in employee_ids:
        notif_list.append({
            "user_id": emp_id,
            "title": "Project Joined",
            "message": f"You've joined {project['name']}.",
            "project_id": project_id,
            "created_at": datetime.utcnow(),
            "is_read": False
        })
        
    if notif_list:
        await db["notifications"].insert_many(notif_list)

    project_settings = project.get("settings", {})
    slack_credentials = await oauth_token_manager.credentials_for_project(hr_user.current_org_id, project_id)
    slack_token = slack_credentials.get("slack_token") or project_settings.get("slack_bot_token")
    if slack_token and project_settings.get("slack_channel"):
        await broadcast_team_assignment(
            token=slack_token,
            channel=project_settings["slack_channel"],
            project_name=project["name"],
            manager_id=manager_id,
            employee_ids=employee_ids
        )
    
    return {"status": "success", "message": "Team updated, Slack notified, and Dashboard updated."}

# 3. MASTER ONBOARD (All-in-One Wizard)
@router.post("/master-onboard")
async def master_onboard(
    payload: Dict[str, Any] = Body(...),
    hr_user: User = Depends(get_current_user)
):
    """
    Creates Project, Settings, and Team Assignments in one go.
    """
    db = get_database()

    if hr_user.role not in ("admin", "manager", "hr"):
        raise HTTPException(status_code=403, detail="Only admins and managers can create projects")
    
    if not hr_user.current_org_id:
        raise HTTPException(status_code=400, detail="Join an organization first")

    if not all(payload.get(key) for key in ("name", "repo_owner", "repo_name", "manager_id")):
        raise HTTPException(status_code=422, detail="Project name, repository, and manager are required")

    # Managers can only assign projects to themselves. Admins/HR can choose any manager.
    manager_id = str(payload["manager_id"])
    if hr_user.role == "manager" and manager_id != hr_user.id:
        raise HTTPException(status_code=403, detail="Managers can only assign projects to themselves")
    manager = await db["users"].find_one({"_id": manager_id})
    if not manager and ObjectId.is_valid(manager_id):
        manager = await db["users"].find_one({"_id": ObjectId(manager_id)})
    if not manager or str(manager.get("current_org_id")) != str(hr_user.current_org_id):
        raise HTTPException(status_code=400, detail="The selected manager must belong to your organization")
    if manager.get("role") not in ("admin", "manager", "hr"):
        raise HTTPException(status_code=400, detail="The selected project manager must have a manager role")

    employee_ids = [str(member_id) for member_id in payload.get("employee_ids", [])]
    if hr_user.role == "manager" and employee_ids:
        raise HTTPException(status_code=403, detail="Managers can remove project members after creation, but cannot add them")
    for employee_id in employee_ids:
        employee = await db["users"].find_one({"_id": employee_id})
        if not employee and ObjectId.is_valid(employee_id):
            employee = await db["users"].find_one({"_id": ObjectId(employee_id)})
        if not employee or str(employee.get("current_org_id")) != str(hr_user.current_org_id):
            raise HTTPException(status_code=400, detail="All assigned employees must belong to your organization")

    # OAuth connections are authorized after project creation and stored per project.
    project_id = str(ObjectId())
    
    new_project = {
        "_id": ObjectId(project_id), # Ensure it's stored as ObjectId
        "organization_id": hr_user.current_org_id, 
        "name": payload["name"],
        "slug": payload["name"].lower().replace(" ", "-"),
        "repo_owner": payload["repo_owner"].strip(),
        "repo_name": payload["repo_name"].strip(),
        "created_by": hr_user.id,
        "manager_id": payload["manager_id"],
        "employee_ids": employee_ids,
        "created_at": datetime.utcnow(),
        "settings": {
            "jira_project_key": "KAN",
            "notion_token": payload.get("notion_token"),
            "notion_database_id": payload.get("notion_database_id")
        }
    }
    
    await db["projects"].insert_one(new_project)

    # 3. Create Dashboard Notifications
    notif_batch = [
        {
            "user_id": payload["manager_id"], 
            "title": "New Assignment", 
            "message": f"Manager for {payload['name']}", 
            "project_id": project_id,
            "is_read": False, 
            "created_at": datetime.utcnow()
        }
    ]
    for emp_id in employee_ids:
        notif_batch.append({
            "user_id": emp_id, 
            "title": "New Assignment", 
            "message": f"Assigned to {payload['name']}", 
            "project_id": project_id,
            "is_read": False, 
            "created_at": datetime.utcnow()
        })
    
    if notif_batch:
        await db["notifications"].insert_many(notif_batch)

    return {"status": "success", "project_id": project_id, "integrations": []}

# --- Helper ---
async def broadcast_team_assignment(token: str, channel: str, project_name: str, manager_id: str, employee_ids: list):
    try:
        async with httpx.AsyncClient() as client:
            message = {
                "channel": channel,
                "text": f"🏗️ *New Project Infrastructure Deployed: {project_name}*\n"
                        f"👤 *Manager ID:* {manager_id}\n"
                        f"👥 *Team Size:* {len(employee_ids)} members"
            }
            await client.post(
                "https://slack.com/api/chat.postMessage",
                json=message,
                headers={"Authorization": f"Bearer {token}"}
            )
    except Exception as e:
        logger.info(f"Slack broadcast failed: {e}")


# --- FIRST-RUN CHECKLIST -------------------------------------------------------

def _org_values(org_id):
    text = str(org_id)
    return [text] + ([ObjectId(text)] if ObjectId.is_valid(text) else [])


@router.get("/checklist")
async def onboarding_checklist(current_user: User = Depends(get_current_user)):
    """Steps from sign-up to the first blocked risky PR, computed from real data."""
    db = get_database()
    org_id = current_user.current_org_id
    user = await db["users"].find_one({"email": current_user.email}, {"onboarding_dismissed_at": 1, "mfa_enabled": 1})
    if not org_id:
        steps = [{"id": "create_org", "title": "Create your organization", "done": False, "href": "/org/setup",
                  "description": "Or open the invitation link a teammate sent you."}]
        return {"steps": steps, "completed": 0, "total": 1, "dismissed": False}
    values = _org_values(org_id)
    projects = await db["projects"].count_documents({"organization_id": {"$in": values}})
    repo = await db["oauth_connections"].count_documents(
        {"org_id": str(org_id), "provider": {"$in": ["github", "gitlab", "bitbucket", "azure_devops"]}})
    slack = await db["oauth_connections"].count_documents({"org_id": str(org_id), "provider": "slack"})
    scans = await db["scans"].count_documents({"org_id": {"$in": values}})
    gated = await db["scans"].count_documents({"org_id": {"$in": values}, "check_run": {"$exists": True}})
    members = await db["users"].count_documents({"current_org_id": {"$in": values}})
    invites = await db["org_invites"].count_documents({"org_id": str(org_id), "accepted_at": None, "revoked_at": None})
    steps = [
        {"id": "create_project", "title": "Add a project", "done": projects > 0, "href": "/projects/new",
         "description": "A project links one repository to its team, Slack channel and merge gate."},
        {"id": "connect_repo", "title": "Connect GitHub or GitLab", "done": repo > 0, "href": "/dashboard/projects",
         "description": "Install the NovaScan GitHub App on the repository, or add a GitLab webhook."},
        {"id": "first_scan", "title": "Open a pull request", "done": scans > 0, "href": "/dashboard/risks",
         "description": "NovaScan reviews it within a minute and posts a check on the PR."},
        {"id": "merge_gate", "title": "Turn on the merge gate", "done": gated > 0, "href": "/docs/merge-gate",
         "description": "Mark “NovaScan Risk Review” as a required check in branch protection."},
        {"id": "connect_slack", "title": "Send alerts to Slack", "done": slack > 0, "href": "/dashboard/projects",
         "description": "High-risk PRs post to a channel with Useful / False positive buttons."},
        {"id": "invite_team", "title": "Invite your team", "done": members > 1 or invites > 0, "href": "/dashboard/team",
         "description": "Reviewers' feedback is what makes NovaScan quieter over time."},
        {"id": "secure_account", "title": "Turn on two-factor authentication", "done": bool((user or {}).get("mfa_enabled")),
         "href": "/dashboard/profile#security", "description": "Protects the account that controls your merge gate."},
    ]
    done = sum(1 for s in steps if s["done"])
    return {"steps": steps, "completed": done, "total": len(steps),
            "dismissed": bool((user or {}).get("onboarding_dismissed_at"))}


@router.post("/checklist/dismiss")
async def dismiss_checklist(current_user: User = Depends(get_current_user)):
    await get_database()["users"].update_one({"email": current_user.email},
                                             {"$set": {"onboarding_dismissed_at": datetime.utcnow()}})
    return {"dismissed": True}
