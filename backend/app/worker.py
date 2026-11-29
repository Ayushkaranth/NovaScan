"""Standalone background worker: ``python -m app.worker``.

Run this as a separate service and set JOBS_WORKER_IN_API=false on the API
when you want analysis load isolated from request serving. Running both is
also safe: jobs are claimed atomically, so each runs exactly once.
"""
import asyncio
import logging
import signal

from dotenv import load_dotenv

load_dotenv()

from app.core import observability  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import close_mongo_connection, close_redis_connection, connect_to_mongo, connect_to_redis, get_database  # noqa: E402
from app.core.logging_config import configure_logging  # noqa: E402
from app.services import job_handlers, jobs  # noqa: E402,F401

logger = logging.getLogger("novascan.worker")


async def main() -> None:
    configure_logging()
    observability.init_sentry()
    jobs.on_job_finished(observability.observe_job)
    if settings.is_production and settings.security_problems():
        raise RuntimeError("Unsafe production configuration: " + "; ".join(settings.security_problems()))
    await connect_to_mongo()
    await connect_to_redis()
    if get_database() is None:
        raise RuntimeError("The worker needs MongoDB; check MONGODB_URL")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows
            signal.signal(sig, lambda *_: stop.set())
    jobs.start_workers()
    logger.info("Worker running", extra={"handlers": jobs.registered(), "concurrency": settings.JOBS_CONCURRENCY})
    await stop.wait()
    logger.info("Worker stopping; finishing in-flight jobs")
    await jobs.stop_workers()
    await close_mongo_connection()
    await close_redis_connection()


if __name__ == "__main__":
    asyncio.run(main())
