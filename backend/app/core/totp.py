"""RFC 6238 TOTP (30-second, 6-digit, SHA-1) and single-use recovery codes."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import List, Optional, Tuple
from urllib.parse import quote, urlencode

STEP = 30
DIGITS = 6


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _decode_secret(secret: str) -> bytes:
    padded = secret.upper() + "=" * (-len(secret) % 8)
    return base64.b32decode(padded)


def code_at(secret: str, counter: int) -> str:
    digest = hmac.new(_decode_secret(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** DIGITS)).zfill(DIGITS)


def verify(secret: str, code: str, at: Optional[float] = None, window: int = 1,
           last_counter: Optional[int] = None) -> Optional[int]:
    """Return the matched time counter, or None. Rejects counters <= last_counter (replay)."""
    code = (code or "").strip().replace(" ", "")
    if not code.isdigit() or len(code) != DIGITS:
        return None
    counter = int((at if at is not None else time.time()) // STEP)
    for drift in range(-window, window + 1):
        candidate = counter + drift
        if last_counter is not None and candidate <= last_counter:
            continue
        if hmac.compare_digest(code_at(secret, candidate), code):
            return candidate
    return None


def provisioning_uri(secret: str, account: str, issuer: str) -> str:
    label = quote(f"{issuer}:{account}")
    return f"otpauth://totp/{label}?" + urlencode({"secret": secret, "issuer": issuer, "digits": DIGITS, "period": STEP})


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.replace("-", "").lower().encode("utf-8")).hexdigest()


def new_recovery_codes(count: int = 10) -> Tuple[List[str], List[str]]:
    """Return (codes to show once, hashes to store)."""
    codes = []
    for _ in range(count):
        raw = secrets.token_hex(5)
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes, [_hash_code(c) for c in codes]


def match_recovery_code(code: str, hashes: List[str]) -> Optional[str]:
    """Return the stored hash this code matches, or None."""
    if not code:
        return None
    candidate = _hash_code(code.strip())
    for stored in hashes or []:
        if hmac.compare_digest(candidate, stored):
            return stored
    return None
