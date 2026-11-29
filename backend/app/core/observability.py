"""Metrics (Prometheus) and error tracking (Sentry).

Both are optional: without prometheus-client the /metrics endpoint reports
that metrics are unavailable, and Sentry only starts when SENTRY_DSN is set.
"""
import logging
import time
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

try:
    from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest
    REGISTRY = CollectorRegistry()
    HTTP_REQUESTS = Counter("novascan_http_requests_total", "HTTP requests", ["method", "route", "status"], registry=REGISTRY)
    HTTP_LATENCY = Histogram("novascan_http_request_duration_seconds", "HTTP request latency", ["method", "route"],
                             buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10), registry=REGISTRY)
    JOBS = Counter("novascan_jobs_total", "Background jobs finished", ["name", "outcome"], registry=REGISTRY)
    JOB_DURATION = Histogram("novascan_job_duration_seconds", "Background job duration", ["name"],
                             buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 900), registry=REGISTRY)
    QUEUE = Gauge("novascan_jobs_queue", "Jobs by status", ["status"], registry=REGISTRY)
    METRICS_AVAILABLE = True
except ImportError:  # pragma: no cover
    METRICS_AVAILABLE = False
    CONTENT_TYPE_LATEST = "text/plain"


def observe_request(method: str, route: str, status: int, seconds: float) -> None:
    if METRICS_AVAILABLE and settings.METRICS_ENABLED:
        HTTP_REQUESTS.labels(method, route, str(status)).inc()
        HTTP_LATENCY.labels(method, route).observe(seconds)


def observe_job(name: str, outcome: str, seconds: float) -> None:
    if METRICS_AVAILABLE and settings.METRICS_ENABLED:
        JOBS.labels(name, outcome).inc()
        JOB_DURATION.labels(name).observe(seconds)


async def render_metrics(db) -> bytes:
    if not METRICS_AVAILABLE:
        return b"# prometheus-client is not installed\n"
    if db is not None:
        for status in ("queued", "running", "dead"):
            try:
                QUEUE.labels(status).set(await db["jobs"].count_documents({"status": status}))
            except Exception:
                pass
    return generate_latest(REGISTRY)


def _scrub(event, hint):
    """Drop credentials before anything leaves the process."""
    request = event.get("request") or {}
    headers = request.get("headers") or {}
    for key in list(headers):
        if key.lower() in ("authorization", "cookie", "x-api-key", "x-hub-signature-256", "x-gitlab-token",
                           "x-slack-signature"):
            headers[key] = "[redacted]"
    request.pop("cookies", None)
    request.pop("data", None)  # webhook bodies and login forms
    return event


def init_sentry() -> bool:
    if not settings.SENTRY_DSN:
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.logging import LoggingIntegration
    except ImportError:
        logger.warning("SENTRY_DSN is set but sentry-sdk is not installed")
        return False
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.ENVIRONMENT,
        release=settings.APP_VERSION,
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
        send_default_pii=False,
        before_send=_scrub,
        integrations=[LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)],
    )
    logger.info("Sentry error tracking enabled")
    return True


class Timer:
    def __init__(self):
        self.start = time.perf_counter()

    @property
    def seconds(self) -> float:
        return time.perf_counter() - self.start


def route_template(request) -> Optional[str]:
    route = request.scope.get("route")
    return getattr(route, "path", None)
