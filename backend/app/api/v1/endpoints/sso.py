"""Single sign-on with OpenID Connect (Okta, Microsoft Entra ID, Google Workspace,
OneLogin, JumpCloud, Auth0, Keycloak ...).

Flow: /auth/sso/discover (email domain -> org) -> /auth/sso/start (authorization
code + PKCE, state and nonce stored server-side) -> IdP -> /auth/sso/callback
(code exchange, ID token signature/issuer/audience/nonce checks, just-in-time
provisioning) -> frontend /auth/sso/complete with a 60-second one-time code ->
/auth/sso/exchange issues the session. Tokens never appear in a URL.
"""
import base64
import hashlib
import hmac
import logging
import secrets
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode, urlparse

import httpx
from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
import jwt
from jwt import PyJWTError as JWTError
from pydantic import BaseModel, Field, field_validator

from app.api.v1.endpoints.auth import get_current_user
from app.core import sessions
from app.core.config import settings
from app.core.crypto import decrypt_key, encrypt_key
from app.core.database import get_database
from app.core.permissions import INVITABLE_ROLES, can
from app.core.ratelimit import rate_limit
from app.models.user import User
from app.services import audit

logger = logging.getLogger(__name__)

auth_router = APIRouter()     # mounted at /auth/sso
config_router = APIRouter()   # mounted at /sso

STATE_TTL_MINUTES = 10
LOGIN_CODE_TTL_SECONDS = 60
_ALLOWED_ALGS = ["RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "PS256"]
_discovery_cache: Dict[str, Any] = {}
_jwks_cache: Dict[str, Any] = {}
_CACHE_SECONDS = 3600


def callback_url() -> str:
    return f"{settings.BASE_URL.rstrip('/')}{settings.API_V1_STR}/auth/sso/callback"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _validate_issuer(issuer: str) -> str:
    issuer = (issuer or "").strip().rstrip("/")
    parsed = urlparse(issuer)
    local = parsed.hostname in ("localhost", "127.0.0.1")
    if parsed.scheme != "https" and not (local and not settings.is_production):
        raise HTTPException(status_code=422, detail="The issuer URL must use https://")
    if not parsed.hostname:
        raise HTTPException(status_code=422, detail="Enter a valid issuer URL")
    return issuer


async def _discovery(issuer: str) -> Dict[str, Any]:
    cached = _discovery_cache.get(issuer)
    if cached and cached[0] > time.time():
        return cached[1]
    url = f"{issuer}/.well-known/openid-configuration"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(url)
        resp.raise_for_status()
        doc = resp.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Couldn't load the identity provider's configuration from {url}") from exc
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri", "issuer"):
        if not doc.get(key):
            raise HTTPException(status_code=502, detail=f"The identity provider's configuration is missing {key}")
    if doc["issuer"].rstrip("/") != issuer:
        raise HTTPException(status_code=502, detail="The identity provider reported a different issuer than configured")
    _discovery_cache[issuer] = (time.time() + _CACHE_SECONDS, doc)
    return doc


async def _jwks(uri: str, force: bool = False) -> Dict[str, Any]:
    cached = _jwks_cache.get(uri)
    if cached and cached[0] > time.time() and not force:
        return cached[1]
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(uri)
    resp.raise_for_status()
    keys = resp.json()
    _jwks_cache[uri] = (time.time() + _CACHE_SECONDS, keys)
    return keys


def clear_caches() -> None:
    _discovery_cache.clear()
    _jwks_cache.clear()


# ---------------------------------------------------------------------------
# Admin configuration
# ---------------------------------------------------------------------------

class SsoConfig(BaseModel):
    issuer: str = Field(min_length=8, max_length=500)
    client_id: str = Field(min_length=1, max_length=300)
    client_secret: Optional[str] = Field(default=None, max_length=1000)
    allowed_domains: List[str] = Field(min_length=1, max_length=20)
    enabled: bool = True
    enforced: bool = False
    default_role: str = "employee"
    auto_provision: bool = True

    @field_validator("allowed_domains")
    @classmethod
    def clean_domains(cls, values: List[str]) -> List[str]:
        out = []
        for value in values:
            domain = value.strip().lower().lstrip("@")
            if not domain or "." not in domain or "/" in domain or " " in domain:
                raise ValueError(f"'{value}' isn't a valid email domain")
            out.append(domain)
        return sorted(set(out))


def _require_admin(user: User) -> None:
    if not can(user.role, "org:manage"):
        raise HTTPException(status_code=403, detail="Only organization admins can manage single sign-on")


async def _org(db, org_id) -> Optional[Dict[str, Any]]:
    if not org_id:
        return None
    values: List[Any] = [str(org_id)] + ([ObjectId(str(org_id))] if ObjectId.is_valid(str(org_id)) else [])
    return await db["organizations"].find_one({"_id": {"$in": values}})


def _public_config(sso: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    sso = sso or {}
    return {
        "configured": bool(sso.get("issuer")),
        "enabled": bool(sso.get("enabled")),
        "enforced": bool(sso.get("enforced")),
        "issuer": sso.get("issuer"),
        "client_id": sso.get("client_id"),
        "has_client_secret": bool(sso.get("client_secret")),
        "allowed_domains": sso.get("allowed_domains") or [],
        "default_role": sso.get("default_role") or "employee",
        "auto_provision": sso.get("auto_provision", True),
        "callback_url": callback_url(),
        "updated_at": sso.get("updated_at"),
    }


@config_router.get("/config")
async def get_sso_config(current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    org = await _org(get_database(), current_user.current_org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return _public_config(org.get("sso"))


@config_router.put("/config")
async def save_sso_config(payload: SsoConfig, request: Request, current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    db = get_database()
    org = await _org(db, current_user.current_org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    if payload.default_role not in INVITABLE_ROLES or payload.default_role == "admin":
        raise HTTPException(status_code=422, detail="Default role must be manager, HR, employee or viewer")
    issuer = _validate_issuer(payload.issuer)
    await _discovery(issuer)  # fail now rather than at someone's first sign-in

    # Each domain can belong to one organization only.
    for domain in payload.allowed_domains:
        other = await db["organizations"].find_one({"sso.allowed_domains": domain, "sso.enabled": True})
        if other and str(other["_id"]) != str(org["_id"]):
            raise HTTPException(status_code=409, detail=f"{domain} is already used for SSO by another organization")

    existing = org.get("sso") or {}
    secret = encrypt_key(payload.client_secret.strip()) if payload.client_secret else existing.get("client_secret")
    sso = {
        "issuer": issuer,
        "client_id": payload.client_id.strip(),
        "client_secret": secret,
        "allowed_domains": payload.allowed_domains,
        "enabled": payload.enabled,
        "enforced": payload.enforced and payload.enabled,
        "default_role": payload.default_role,
        "auto_provision": payload.auto_provision,
        "updated_at": datetime.utcnow(),
        "updated_by": current_user.email,
    }
    await db["organizations"].update_one({"_id": org["_id"]}, {"$set": {"sso": sso}})
    await audit.record(db, org_id=str(org["_id"]), action="sso.configured", actor=current_user, request=request,
                       target_type="organization", target_id=str(org["_id"]),
                       metadata={"issuer": issuer, "domains": payload.allowed_domains, "enabled": sso["enabled"],
                                 "enforced": sso["enforced"], "secret_changed": bool(payload.client_secret)})
    return _public_config(sso)


@config_router.delete("/config")
async def delete_sso_config(request: Request, current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    db = get_database()
    org = await _org(db, current_user.current_org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    await db["organizations"].update_one({"_id": org["_id"]}, {"$unset": {"sso": ""}})
    await audit.record(db, org_id=str(org["_id"]), action="sso.removed", actor=current_user, request=request,
                       target_type="organization", target_id=str(org["_id"]))
    return {"status": "removed"}


# ---------------------------------------------------------------------------
# Sign-in flow
# ---------------------------------------------------------------------------

async def _org_for_email(db, email: str) -> Optional[Dict[str, Any]]:
    domain = (email or "").rsplit("@", 1)[-1].strip().lower()
    if not domain or "@" not in email:
        return None
    return await db["organizations"].find_one({"sso.allowed_domains": domain, "sso.enabled": True})


@auth_router.get("/discover", dependencies=[Depends(rate_limit("sso-discover", 30, 60))])
async def discover(email: str = Query(..., min_length=3, max_length=320)):
    org = await _org_for_email(get_database(), email)
    if not org:
        return {"sso": False}
    return {"sso": True, "organization_name": org.get("name"), "enforced": bool(org["sso"].get("enforced")),
            "login_url": f"{settings.BASE_URL.rstrip('/')}{settings.API_V1_STR}/auth/sso/start?{urlencode({'org': str(org['_id'])})}"}


def _safe_next(value: Optional[str]) -> Optional[str]:
    return value if value and value.startswith("/") and not value.startswith("//") else None


@auth_router.get("/start", dependencies=[Depends(rate_limit("sso-start", 30, 60))])
async def start(org: str, next: Optional[str] = None):
    db = get_database()
    record = await _org(db, org)
    sso = (record or {}).get("sso") or {}
    if not record or not sso.get("enabled"):
        raise HTTPException(status_code=404, detail="Single sign-on isn't enabled for this organization")
    doc = await _discovery(sso["issuer"])
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    await db["sso_states"].insert_one({
        "_id": _hash(state), "org_id": str(record["_id"]), "nonce": nonce, "code_verifier": verifier,
        "next": _safe_next(next), "created_at": datetime.utcnow(),
        "expires_at": datetime.utcnow() + timedelta(minutes=STATE_TTL_MINUTES),
    })
    params = {
        "response_type": "code", "client_id": sso["client_id"], "redirect_uri": callback_url(),
        "scope": "openid email profile", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
    }
    return RedirectResponse(f"{doc['authorization_endpoint']}?{urlencode(params)}", status_code=302)


def _frontend_error(message: str) -> RedirectResponse:
    return RedirectResponse(f"{settings.FRONTEND_URL.rstrip('/')}/auth/sso/complete?{urlencode({'error': message})}",
                            status_code=302)


_AT_HASH = {"256": hashlib.sha256, "384": hashlib.sha384, "512": hashlib.sha512}


def _signing_key(id_token: str, jwks: Dict[str, Any]):
    header = jwt.get_unverified_header(id_token)
    if header.get("alg") not in _ALLOWED_ALGS:
        raise JWTError(f"Unsupported ID token algorithm {header.get('alg')}")
    keys = jwt.PyJWKSet.from_dict(jwks)
    kid = header.get("kid")
    if kid:
        for key in keys.keys:
            if key.key_id == kid:
                return key.key, header["alg"]
        raise JWTError("No matching signing key")
    if len(keys.keys) == 1:
        return keys.keys[0].key, header["alg"]
    raise JWTError("ID token has no key id and the provider publishes several keys")


def _check_at_hash(claims: Dict[str, Any], access_token: Optional[str], alg: str) -> None:
    """OIDC Core 3.1.3.6: at_hash is the left half of the access token's hash."""
    if not access_token or "at_hash" not in claims:
        return
    digest = _AT_HASH.get(alg[-3:], hashlib.sha256)(access_token.encode("ascii")).digest()
    expected = base64.urlsafe_b64encode(digest[: len(digest) // 2]).decode().rstrip("=")
    if not hmac.compare_digest(expected, claims["at_hash"]):
        raise JWTError("at_hash mismatch")


async def _verify_id_token(id_token: str, sso: Dict[str, Any], doc: Dict[str, Any], nonce: str,
                           access_token: Optional[str]) -> Dict[str, Any]:
    async def decode(force: bool) -> Dict[str, Any]:
        key, alg = _signing_key(id_token, await _jwks(doc["jwks_uri"], force=force))
        claims = jwt.decode(id_token, key, algorithms=[alg], audience=sso["client_id"], issuer=doc["issuer"],
                            options={"require": ["exp", "iat", "iss", "aud", "sub"]})
        _check_at_hash(claims, access_token, alg)
        return claims
    try:
        claims = await decode(force=False)
    except JWTError:
        # The IdP may have rotated its signing key since we cached the JWKS.
        claims = await decode(force=True)
    if not nonce or not hmac.compare_digest(str(claims.get("nonce") or ""), nonce):
        raise JWTError("nonce mismatch")
    return claims


@auth_router.get("/callback")
async def callback(request: Request, code: Optional[str] = None, state: Optional[str] = None,
                   error: Optional[str] = None, error_description: Optional[str] = None):
    if error:
        return _frontend_error(error_description or error)
    if not code or not state:
        return _frontend_error("The identity provider didn't return a sign-in code")
    db = get_database()
    pending = await db["sso_states"].find_one({"_id": _hash(state)})
    if pending:
        await db["sso_states"].delete_one({"_id": pending["_id"]})  # single use
    if not pending or pending["expires_at"] < datetime.utcnow():
        return _frontend_error("This sign-in attempt expired. Try again.")
    org = await _org(db, pending["org_id"])
    sso = (org or {}).get("sso") or {}
    if not org or not sso.get("enabled"):
        return _frontend_error("Single sign-on is no longer enabled for this organization")

    try:
        doc = await _discovery(sso["issuer"])
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": callback_url(),
                "client_id": sso["client_id"], "code_verifier": pending["code_verifier"]}
        secret = decrypt_key(sso.get("client_secret") or "")
        if secret:
            form["client_secret"] = secret
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(doc["token_endpoint"], data=form, headers={"Accept": "application/json"})
        if resp.status_code >= 400:
            logger.warning("SSO token exchange failed", extra={"status": resp.status_code, "org_id": str(org["_id"])})
            return _frontend_error("The identity provider rejected the sign-in. Check the client ID and secret.")
        tokens = resp.json()
        claims = await _verify_id_token(tokens.get("id_token", ""), sso, doc, pending["nonce"], tokens.get("access_token"))
    except (JWTError, httpx.HTTPError, ValueError, KeyError) as exc:
        logger.warning("SSO ID token rejected: %s", exc)
        await audit.record(db, org_id=str(org["_id"]), action="auth.sso_failed", request=request, outcome="failure",
                           metadata={"reason": type(exc).__name__})
        return _frontend_error("We couldn't verify the identity provider's response")

    email = (claims.get("email") or "").strip().lower()
    if not email or claims.get("email_verified") is False:
        return _frontend_error("Your identity provider didn't share a verified email address")
    if email.rsplit("@", 1)[-1] not in (sso.get("allowed_domains") or []):
        return _frontend_error("Your email domain isn't allowed to sign in to this organization")

    user = await db["users"].find_one({"email": email})
    org_id = str(org["_id"])
    if user and user.get("current_org_id") and str(user["current_org_id"]) != org_id:
        return _frontend_error("This account belongs to a different NovaScan organization")
    if user and user.get("is_active") is False:
        return _frontend_error("This account has been deactivated")
    if not user:
        if not sso.get("auto_provision", True):
            return _frontend_error("Ask an admin to invite you before signing in")
        user = {"_id": str(ObjectId()), "email": email, "full_name": claims.get("name"), "role": None,
                "is_active": True, "created_at": datetime.utcnow(), "sso_subject": claims.get("sub")}
        await db["users"].insert_one(user)
    if not user.get("current_org_id"):
        role = sso.get("default_role") or "employee"
        from app.api.v1.endpoints.organizations import _set_membership
        await _set_membership(db, org, str(user["_id"]), role)
        await db["users"].update_one({"_id": user["_id"]}, {"$set": {"current_org_id": org_id, "role": role,
                                                                     "sso_subject": claims.get("sub")}})
        await audit.record(db, org_id=org_id, action="member.provisioned_sso", actor=user, request=request,
                           target_type="user", target_id=str(user["_id"]), metadata={"role": role})

    login_code = secrets.token_urlsafe(32)
    await db["sso_login_codes"].insert_one({
        "_id": _hash(login_code), "user_id": str(user["_id"]), "org_id": org_id,
        "expires_at": datetime.utcnow() + timedelta(seconds=LOGIN_CODE_TTL_SECONDS),
    })
    params = {"code": login_code}
    if pending.get("next"):
        params["next"] = pending["next"]
    return RedirectResponse(f"{settings.FRONTEND_URL.rstrip('/')}/auth/sso/complete?{urlencode(params)}", status_code=302)


class ExchangeRequest(BaseModel):
    code: str = Field(min_length=20, max_length=200)


@auth_router.post("/exchange", dependencies=[Depends(rate_limit("sso-exchange", 30, 60))])
async def exchange(payload: ExchangeRequest, request: Request, response: Response):
    db = get_database()
    record = await db["sso_login_codes"].find_one({"_id": _hash(payload.code)})
    if record:
        await db["sso_login_codes"].delete_one({"_id": record["_id"]})
    if not record or record["expires_at"] < datetime.utcnow():
        raise HTTPException(status_code=401, detail="This sign-in link expired. Try again.")
    user = await db["users"].find_one({"_id": record["user_id"]})
    if not user:
        raise HTTPException(status_code=401, detail="Sign in again")
    body = await sessions.issue(db, user, request, response, "sso")
    await db["users"].update_one({"_id": user["_id"]}, {"$set": {"last_login_at": datetime.utcnow()}})
    await audit.record(db, org_id=record["org_id"], action="auth.login", actor=user, request=request,
                       metadata={"method": "sso"})
    return body
