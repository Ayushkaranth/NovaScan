from fastapi import APIRouter
from app.api.v1.endpoints import auth, organizations, integrations, webhooks, onboarding, notification, projects, risks, standup, gmeet, settings, oauth, dashboard, teams, compliance, gitlab

api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(organizations.router, prefix="/organizations", tags=["Organizations"])
api_router.include_router(integrations.router, prefix="/integrations", tags=["Integrations"])
api_router.include_router(webhooks.router, prefix="/webhooks", tags=["Webhooks"])
api_router.include_router(onboarding.router, prefix="/onboarding", tags=["onboarding"])
api_router.include_router(notification.router, prefix="/notifications", tags=["notifications"]) 
api_router.include_router(projects.router, prefix="/projects", tags=["Projects"])
api_router.include_router(risks.router, prefix="/risks", tags=["Risks"])
api_router.include_router(standup.router, prefix="/standup", tags=["Standup"])
api_router.include_router(teams.router, prefix="/teams", tags=["Teams"])
api_router.include_router(gmeet.router, prefix="/gmeet", tags=["Google Meet"])
api_router.include_router(settings.router, prefix="/settings", tags=["Settings"])
api_router.include_router(oauth.router, prefix="/oauth", tags=["OAuth Connectors"])
api_router.include_router(dashboard.router, prefix="/dashboard", tags=["Dashboard"])
api_router.include_router(compliance.router, prefix="/compliance", tags=["Compliance"])
api_router.include_router(gitlab.router, prefix="/gitlab", tags=["GitLab"])
