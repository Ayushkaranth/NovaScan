"""Apply database migrations and indexes.

  python scripts/migrate.py            apply pending migrations and ensure indexes
  python scripts/migrate.py --check    exit 1 if migrations are pending (CI / deploy gate)

The API also runs this at startup, so a manual run is only needed when
startup migrations are disabled (RUN_MIGRATIONS_ON_STARTUP=false).
"""
import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.indexes import ensure_indexes  # noqa: E402
from app.core.migrations import pending, run_migrations  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="only report pending migrations")
    args = parser.parse_args()
    db = AsyncIOMotorClient(settings.MONGODB_URL)[settings.DB_NAME]
    todo = await pending(db)
    if args.check:
        for m in todo:
            print(f"pending  {m.id}  {m.description}")
        print(f"{len(todo)} pending migration(s)")
        return 1 if todo else 0
    result = await run_migrations(db)
    for mid in result["applied"]:
        print(f"applied  {mid}")
    indexes = await ensure_indexes(db)
    print(f"indexes: {indexes['ok']} ok, {indexes['failed']} failed")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
