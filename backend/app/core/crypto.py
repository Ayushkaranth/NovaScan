"""AES-256-GCM encryption for credentials stored at rest, with key rotation.

Ciphertext format: ``v2:<key id>:<base64(nonce + ciphertext)>``. The key id is
the first 8 hex characters of SHA-256 over the derived key, so decryption picks
the right key without trying every candidate. Older formats are still read:
``a256gcm_<b64>`` (AES-GCM, no key id) and ``enc_<b64>`` (legacy XOR).

Rotation: set the new secret in ENCRYPTION_SECRET_KEY, move the old one into
ENCRYPTION_PREVIOUS_KEYS, deploy, then run ``scripts/rotate_encryption_key.py``.
"""
import base64
import hashlib
import os
from typing import Any, List, Optional, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

PREFIX_V2 = "v2:"
PREFIX_GCM = "a256gcm_"
PREFIX_XOR = "enc_"


class DecryptionError(ValueError):
    """No configured key can decrypt this value."""


def _derive(secret: str) -> bytes:
    return hashlib.sha256(secret.encode("utf-8")).digest()


def _key_id(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()[:8]


def _current_secret() -> str:
    return settings.ENCRYPTION_SECRET_KEY or settings.SECRET_KEY


def _keyring(custom_secret: Optional[str] = None) -> List[bytes]:
    if custom_secret:
        return [_derive(custom_secret)]
    secrets = [_current_secret()]
    secrets += [s.strip() for s in (settings.ENCRYPTION_PREVIOUS_KEYS or "").split(",") if s.strip()]
    # The JWT secret was the historical fallback encryption key.
    secrets.append(settings.SECRET_KEY)
    keys, seen = [], set()
    for secret in secrets:
        key = _derive(secret)
        if key not in seen:
            seen.add(key)
            keys.append(key)
    return keys


def current_key_id() -> str:
    return _key_id(_derive(_current_secret()))


def encrypt_key(plain_text_key: str, custom_secret: Optional[str] = None) -> str:
    """Encrypt a credential (API key, OAuth token, client secret) for storage."""
    if not plain_text_key:
        return ""
    key = _keyring(custom_secret)[0]
    nonce = os.urandom(12)
    cipher = AESGCM(key).encrypt(nonce, plain_text_key.encode("utf-8"), None)
    return f"{PREFIX_V2}{_key_id(key)}:" + base64.urlsafe_b64encode(nonce + cipher).decode("ascii")


def _gcm_decrypt(key: bytes, payload: bytes) -> str:
    nonce, ciphertext = payload[:12], payload[12:]
    return AESGCM(key).decrypt(nonce, ciphertext, None).decode("utf-8")


def decrypt_key(cipher_text_key: str, custom_secret: Optional[str] = None) -> str:
    """Decrypt a stored credential in memory. Plain values are returned as-is."""
    if not cipher_text_key:
        return ""
    keys = _keyring(custom_secret)
    if cipher_text_key.startswith(PREFIX_V2):
        _, kid, body = cipher_text_key.split(":", 2)
        payload = base64.urlsafe_b64decode(body.encode("ascii"))
        ordered = sorted(keys, key=lambda k: _key_id(k) != kid)
        for key in ordered:
            try:
                return _gcm_decrypt(key, payload)
            except InvalidTag:
                continue
        raise DecryptionError(f"No configured encryption key matches key id {kid}")
    if cipher_text_key.startswith(PREFIX_GCM):
        payload = base64.urlsafe_b64decode(cipher_text_key[len(PREFIX_GCM):].encode("ascii"))
        for key in keys:
            try:
                return _gcm_decrypt(key, payload)
            except InvalidTag:
                continue
        raise DecryptionError("No configured encryption key can decrypt this value")
    if not cipher_text_key.startswith(PREFIX_XOR):
        return cipher_text_key  # stored before encryption existed

    # Legacy XOR values: read with the current key; re-encrypted on rotation.
    key_bytes = base64.urlsafe_b64encode(keys[0])
    cipher_bytes = base64.b64decode(cipher_text_key[len(PREFIX_XOR):].encode("utf-8"))
    plain_bytes = bytes([b ^ key_bytes[i % len(key_bytes)] for i, b in enumerate(cipher_bytes)])
    return plain_bytes.decode("utf-8")


def is_encrypted(value: Any) -> bool:
    return isinstance(value, str) and value.startswith((PREFIX_V2, PREFIX_GCM, PREFIX_XOR))


def needs_rotation(value: Any) -> bool:
    """True when a stored value is encrypted with anything but the current key."""
    if not is_encrypted(value):
        return False
    if value.startswith(PREFIX_V2):
        return value.split(":", 2)[1] != current_key_id()
    return True


def reencrypt(value: str) -> Tuple[str, bool]:
    """Return (value encrypted with the current key, changed?)."""
    if not needs_rotation(value):
        return value, False
    return encrypt_key(decrypt_key(value)), True
