"""Fixed-window rate limiting backed by Redis, with an in-process fallback.

Redis keeps limits consistent across API replicas. Without Redis each process
limits on its own, which still stops brute force against a single instance.
"""
import time
from typing import Callable, Dict, Optional, Tuple

from fastapi import HTTPException, Request

from app.core import database
from app.core.config import settings
from app.core.request_context import client_ip

_local: Dict[str, Tuple[int, float]] = {}
_LOCAL_MAX_KEYS = 50_000


class RateLimited(HTTPException):
    def __init__(self, retry_after: int, detail: str = "Too many requests. Try again shortly."):
        super().__init__(status_code=429, detail=detail, headers={"Retry-After": str(max(1, retry_after))})


async def hit(key: str, limit: int, window_seconds: int) -> Tuple[bool, int, int]:
    """Count one request against ``key``. Returns (allowed, remaining, retry_after)."""
    if not settings.RATE_LIMIT_ENABLED or limit <= 0:
        return True, limit, 0
    now = time.time()
    bucket = int(now // window_seconds)
    retry_after = int(window_seconds - (now % window_seconds)) + 1
    redis_key = f"rl:{key}:{bucket}"
    client = database.redis_client
    if client is not None:
        try:
            count = await client.incr(redis_key)
            if count == 1:
                await client.expire(redis_key, window_seconds + 1)
            return count <= limit, max(0, limit - count), retry_after
        except Exception:
            pass  # Redis hiccup: fall through to the local limiter
    count, expires = _local.get(redis_key, (0, now + window_seconds))
    if expires < now:
        count, expires = 0, now + window_seconds
    count += 1
    if len(_local) > _LOCAL_MAX_KEYS:
        for k in [k for k, (_, exp) in _local.items() if exp < now]:
            _local.pop(k, None)
        if len(_local) > _LOCAL_MAX_KEYS:
            _local.clear()
    _local[redis_key] = (count, expires)
    return count <= limit, max(0, limit - count), retry_after


async def peek(key: str, window_seconds: int) -> int:
    """Current count for ``key`` in this window without incrementing."""
    bucket = int(time.time() // window_seconds)
    redis_key = f"rl:{key}:{bucket}"
    client = database.redis_client
    if client is not None:
        try:
            value = await client.get(redis_key)
            return int(value or 0)
        except Exception:
            pass
    count, expires = _local.get(redis_key, (0, 0))
    return count if expires >= time.time() else 0


async def clear(key: str, window_seconds: int) -> None:
    bucket = int(time.time() // window_seconds)
    redis_key = f"rl:{key}:{bucket}"
    _local.pop(redis_key, None)
    client = database.redis_client
    if client is not None:
        try:
            await client.delete(redis_key)
        except Exception:
            pass


async def enforce(key: str, limit: int, window_seconds: int, detail: Optional[str] = None) -> None:
    allowed, _, retry_after = await hit(key, limit, window_seconds)
    if not allowed:
        raise RateLimited(retry_after, detail or "Too many requests. Try again shortly.")


def rate_limit(scope: str, limit: int, window_seconds: int = 60,
               key_func: Optional[Callable[[Request], str]] = None) -> Callable:
    """FastAPI dependency: ``Depends(rate_limit("login", 10, 60))``. Keyed by client IP."""
    async def dependency(request: Request) -> None:
        identity = key_func(request) if key_func else client_ip(request)
        await enforce(f"{scope}:{identity}", limit, window_seconds)
    return dependency


def reset_local() -> None:
    """Test helper."""
    _local.clear()
