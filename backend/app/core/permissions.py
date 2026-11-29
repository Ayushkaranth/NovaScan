"""Role-based permissions.

Roles (one per user, within their organization):
  admin    – full control of the organization. The org's ``owner_id`` is an
             admin who additionally can delete the org and transfer ownership.
  hr       – people management (members, invites, teams) and audit log.
  manager  – manages the projects they own.
  employee – works in assigned projects.
  viewer   – read-only access; any write is rejected centrally.
"""
from typing import Dict, FrozenSet

from fastapi import Depends, HTTPException

ROLES = ("admin", "hr", "manager", "employee", "viewer")
INVITABLE_ROLES = ROLES

PERMISSIONS: Dict[str, FrozenSet[str]] = {
    "org:manage": frozenset({"admin"}),            # org profile, SSO, MFA policy, retention, policies
    "org:export": frozenset({"admin"}),
    "members:manage": frozenset({"admin", "hr"}),
    "audit:read": frozenset({"admin", "hr"}),
    "api_keys:manage": frozenset({"admin"}),
    "jobs:manage": frozenset({"admin"}),
    "projects:create": frozenset({"admin", "manager"}),
}


def can(role: str, permission: str) -> bool:
    return (role or "") in PERMISSIONS.get(permission, frozenset())


def is_owner(user, org) -> bool:
    return bool(org) and str(org.get("owner_id")) == str(getattr(user, "id", None) or user.get("_id"))


def require_permission(permission: str):
    """FastAPI dependency that returns the current user if they hold ``permission``."""
    from app.api.v1.endpoints.auth import get_current_user  # avoid an import cycle

    async def checker(current_user=Depends(get_current_user)):
        if not can(current_user.role, permission):
            raise HTTPException(status_code=403, detail="You don't have permission to do this")
        return current_user
    return checker
