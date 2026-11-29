"""MongoDB indexes, created idempotently at startup and by scripts/migrate.py.

Each entry is (collection, keys, options). A failure on one index (for
example a unique index over existing duplicates) is logged and skipped, so a
data problem never stops the API from starting.
"""
import logging
from typing import Any, Dict, List, Tuple

from pymongo import ASCENDING as ASC
from pymongo import DESCENDING as DESC

logger = logging.getLogger(__name__)

DAY = 86400

INDEXES: List[Tuple[str, List[Tuple[str, int]], Dict[str, Any]]] = [
    # identity
    ("users", [("email", ASC)], {"unique": True, "name": "email_unique"}),
    ("users", [("current_org_id", ASC), ("role", ASC)], {}),
    ("users", [("password_reset_token_hash", ASC)], {"sparse": True}),
    ("sessions", [("user_id", ASC), ("revoked_at", ASC)], {}),
    ("sessions", [("expires_at", ASC)], {}),
    ("organizations", [("sso.allowed_domains", ASC)], {"sparse": True}),
    ("organizations", [("owner_id", ASC)], {}),
    ("org_invites", [("token_hash", ASC)], {"unique": True}),
    ("org_invites", [("org_id", ASC), ("email", ASC)], {}),
    ("api_keys", [("prefix", ASC)], {"unique": True}),
    ("api_keys", [("org_id", ASC), ("revoked_at", ASC)], {}),
    ("sso_states", [("expires_at", ASC)], {"expireAfterSeconds": 0}),
    ("sso_login_codes", [("expires_at", ASC)], {"expireAfterSeconds": 0}),
    # product data
    ("projects", [("organization_id", ASC)], {}),
    ("projects", [("repo_owner", ASC), ("repo_name", ASC)], {}),
    ("projects", [("employee_ids", ASC)], {}),
    ("scans", [("org_id", ASC), ("timestamp", DESC)], {}),
    ("scans", [("project_id", ASC), ("timestamp", DESC)], {}),
    ("scans", [("org_id", ASC), ("feedback.verdict", ASC)], {"sparse": True}),
    ("scans", [("repo", ASC), ("pr_id", ASC), ("timestamp", DESC)], {}),
    ("oauth_connections", [("org_id", ASC), ("project_id", ASC), ("provider", ASC)], {}),
    ("oauth_connections", [("provider", ASC), ("installation_id", ASC), ("repository_id", ASC)], {"sparse": True}),
    ("oauth_connections", [("provider", ASC), ("project_id", ASC)], {}),
    ("teams", [("organization_id", ASC)], {}),
    ("standups", [("team_id", ASC), ("date", DESC)], {}),
    ("standups", [("organization_id", ASC)], {}),
    ("standups", [("project_id", ASC), ("date", DESC)], {}),
    ("standup_tasks", [("team_id", ASC), ("updated_at", DESC)], {}),
    ("calendar_events", [("team_id", ASC), ("organization_id", ASC), ("start_time", ASC)], {}),
    ("events", [("org_id", ASC), ("timestamp", DESC)], {}),
    ("raw_events", [("org_id", ASC)], {}),
    ("notifications", [("user_id", ASC), ("created_at", DESC)], {}),
    ("calibration_models", [("org_id", ASC)], {"unique": True}),
    # operations
    ("audit_logs", [("org_id", ASC), ("_id", DESC)], {}),
    ("audit_logs", [("org_id", ASC), ("action", ASC), ("_id", DESC)], {}),
    ("audit_logs", [("actor_id", ASC)], {}),
    ("jobs", [("status", ASC), ("run_at", ASC)], {}),
    ("jobs", [("idempotency_key", ASC)], {"unique": True, "sparse": True}),
    ("jobs", [("org_id", ASC), ("created_at", DESC)], {}),
    # Finished jobs are kept 30 days for the Deliveries view, then dropped.
    ("jobs", [("finished_at", ASC)], {"expireAfterSeconds": 30 * DAY}),
]


async def ensure_indexes(db) -> Dict[str, int]:
    created = failed = 0
    for collection, keys, options in INDEXES:
        try:
            await db[collection].create_index(keys, background=True, **options)
            created += 1
        except Exception as exc:  # duplicates under a unique index, option conflicts, permissions
            failed += 1
            logger.warning("Could not create index on %s %s: %s", collection, keys, exc)
    logger.info("Indexes ensured", extra={"indexes_ok": created, "indexes_failed": failed})
    return {"ok": created, "failed": failed}
