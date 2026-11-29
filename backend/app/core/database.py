import logging
import os

from motor.motor_asyncio import AsyncIOMotorClient
from redis import asyncio as aioredis

from app.core.config import settings

logger = logging.getLogger(__name__)


class Database:
    client: AsyncIOMotorClient = None
    db = None


db = Database()


def _redact_url(url: str) -> str:
    """Hide credentials in connection strings before logging them."""
    if "@" in url and "://" in url:
        scheme, rest = url.split("://", 1)
        return f"{scheme}://***@{rest.split('@', 1)[1]}"
    return url


async def connect_to_mongo():
    try:
        db.client = AsyncIOMotorClient(settings.MONGODB_URL, serverSelectionTimeoutMS=8000, appname="novascan")
        db.db = db.client[settings.DB_NAME]
        await db.client.admin.command("ping")
        logger.info("Connected to MongoDB", extra={"mongodb": _redact_url(settings.MONGODB_URL)})
    except Exception as e:
        logger.error("MongoDB unavailable; running without a database: %s", e)
        db.client = None
        db.db = None


async def close_mongo_connection():
    if db.client:
        db.client.close()
        logger.info("MongoDB connection closed")


def get_database():
    return db.db


# --- Redis (rate limits and caches; optional) ---
redis_client = None


async def connect_to_redis():
    global redis_client
    redis_url = os.getenv("REDIS_URL", getattr(settings, "REDIS_URL", "redis://localhost:6379"))
    connection_kwargs = {"decode_responses": True, "socket_connect_timeout": 3}
    if redis_url.startswith("rediss://"):
        connection_kwargs["ssl_cert_reqs"] = "none"
    try:
        redis_client = aioredis.from_url(redis_url, **connection_kwargs)
        await redis_client.ping()
        logger.info("Connected to Redis", extra={"redis": _redact_url(redis_url)})
        return
    except Exception as err:
        logger.warning("Redis unavailable (%s); rate limits are per process", err)
    redis_client = None


async def close_redis_connection():
    global redis_client
    if redis_client:
        try:
            await redis_client.close()
        except Exception:
            pass
