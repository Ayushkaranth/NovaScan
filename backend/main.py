import logging
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from starlette.responses import JSONResponse, Response  # noqa: E402

from app.api.v1.api import api_router  # noqa: E402
from app.core import database, observability, ratelimit  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import close_mongo_connection, close_redis_connection, connect_to_mongo, connect_to_redis, get_database  # noqa: E402
from app.core.logging_config import configure_logging  # noqa: E402
from app.core.request_context import client_ip, request_id_var, request_var  # noqa: E402
from app.services import job_handlers, jobs  # noqa: E402,F401  (registers job handlers)

configure_logging()
observability.init_sentry()
logger = logging.getLogger("novascan.api")
jobs.on_job_finished(observability.observe_job)


def check_production_config() -> None:
    """Refuse to boot a production server with development secrets."""
    if settings.is_production:
        problems = settings.security_problems()
        if problems:
            raise RuntimeError("Unsafe production configuration:\n  - " + "\n  - ".join(problems))


async def prepare_database() -> None:
    db = get_database()
    if db is None or not settings.RUN_MIGRATIONS_ON_STARTUP:
        return
    from app.core.indexes import ensure_indexes
    from app.core.migrations import run_migrations
    result = await run_migrations(db)
    if result["applied"]:
        logger.info("Applied migrations: %s", ", ".join(result["applied"]))
    await ensure_indexes(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_production_config()
    await connect_to_mongo()
    await connect_to_redis()
    await prepare_database()
    if settings.JOBS_WORKER_IN_API and get_database() is not None:
        jobs.start_workers()
    logger.info("NovaScan API started", extra={"version": settings.APP_VERSION, "environment": settings.ENVIRONMENT})
    yield
    await jobs.stop_workers()
    await close_mongo_connection()
    await close_redis_connection()


app = FastAPI(
    title="NovaScan API",
    version=settings.APP_VERSION,
    description=(
        "AI pull-request risk review with a compliance audit trail.\n\n"
        "**Public API:** authenticate with an organization API key (`Authorization: Bearer nsk_...`) "
        "and call the `/api/v1/public/*` endpoints. Create keys under *API keys* in the dashboard."
    ),
    lifespan=lifespan,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
)

origins = ["http://localhost:3000", "http://127.0.0.1:3000", "https://nova-scan.vercel.app"]
for origin in [settings.FRONTEND_URL] + [o.strip() for o in (settings.CORS_ORIGINS or "").split(",")]:
    if origin and origin.rstrip("/") not in origins:
        origins.append(origin.rstrip("/"))

# Webhooks come from shared provider IPs (GitHub, GitLab, Slack); they are
# authenticated by signature and excluded from the per-IP limit.
_RATE_LIMIT_EXEMPT = (
    f"{settings.API_V1_STR}/webhooks/",
    f"{settings.API_V1_STR}/gitlab/webhook/",
    f"{settings.API_V1_STR}/bitbucket/webhook/",
    f"{settings.API_V1_STR}/azure-devops/webhook/",
    "/health",
    "/ready",
    "/metrics",
)
_QUIET_PATHS = ("/health", "/ready", "/metrics")


@app.middleware("http")
async def request_middleware(request: Request, call_next):
    path = request.url.path
    timer = observability.Timer()
    request_var.set(request)
    incoming_id = request.headers.get("x-request-id", "")
    request_id = incoming_id if 8 <= len(incoming_id) <= 64 and incoming_id.replace("-", "").isalnum() else uuid.uuid4().hex
    request_id_var.set(request_id)

    if request.method != "OPTIONS" and not path.startswith(_RATE_LIMIT_EXEMPT):
        allowed, _, retry_after = await ratelimit.hit(f"ip:{client_ip(request)}", settings.RATE_LIMIT_PER_IP_PER_MINUTE, 60)
        if not allowed:
            return JSONResponse({"detail": "Too many requests. Try again shortly."}, status_code=429,
                                headers={"Retry-After": str(retry_after), "X-Request-ID": request_id})
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Unhandled error", extra={"path": path, "method": request.method})
        response = JSONResponse({"detail": "Something went wrong on our side. Reference: " + request_id},
                                status_code=500)

    route = observability.route_template(request) or "unmatched"
    observability.observe_request(request.method, route, response.status_code, timer.seconds)
    if not path.startswith(_QUIET_PATHS):
        level = logging.WARNING if response.status_code >= 500 else logging.INFO
        logger.log(level, "%s %s %s", request.method, route, response.status_code, extra={
            "method": request.method, "route": route, "status": response.status_code,
            "duration_ms": round(timer.seconds * 1000, 1), "client_ip": client_ip(request)})

    response.headers["X-Request-ID"] = request_id
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if settings.cookie_secure:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if path.startswith(f"{settings.API_V1_STR}/auth/"):
        response.headers["Cache-Control"] = "no-store"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/", include_in_schema=False)
async def root():
    return {"message": "NovaScan API", "version": settings.APP_VERSION, "docs": "/docs"}


@app.get("/health", tags=["Operations"], summary="Liveness: the process is up")
async def health():
    return {"status": "ok", "version": settings.APP_VERSION}


@app.get("/ready", tags=["Operations"], summary="Readiness: dependencies are reachable")
async def ready():
    checks = {}
    db = get_database()
    try:
        if db is None:
            raise RuntimeError("not connected")
        await db.command("ping")
        checks["mongodb"] = "ok"
    except Exception as exc:
        checks["mongodb"] = f"error: {exc}"
    if database.redis_client is not None:
        try:
            await database.redis_client.ping()
            checks["redis"] = "ok"
        except Exception as exc:
            checks["redis"] = f"error: {exc}"
    else:
        checks["redis"] = "not configured"
    checks["workers"] = "running" if jobs._tasks else ("external" if not settings.JOBS_WORKER_IN_API else "stopped")
    healthy = checks["mongodb"] == "ok" and not str(checks["redis"]).startswith("error")
    return JSONResponse({"status": "ok" if healthy else "degraded", "checks": checks, "version": settings.APP_VERSION},
                        status_code=200 if healthy else 503)


@app.get("/metrics", include_in_schema=False)
async def metrics(request: Request):
    if not settings.METRICS_ENABLED:
        return Response(status_code=404)
    if settings.METRICS_TOKEN and request.headers.get("authorization") != f"Bearer {settings.METRICS_TOKEN}":
        return Response(status_code=401)
    return Response(await observability.render_metrics(get_database()), media_type=observability.CONTENT_TYPE_LATEST)
