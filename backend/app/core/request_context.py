"""Per-request helpers: client IP behind proxies and a request id for logs."""
import contextvars
from typing import Optional

from starlette.requests import Request

from app.core.config import settings

request_id_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("request_id", default=None)
org_id_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("org_id", default=None)
request_var: contextvars.ContextVar[Optional[Request]] = contextvars.ContextVar("request", default=None)


def client_ip(request: Optional[Request]) -> str:
    """Client IP, trusting exactly TRUSTED_PROXY_HOPS entries of X-Forwarded-For.

    Each proxy appends the address it received the request from, so the client
    is the entry ``hops`` from the right. Entries further left are supplied by
    the client and can be forged, so they are never used.
    """
    if request is None:
        return "unknown"
    hops = max(0, settings.TRUSTED_PROXY_HOPS)
    forwarded = request.headers.get("x-forwarded-for")
    if hops and forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            return parts[-hops] if len(parts) >= hops else parts[0]
    return request.client.host if request.client else "unknown"


def user_agent(request: Optional[Request]) -> str:
    if request is None:
        return ""
    return (request.headers.get("user-agent") or "")[:300]
