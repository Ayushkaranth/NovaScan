"""Authentication: password, Google and SSO sign-in, sessions, MFA and profile."""
import base64
import binascii
import hashlib
import logging
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from bson import ObjectId
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from pydantic import BaseModel, Field, field_validator

from app.core import ratelimit, security, sessions, totp
from app.core.config import settings
from app.core.crypto import decrypt_key, encrypt_key
from app.core.database import get_database
from app.core.ratelimit import rate_limit
from app.core.request_context import org_id_var
from app.models.user import User, UserCreate
from app.services import audit
from app.services.delivery.email_service import send_password_reset_email

router = APIRouter()
logger = logging.getLogger(__name__)

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
AUTH_PREFIX = f"{settings.API_V1_STR}/auth/"


def _password_rules(value: str) -> str:
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters")
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Password must be no more than 72 UTF-8 bytes")
    return value


class ProfileUpdate(BaseModel):
    full_name: str = Field(min_length=1, max_length=80)
    profile_image: Optional[str] = Field(default=None, max_length=1_400_000)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be empty")
        return value

    @field_validator("profile_image")
    @classmethod
    def validate_profile_image(cls, value: Optional[str]) -> Optional[str]:
        if value in (None, ""):
            return value
        header, separator, encoded = value.partition(",")
        allowed = {"data:image/png;base64", "data:image/jpeg;base64", "data:image/webp;base64"}
        if not separator or header not in allowed:
            raise ValueError("Use a PNG, JPEG, or WebP image")
        try:
            image_data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("The uploaded image is invalid")
        if not image_data or len(image_data) > 1024 * 1024:
            raise ValueError("Profile images must be 1 MB or smaller")
        return value


class PasswordChangeRequest(BaseModel):
    current_password: Optional[str] = Field(default=None, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def bcrypt_password_limit(cls, value: str) -> str:
        return _password_rules(value)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=256)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def bcrypt_password_limit(cls, value: str) -> str:
        return _password_rules(value)


class EmailLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class MfaCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class MfaVerifyRequest(BaseModel):
    mfa_token: str = Field(min_length=20, max_length=2000)
    code: str = Field(min_length=6, max_length=32)


oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login")


# ---------------------------------------------------------------------------
# Current user
# ---------------------------------------------------------------------------

def _forbidden(code: str, detail: str) -> HTTPException:
    return HTTPException(status_code=403, detail={"code": code, "message": detail})


async def get_current_user(request: Request, token: str = Depends(oauth2_scheme)) -> User:
    payload = sessions.decode(token, "access")
    db = get_database()
    session = await sessions.get_active_session(db, payload.get("sid"))
    if not session:
        raise HTTPException(status_code=401, detail="Session expired. Sign in again.",
                            headers={"WWW-Authenticate": "Bearer"})
    user = await db["users"].find_one({"email": payload.get("sub")})
    if user is None or user.get("is_active") is False or str(user["_id"]) != session.get("user_id"):
        raise HTTPException(status_code=401, detail="Could not validate credentials",
                            headers={"WWW-Authenticate": "Bearer"})

    path = request.url.path
    if session.get("mfa_setup_required") and not user.get("mfa_enabled") and not path.startswith(AUTH_PREFIX):
        raise _forbidden("mfa_setup_required", "Your organization requires two-factor authentication. Set it up to continue.")
    if user.get("role") == "viewer" and request.method not in SAFE_METHODS and not path.startswith(AUTH_PREFIX):
        raise _forbidden("read_only", "Viewers have read-only access")

    await sessions.touch(db, session)
    user["_id"] = str(user["_id"])
    if user.get("current_org_id"):
        org_id_var.set(str(user["current_org_id"]))
    return User(**user, session_id=session["_id"], auth_method=session.get("auth_method"))


def check_role(required_role: str):
    async def role_checker(current_user: User = Depends(get_current_user)):
        # HR has historically passed every role check (people operations).
        if current_user.role == "hr":
            return current_user
        if current_user.role != required_role:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not enough permissions")
        return current_user
    return role_checker


# ---------------------------------------------------------------------------
# Login policy shared by every sign-in method
# ---------------------------------------------------------------------------

async def _org_for(db, user: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    org_id = user.get("current_org_id")
    if not org_id:
        return None
    values: List[Any] = [str(org_id)]
    if ObjectId.is_valid(str(org_id)):
        values.append(ObjectId(str(org_id)))
    return await db["organizations"].find_one({"_id": {"$in": values}})


async def _login_policy(db, user: Dict[str, Any], method: str) -> Dict[str, Any]:
    """Apply org policy (SSO enforcement, required MFA). Returns session flags."""
    if user.get("is_active") is False:
        raise HTTPException(status_code=403, detail="This account has been deactivated")
    org = await _org_for(db, user)
    sso = (org or {}).get("sso") or {}
    owner = org and str(org.get("owner_id")) == str(user["_id"])
    if sso.get("enabled") and sso.get("enforced") and method != "sso" and not owner:
        raise _forbidden("sso_required", f"{org.get('name', 'Your organization')} requires single sign-on. "
                                         "Use “Sign in with SSO”.")
    mfa_setup_required = bool(org and org.get("require_mfa") and method == "password" and not user.get("mfa_enabled"))
    return {"org": org, "mfa_setup_required": mfa_setup_required}


async def complete_login(db, user: Dict[str, Any], method: str, request: Request,
                         response: Response, **extra) -> Dict[str, Any]:
    """Finish a primary sign-in: MFA challenge or a new session."""
    policy = await _login_policy(db, user, method)
    org_id = str(user["current_org_id"]) if user.get("current_org_id") else None
    if user.get("mfa_enabled") and method != "sso":
        return {"mfa_required": True, "mfa_token": sessions.mfa_token_for(user, method)}
    body = await sessions.issue(db, user, request, response, method,
                                mfa_setup_required=policy["mfa_setup_required"], **extra)
    await db["users"].update_one({"_id": user["_id"]}, {"$set": {"last_login_at": datetime.utcnow()}})
    await audit.record(db, org_id=org_id, action="auth.login", actor=user, request=request,
                       metadata={"method": method})
    return body


async def _find_user_by_email(db, email: str) -> Optional[Dict[str, Any]]:
    email = (email or "").strip()
    user = await db["users"].find_one({"email": email})
    if not user and email.lower() != email:
        user = await db["users"].find_one({"email": email.lower()})
    return user


# ---------------------------------------------------------------------------
# Sign-in
# ---------------------------------------------------------------------------

@router.post("/login", dependencies=[Depends(rate_limit("login", 20, 60))])
async def login_email(payload: EmailLoginRequest, request: Request, response: Response):
    db = get_database()
    email_key = f"loginfail:{payload.email.strip().lower()}"
    window = settings.LOGIN_LOCKOUT_MINUTES * 60
    if await ratelimit.peek(email_key, window) >= settings.LOGIN_MAX_FAILURES:
        raise ratelimit.RateLimited(window, "Too many failed sign-in attempts. Try again in a few minutes.")

    user = await _find_user_by_email(db, payload.email)
    if user and not user.get("hashed_password"):
        raise HTTPException(status_code=400, detail="This account uses Google or SSO sign-in")
    if not user or not security.verify_password(payload.password, user["hashed_password"]):
        await ratelimit.hit(email_key, settings.LOGIN_MAX_FAILURES * 10, window)
        if user:
            await audit.record(db, org_id=user.get("current_org_id"), action="auth.login_failed", actor=user,
                               request=request, outcome="failure", metadata={"method": "password"})
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    await ratelimit.clear(email_key, window)
    return await complete_login(db, user, "password", request, response)


@router.post("/google-login", dependencies=[Depends(rate_limit("login", 20, 60))])
async def google_login(request: Request, response: Response, payload: dict = Body(...)):
    token = payload.get("token")
    if not token:
        raise HTTPException(status_code=400, detail="Token is missing")
    try:
        idinfo = id_token.verify_oauth2_token(token, google_requests.Request(), settings.GOOGLE_CLIENT_ID)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid Google token")
    if not idinfo.get("email_verified", False):
        raise HTTPException(status_code=401, detail="Your Google email address is not verified")

    email = idinfo["email"].lower()
    db = get_database()
    user = await _find_user_by_email(db, email)
    if not user:
        user = {
            "_id": str(ObjectId()),
            "email": email,
            "full_name": idinfo.get("name"),
            "picture": idinfo.get("picture"),
            "role": None,
            "is_active": True,
            "created_at": datetime.utcnow(),
        }
        await db["users"].insert_one(user)
    return await complete_login(db, user, "google", request, response)


@router.post("/register", dependencies=[Depends(rate_limit("register", 10, 3600))])
async def register_email(user_in: UserCreate, request: Request, response: Response):
    _password_rules(user_in.password)
    db = get_database()
    email = user_in.email.strip().lower()
    if await _find_user_by_email(db, email):
        raise HTTPException(status_code=400, detail="An account with this email already exists.")
    user = {
        "_id": str(ObjectId()),
        "email": email,
        "full_name": user_in.full_name,
        "hashed_password": security.get_password_hash(user_in.password),
        "role": None,
        "is_active": True,
        "created_at": datetime.utcnow(),
    }
    await db["users"].insert_one(user)
    return await sessions.issue(db, user, request, response, "password")


@router.post("/dev-login")
async def dev_login(request: Request, response: Response, payload: dict = Body(...)):
    """Local development only: sign in by email. Requires ENABLE_DEV_LOGIN=true outside production."""
    if settings.is_production or not settings.ENABLE_DEV_LOGIN:
        raise HTTPException(status_code=404, detail="Not found")
    email = payload.get("email")
    db = get_database()
    user = await _find_user_by_email(db, email or "")
    if not user:
        raise HTTPException(status_code=404, detail="No user found with that email")
    return await sessions.issue(db, user, request, response, "dev", email=user["email"])


# ---------------------------------------------------------------------------
# MFA (TOTP)
# ---------------------------------------------------------------------------

@router.post("/mfa/verify", dependencies=[Depends(rate_limit("mfa", 30, 300))])
async def mfa_verify(payload: MfaVerifyRequest, request: Request, response: Response):
    claims = sessions.decode(payload.mfa_token, "mfa")
    await ratelimit.enforce(f"mfa-token:{claims.get('jti')}", 5, 300,
                            "Too many incorrect codes. Sign in again.")
    db = get_database()
    user = await db["users"].find_one({"email": claims["sub"]})
    if not user or not user.get("mfa_enabled"):
        raise HTTPException(status_code=401, detail="Sign in again")
    if not await _check_second_factor(db, user, payload.code):
        await audit.record(db, org_id=user.get("current_org_id"), action="auth.mfa_failed", actor=user,
                           request=request, outcome="failure")
        raise HTTPException(status_code=401, detail="That code isn't valid")
    policy = await _login_policy(db, user, claims.get("method", "password"))
    body = await sessions.issue(db, user, request, response, claims.get("method", "password"),
                                mfa_setup_required=policy["mfa_setup_required"])
    await db["users"].update_one({"_id": user["_id"]}, {"$set": {"last_login_at": datetime.utcnow()}})
    await audit.record(db, org_id=user.get("current_org_id"), action="auth.login", actor=user, request=request,
                       metadata={"method": claims.get("method"), "mfa": True})
    return body


async def _check_second_factor(db, user: Dict[str, Any], code: str) -> bool:
    """Accept a TOTP code (no replay) or consume a recovery code."""
    secret = decrypt_key(user.get("mfa_secret") or "")
    if secret:
        counter = totp.verify(secret, code, last_counter=user.get("mfa_last_counter"))
        if counter is not None:
            await db["users"].update_one({"_id": user["_id"]}, {"$set": {"mfa_last_counter": counter}})
            return True
    matched = totp.match_recovery_code(code, user.get("mfa_recovery_hashes") or [])
    if matched:
        remaining = [h for h in user.get("mfa_recovery_hashes") or [] if h != matched]
        await db["users"].update_one({"_id": user["_id"]}, {"$set": {"mfa_recovery_hashes": remaining}})
        return True
    return False


@router.get("/mfa/status")
async def mfa_status(current_user: User = Depends(get_current_user)):
    db = get_database()
    user = await db["users"].find_one({"email": current_user.email})
    org = await _org_for(db, user)
    return {
        "enabled": bool(user.get("mfa_enabled")),
        "recovery_codes_remaining": len(user.get("mfa_recovery_hashes") or []),
        "required_by_org": bool(org and org.get("require_mfa")),
        "enabled_at": user.get("mfa_enabled_at"),
    }


@router.post("/mfa/setup")
async def mfa_setup(current_user: User = Depends(get_current_user)):
    db = get_database()
    secret = totp.new_secret()
    await db["users"].update_one({"email": current_user.email},
                                 {"$set": {"mfa_pending_secret": encrypt_key(secret)}})
    return {"secret": secret, "otpauth_uri": totp.provisioning_uri(secret, current_user.email, settings.MFA_ISSUER)}


@router.post("/mfa/enable")
async def mfa_enable(payload: MfaCodeRequest, request: Request, current_user: User = Depends(get_current_user)):
    db = get_database()
    user = await db["users"].find_one({"email": current_user.email})
    pending = decrypt_key(user.get("mfa_pending_secret") or "")
    if not pending:
        raise HTTPException(status_code=400, detail="Start setup first")
    counter = totp.verify(pending, payload.code)
    if counter is None:
        raise HTTPException(status_code=400, detail="That code isn't valid. Check your authenticator app's clock.")
    codes, hashes = totp.new_recovery_codes()
    await db["users"].update_one({"_id": user["_id"]}, {
        "$set": {"mfa_enabled": True, "mfa_secret": encrypt_key(pending), "mfa_recovery_hashes": hashes,
                 "mfa_last_counter": counter, "mfa_enabled_at": datetime.utcnow()},
        "$unset": {"mfa_pending_secret": ""},
    })
    await db["sessions"].update_many({"user_id": str(user["_id"])}, {"$set": {"mfa_setup_required": False}})
    await audit.record(db, org_id=user.get("current_org_id"), action="auth.mfa_enabled", actor=user, request=request)
    return {"enabled": True, "recovery_codes": codes}


@router.post("/mfa/disable")
async def mfa_disable(payload: MfaCodeRequest, request: Request, current_user: User = Depends(get_current_user)):
    db = get_database()
    user = await db["users"].find_one({"email": current_user.email})
    org = await _org_for(db, user)
    if org and org.get("require_mfa"):
        raise HTTPException(status_code=400, detail="Your organization requires two-factor authentication")
    if not user.get("mfa_enabled") or not await _check_second_factor(db, user, payload.code):
        raise HTTPException(status_code=400, detail="That code isn't valid")
    await db["users"].update_one({"_id": user["_id"]}, {
        "$set": {"mfa_enabled": False},
        "$unset": {"mfa_secret": "", "mfa_recovery_hashes": "", "mfa_last_counter": "", "mfa_enabled_at": ""},
    })
    await audit.record(db, org_id=user.get("current_org_id"), action="auth.mfa_disabled", actor=user, request=request)
    return {"enabled": False}


@router.post("/mfa/recovery-codes")
async def mfa_regenerate_codes(payload: MfaCodeRequest, request: Request,
                               current_user: User = Depends(get_current_user)):
    db = get_database()
    user = await db["users"].find_one({"email": current_user.email})
    if not user.get("mfa_enabled") or not await _check_second_factor(db, user, payload.code):
        raise HTTPException(status_code=400, detail="That code isn't valid")
    codes, hashes = totp.new_recovery_codes()
    await db["users"].update_one({"_id": user["_id"]}, {"$set": {"mfa_recovery_hashes": hashes}})
    await audit.record(db, org_id=user.get("current_org_id"), action="auth.mfa_recovery_regenerated",
                       actor=user, request=request)
    return {"recovery_codes": codes}


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

@router.post("/refresh", dependencies=[Depends(rate_limit("refresh", 60, 60))])
async def refresh_session(request: Request, response: Response):
    db = get_database()
    return await sessions.rotate(db, request.cookies.get(settings.REFRESH_COOKIE_NAME), request, response)


@router.post("/logout")
async def logout(request: Request, response: Response):
    """End this browser's session. Works with an expired access token."""
    db = get_database()
    sid = None
    cookie = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if cookie and "." in cookie:
        sid = cookie.split(".", 1)[0]
    auth_header = request.headers.get("authorization", "")
    if not sid and auth_header.lower().startswith("bearer "):
        try:
            from jose import jwt as _jwt
            claims = _jwt.get_unverified_claims(auth_header[7:])
            # Only trust the sid after checking the signature (expiry may have passed).
            _jwt.decode(auth_header[7:], settings.SECRET_KEY, algorithms=[sessions.ALGORITHM],
                        options={"verify_exp": False})
            sid = claims.get("sid")
        except Exception:
            sid = None
    if sid:
        session = await db["sessions"].find_one({"_id": sid})
        await sessions.revoke(db, sid, "logout")
        if session:
            await audit.record(db, org_id=session.get("org_id"), request=request, action="auth.logout",
                               actor={"_id": session.get("user_id"), "email": session.get("email")})
    sessions.clear_refresh_cookie(response)
    return {"status": "signed_out"}


@router.get("/sessions")
async def list_my_sessions(current_user: User = Depends(get_current_user)):
    db = get_database()
    rows = await db["sessions"].find({"user_id": current_user.id, "revoked_at": None}).sort("last_used_at", -1).to_list(100)
    active = [s for s in rows if s.get("expires_at") and s["expires_at"] > datetime.utcnow()]
    return {"sessions": [sessions.public_view(s, current_user.session_id) for s in active]}


@router.delete("/sessions/{session_id}")
async def revoke_my_session(session_id: str, request: Request, current_user: User = Depends(get_current_user)):
    db = get_database()
    session = await db["sessions"].find_one({"_id": session_id, "user_id": current_user.id})
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    await sessions.revoke(db, session_id, "revoked_by_user")
    await audit.record(db, org_id=current_user.current_org_id, action="auth.session_revoked",
                       actor=current_user, target_type="session", target_id=session_id, request=request)
    return {"status": "revoked"}


@router.post("/sessions/revoke-others")
async def revoke_other_sessions(request: Request, current_user: User = Depends(get_current_user)):
    db = get_database()
    count = await sessions.revoke_all(db, current_user.id, "revoked_by_user", except_sid=current_user.session_id)
    await audit.record(db, org_id=current_user.current_org_id, action="auth.sessions_revoked_all",
                       actor=current_user, request=request, metadata={"count": count})
    return {"revoked": count}


# ---------------------------------------------------------------------------
# Profile & password
# ---------------------------------------------------------------------------

def _profile(user: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(user.get("_id", "")),
        "full_name": user.get("full_name") or "",
        "email": user.get("email"),
        "role": user.get("role"),
        "profile_image": user.get("profile_image") or user.get("picture"),
        "has_password": bool(user.get("hashed_password")),
        "mfa_enabled": bool(user.get("mfa_enabled")),
        "notification_preferences": user.get("notification_preferences") or {},
    }


@router.get("/me/profile")
async def get_my_profile(current_user: User = Depends(get_current_user)):
    db = get_database()
    user = await db["users"].find_one({"email": current_user.email})
    if not user:
        raise HTTPException(status_code=404, detail="User profile not found")
    return _profile(user)


@router.put("/me/profile")
async def update_my_profile(payload: ProfileUpdate, current_user: User = Depends(get_current_user)):
    db = get_database()
    updates = {"full_name": payload.full_name}
    unset = {}
    if payload.profile_image:
        updates["profile_image"] = payload.profile_image
        unset["picture"] = ""
    elif payload.profile_image == "":
        unset["profile_image"] = ""
        unset["picture"] = ""
    update_doc: Dict[str, Any] = {"$set": updates}
    if unset:
        update_doc["$unset"] = unset
    result = await db["users"].update_one({"email": current_user.email}, update_doc)
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="User profile not found")
    return _profile(await db["users"].find_one({"email": current_user.email}))


@router.post("/me/password")
async def change_my_password(payload: PasswordChangeRequest, request: Request,
                             current_user: User = Depends(get_current_user)):
    db = get_database()
    user = await db["users"].find_one({"email": current_user.email})
    if not user:
        raise HTTPException(status_code=404, detail="User account not found")
    existing_hash = user.get("hashed_password")
    if existing_hash:
        if not payload.current_password:
            raise HTTPException(status_code=400, detail="Enter your current password")
        if not security.verify_password(payload.current_password, existing_hash):
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        if security.verify_password(payload.new_password, existing_hash):
            raise HTTPException(status_code=400, detail="Choose a password different from your current one")
    await db["users"].update_one({"_id": user["_id"]},
                                 {"$set": {"hashed_password": security.get_password_hash(payload.new_password)}})
    # A password change ends every other session.
    await sessions.revoke_all(db, str(user["_id"]), "password_changed", except_sid=current_user.session_id)
    await audit.record(db, org_id=user.get("current_org_id"), action="auth.password_changed", actor=user, request=request)
    return {"message": "Password updated successfully"}


@router.post("/forgot-password", dependencies=[Depends(rate_limit("forgot", 5, 900))])
async def forgot_password(payload: ForgotPasswordRequest):
    """Always return the same response so account existence is not disclosed."""
    generic_message = "If an account exists for that email, we’ve sent a password reset link."
    await ratelimit.enforce(f"forgot-email:{payload.email}", 3, 3600, generic_message)
    db = get_database()
    user = await _find_user_by_email(db, payload.email)
    if not user:
        return {"message": generic_message}
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = datetime.utcnow() + timedelta(minutes=30)
    await db["users"].update_one({"_id": user["_id"]},
                                 {"$set": {"password_reset_token_hash": token_hash, "password_reset_expires_at": expires_at}})
    reset_url = f"{settings.FRONTEND_URL.rstrip('/')}/auth/reset-password?{urlencode({'token': raw_token})}"
    if not await send_password_reset_email(user["email"], reset_url):
        logger.error("Password reset email could not be delivered for an account")
    return {"message": generic_message}


@router.post("/reset-password", dependencies=[Depends(rate_limit("reset", 10, 900))])
async def reset_password(payload: ResetPasswordRequest, request: Request):
    token_hash = hashlib.sha256(payload.token.encode("utf-8")).hexdigest()
    db = get_database()
    user = await db["users"].find_one({
        "password_reset_token_hash": token_hash,
        "password_reset_expires_at": {"$gt": datetime.utcnow()},
    })
    if not user:
        raise HTTPException(status_code=400, detail="This reset link is invalid or expired. Request a new one.")
    result = await db["users"].update_one(
        {"_id": user["_id"], "password_reset_token_hash": token_hash,
         "password_reset_expires_at": {"$gt": datetime.utcnow()}},
        {"$set": {"hashed_password": security.get_password_hash(payload.new_password)},
         "$unset": {"password_reset_token_hash": "", "password_reset_expires_at": ""}},
    )
    if result.modified_count != 1:
        raise HTTPException(status_code=400, detail="This reset link is invalid or expired. Request a new one.")
    await sessions.revoke_all(db, str(user["_id"]), "password_reset")
    await audit.record(db, org_id=user.get("current_org_id"), action="auth.password_reset", actor=user, request=request)
    return {"message": "Your password has been reset. You can now sign in."}


@router.put("/update-role")
async def update_role(request: Request, response: Response, payload: dict = Body(...),
                      current_user: User = Depends(get_current_user)):
    """Pick a starting role during onboarding, before joining an organization.

    Roles inside an organization are granted by its admins (invites, member
    management) and can't be self-assigned.
    """
    role = payload.get("role")
    if role not in ("hr", "manager", "employee"):
        raise HTTPException(status_code=400, detail="Invalid role selection")
    if current_user.current_org_id:
        raise HTTPException(status_code=403, detail="Ask an organization admin to change your role")
    db = get_database()
    await db["users"].update_one({"email": current_user.email}, {"$set": {"role": role}})
    user = await db["users"].find_one({"email": current_user.email})
    return {"access_token": sessions.access_token_for(user, current_user.session_id), "status": "role_updated"}


@router.get("/users/list", response_model=List[User])
async def list_users(current_user: User = Depends(get_current_user)):
    """Members of the caller's organization (never other tenants)."""
    if not current_user.current_org_id:
        return []
    db = get_database()
    org_values: List[Any] = [current_user.current_org_id]
    if ObjectId.is_valid(current_user.current_org_id):
        org_values.append(ObjectId(current_user.current_org_id))
    users = await db["users"].find({"current_org_id": {"$in": org_values}},
                                   {"hashed_password": 0, "mfa_secret": 0, "mfa_recovery_hashes": 0}).to_list(length=1000)
    for user in users:
        user["_id"] = str(user["_id"])
        if not user.get("role"):
            user["role"] = "pending"
    return users


@router.get("/me", response_model=User)
async def read_users_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.get("/unsubscribe", include_in_schema=False)
async def unsubscribe(token: str):
    """One-click unsubscribe from an email link (no sign-in needed)."""
    from fastapi.responses import HTMLResponse
    from app.services.notifications import KINDS
    try:
        claims = sessions.decode(token, "unsub")
    except HTTPException:
        return HTMLResponse("<p>This unsubscribe link has expired. Change email settings in your NovaScan profile.</p>",
                            status_code=400)
    kind = claims.get("kind")
    if kind not in KINDS:
        return HTMLResponse("<p>Unknown email type.</p>", status_code=400)
    await get_database()["users"].update_one({"email": claims["sub"]}, {"$set": {f"notification_preferences.{kind}": False}})
    label = "high-risk alerts" if kind == "high_risk_email" else "the weekly digest"
    profile = f"{settings.FRONTEND_URL.rstrip('/')}/dashboard/profile#notifications"
    return HTMLResponse(
        f"<!doctype html><meta name=viewport content='width=device-width'><title>Unsubscribed</title>"
        f"<body style='font-family:system-ui;max-width:480px;margin:15vh auto;padding:0 16px;color:#111827'>"
        f"<h1 style='font-size:22px'>You're unsubscribed</h1><p>You won't get {label} by email anymore.</p>"
        f"<p><a href='{profile}'>Change email settings</a></p></body>")
