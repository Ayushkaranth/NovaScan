from fastapi import APIRouter

from app.api.v1.endpoints import (
    api_keys,
    audit_log,
    auth,
    azure_devops,
    bitbucket,
    compliance,
    dashboard,
    data_controls,
    gitlab,
    gmeet,
    integrations,
    jobs_admin,
    notification,
    oauth,
    onboarding,
    organizations,
    projects,
    public_api,
    risks,
    settings,
    sso,
    standup,
    status,
    teams,
    webhooks,
)

api_router = APIRouter()

# Sub-routers with fixed paths go before routers that capture path parameters.
api_router.include_router(sso.auth_router, prefix="/auth/sso", tags=["Auth: SSO"])
api_router.include_router(data_controls.user_router, prefix="/auth/me", tags=["Auth"])
api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(data_controls.org_router, prefix="/organizations/me", tags=["Organization: security & data"])
api_router.include_router(organizations.router, prefix="/organizations", tags=["Organizations"])
api_router.include_router(sso.config_router, prefix="/sso", tags=["Organization: SSO"])
api_router.include_router(api_keys.router, prefix="/api-keys", tags=["Organization: API keys"])
api_router.include_router(audit_log.router, prefix="/audit", tags=["Organization: audit log"])
api_router.include_router(jobs_admin.router, prefix="/jobs", tags=["Organization: deliveries"])
api_router.include_router(status.router, prefix="/status", tags=["Operations"])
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
api_router.include_router(bitbucket.router, prefix="/bitbucket", tags=["Bitbucket"])
api_router.include_router(azure_devops.router, prefix="/azure-devops", tags=["Azure DevOps"])

# Public REST API, authenticated with organization API keys.
api_router.include_router(public_api.router, prefix="/public", tags=["Public API"])
