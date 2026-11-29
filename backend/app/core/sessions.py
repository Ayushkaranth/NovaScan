"""Server-side sessions: short-lived access JWTs plus rotating refresh tokens.

* The access token (``typ=access``) carries the session id (``sid``). Every
  request checks that the session still exists and is not revoked, so logout,
  "sign out everywhere" and removing a member take effect immediately.
* The refresh token lives in an httpOnly cookie as ``<sid>.<secret>``. Only a
  SHA-256 of the secret is stored. Each refresh rotates the secret. Presenting
  an old secret after a short grace period (concurrent tabs) is treated as
  token theft and revokes the session.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple

from fastapi import HTTPException, Request, Response
import jwt
from jwt import PyJWTError as JWTError

from app.core.config import settings
from app.core.request_context import client_ip, user_agent

ALGORITHM = "HS256"
REFRESH_REUSE_GRACE_SECONDS = 30
MFA_TOKEN_MINUTES = 5


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.utcnow()


def encode(claims: Dict[str, Any], minutes: float) -> str:
    now = _now()
    payload = dict(claims)
    payload.update({"iat": now, "exp": now + timedelta(minutes=minutes)})
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode(token: str, expected_type: str) -> Dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise HTTPException(status_code=401, detail="Could not validate credentials",
                            headers={"WWW-Authenticate": "Bearer"})
    if payload.get("typ") != expected_type:
        raise HTTPException(status_code=401, detail="Could not validate credentials",
                            headers={"WWW-Authenticate": "Bearer"})
    return payload


def access_token_for(user: Dict[str, Any], sid: str) -> str:
    return encode({
        "sub": user["email"],
        "uid": str(user["_id"]),
        "role": user.get("role") or "pending",
        "org": str(user["current_org_id"]) if user.get("current_org_id") else None,
        "sid": sid,
        "typ": "access",
    }, settings.ACCESS_TOKEN_EXPIRE_MINUTES)


def mfa_token_for(user: Dict[str, Any], method: str) -> str:
    return encode({"sub": user["email"], "uid": str(user["_id"]), "typ": "mfa", "method": method,
                   "jti": secrets.token_hex(8)}, MFA_TOKEN_MINUTES)


def set_refresh_cookie(response: Response, value: str) -> None:
    response.set_cookie(
        settings.REFRESH_COOKIE_NAME,
        value,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=(settings.COOKIE_SAMESITE or "lax").lower(),
        domain=settings.COOKIE_DOMAIN or None,
        path=f"{settings.API_V1_STR}/auth",
    )


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(settings.REFRESH_COOKIE_NAME, path=f"{settings.API_V1_STR}/auth",
                           domain=settings.COOKIE_DOMAIN or None,
                           secure=settings.cookie_secure, httponly=True,
                           samesite=(settings.COOKIE_SAMESITE or "lax").lower())


async def create_session(db, user: Dict[str, Any], request: Optional[Request], method: str,
                         mfa_setup_required: bool = False) -> Tuple[str, str]:
    """Create a session row. Returns (session id, refresh cookie value)."""
    sid = secrets.token_urlsafe(18)
    refresh_secret = secrets.token_urlsafe(32)
    now = _now()
    await db["sessions"].insert_one({
        "_id": sid,
        "user_id": str(user["_id"]),
        "email": user["email"],
        "org_id": str(user["current_org_id"]) if user.get("current_org_id") else None,
        "auth_method": method,
        "refresh_hash": _hash(refresh_secret),
        "previous_refresh_hash": None,
        "rotated_at": None,
        "mfa_setup_required": mfa_setup_required,
        "created_at": now,
        "last_used_at": now,
        "expires_at": now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        "revoked_at": None,
        "ip": client_ip(request),
        "user_agent": user_agent(request),
    })
    return sid, f"{sid}.{refresh_secret}"


async def issue(db, user: Dict[str, Any], request: Optional[Request], response: Optional[Response],
                method: str, mfa_setup_required: bool = False, **extra) -> Dict[str, Any]:
    """Create a session, set the refresh cookie and return the login response body."""
    sid, cookie = await create_session(db, user, request, method, mfa_setup_required)
    if response is not None:
        set_refresh_cookie(response, cookie)
    body = {
        "access_token": access_token_for(user, sid),
        "token_type": "bearer",
        "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "is_new_user": not user.get("role"),
        "role": user.get("role"),
        "mfa_setup_required": mfa_setup_required,
    }
    body.update(extra)
    return body


async def get_active_session(db, sid: Optional[str]) -> Optional[Dict[str, Any]]:
    if not sid:
        return None
    session = await db["sessions"].find_one({"_id": sid})
    if not session or session.get("revoked_at"):
        return None
    now = _now()
    if session.get("expires_at") and session["expires_at"] < now:
        return None
    idle = timedelta(days=settings.SESSION_IDLE_TIMEOUT_DAYS)
    if session.get("last_used_at") and session["last_used_at"] + idle < now:
        return None
    return session


async def rotate(db, cookie_value: Optional[str], request: Optional[Request],
                 response: Response) -> Dict[str, Any]:
    """Exchange a refresh cookie for a new access token and a rotated cookie."""
    unauthorized = HTTPException(status_code=401, detail="Session expired. Sign in again.")
    if not cookie_value or "." not in cookie_value:
        raise unauthorized
    sid, secret = cookie_value.split(".", 1)
    session = await get_active_session(db, sid)
    if not session:
        clear_refresh_cookie(response)
        raise unauthorized

    presented = _hash(secret)
    now = _now()
    if not hmac.compare_digest(presented, session.get("refresh_hash") or ""):
        recent = session.get("rotated_at") and (now - session["rotated_at"]).total_seconds() <= REFRESH_REUSE_GRACE_SECONDS
        if recent and hmac.compare_digest(presented, session.get("previous_refresh_hash") or ""):
            # A second tab refreshed with the cookie we just replaced. Issue an
            # access token without rotating again; the browser already has the new cookie.
            user = await _session_user(db, session)
            return {"access_token": access_token_for(user, sid), "token_type": "bearer",
                    "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, "role": user.get("role"),
                    "mfa_setup_required": bool(session.get("mfa_setup_required"))}
        await revoke(db, sid, "refresh_token_reuse")
        clear_refresh_cookie(response)
        raise HTTPException(status_code=401, detail="This session was ended for your security. Sign in again.")

    user = await _session_user(db, session)
    new_secret = secrets.token_urlsafe(32)
    await db["sessions"].update_one({"_id": sid}, {"$set": {
        "refresh_hash": _hash(new_secret),
        "previous_refresh_hash": presented,
        "rotated_at": now,
        "last_used_at": now,
        "ip": client_ip(request),
        "user_agent": user_agent(request),
    }})
    set_refresh_cookie(response, f"{sid}.{new_secret}")
    return {"access_token": access_token_for(user, sid), "token_type": "bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, "role": user.get("role"),
            "mfa_setup_required": bool(session.get("mfa_setup_required"))}


async def _session_user(db, session: Dict[str, Any]) -> Dict[str, Any]:
    user = await db["users"].find_one({"email": session["email"]})
    if not user or user.get("is_active") is False:
        await revoke(db, session["_id"], "user_inactive")
        raise HTTPException(status_code=401, detail="Session expired. Sign in again.")
    return user


async def touch(db, session: Dict[str, Any]) -> None:
    """Record activity at most once a minute to keep writes cheap."""
    last = session.get("last_used_at")
    now = _now()
    if not last or (now - last).total_seconds() > 60:
        await db["sessions"].update_one({"_id": session["_id"]}, {"$set": {"last_used_at": now}})


async def revoke(db, sid: str, reason: str = "logout") -> None:
    await db["sessions"].update_one({"_id": sid, "revoked_at": None},
                                    {"$set": {"revoked_at": _now(), "revoked_reason": reason}})


async def revoke_all(db, user_id: str, reason: str, except_sid: Optional[str] = None) -> int:
    sessions = await db["sessions"].find({"user_id": str(user_id), "revoked_at": None}).to_list(length=1000)
    count = 0
    for session in sessions:
        if session["_id"] != except_sid:
            await revoke(db, session["_id"], reason)
            count += 1
    return count


def public_view(session: Dict[str, Any], current_sid: Optional[str]) -> Dict[str, Any]:
    return {
        "id": session["_id"],
        "current": session["_id"] == current_sid,
        "auth_method": session.get("auth_method"),
        "created_at": session.get("created_at"),
        "last_used_at": session.get("last_used_at"),
        "ip": session.get("ip"),
        "user_agent": session.get("user_agent"),
    }
