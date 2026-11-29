"""Re-encrypt every stored credential with the current ENCRYPTION_SECRET_KEY.

Steps:
  1. Generate a new key:  python -c "import secrets; print(secrets.token_urlsafe(48))"
  2. Set ENCRYPTION_SECRET_KEY=<new>, ENCRYPTION_PREVIOUS_KEYS=<old>[,<older>] and deploy.
  3. Run:  python scripts/rotate_encryption_key.py            (dry run: counts only)
           python scripts/rotate_encryption_key.py --apply
  4. When it reports 0 remaining, remove the old key from ENCRYPTION_PREVIOUS_KEYS.

Walks every collection and re-encrypts any string value in a NovaScan
ciphertext format (v2:, a256gcm_, enc_) that was not written with the current key.
"""
import argparse
import asyncio
import os
import sys
from typing import Any, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.crypto import DecryptionError, needs_rotation, reencrypt  # noqa: E402

SKIP_COLLECTIONS = {"jobs", "audit_logs", "migrations"}


def rotate_value(value: Any) -> Tuple[Any, int, int]:
    """Return (new value, rotated count, failed count) for any nested value."""
    if isinstance(value, str) and needs_rotation(value):
        try:
            new, changed = reencrypt(value)
            return new, int(changed), 0
        except DecryptionError:
            return value, 0, 1
    if isinstance(value, dict):
        rotated = failed = 0
        out = {}
        for k, v in value.items():
            out[k], r, f = rotate_value(v)
            rotated += r
            failed += f
        return out, rotated, failed
    if isinstance(value, list):
        rotated = failed = 0
        out = []
        for v in value:
            nv, r, f = rotate_value(v)
            out.append(nv)
            rotated += r
            failed += f
        return out, rotated, failed
    return value, 0, 0


async def run(db, apply: bool) -> Tuple[int, int]:
    total_rotated = total_failed = 0
    for name in await db.list_collection_names():
        if name in SKIP_COLLECTIONS or name.startswith("system."):
            continue
        async for doc in db[name].find({}):
            new_doc, rotated, failed = rotate_value({k: v for k, v in doc.items() if k != "_id"})
            total_failed += failed
            if rotated:
                total_rotated += rotated
                if apply:
                    await db[name].update_one({"_id": doc["_id"]}, {"$set": new_doc})
        print(f"  {name}: scanned")
    return total_rotated, total_failed


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write changes (default is a dry run)")
    args = parser.parse_args()
    client = AsyncIOMotorClient(settings.MONGODB_URL)
    rotated, failed = await run(client[settings.DB_NAME], args.apply)
    verb = "Re-encrypted" if args.apply else "Would re-encrypt"
    print(f"{verb} {rotated} value(s). {failed} value(s) could not be decrypted with any configured key.")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
