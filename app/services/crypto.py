"""Encryption of API keys at rest (Fernet, key from the FERNET_KEY environment variable).

Only `services.ai.registry` calls `decrypt`; keys are never logged and never sent to the browser
(the UI only ever sees `mask(...)`).
"""
from __future__ import annotations

import os

from cryptography.fernet import Fernet, InvalidToken

_cache: dict[str, Fernet] = {}


def _fernet() -> Fernet:
    key = (os.environ.get("FERNET_KEY") or "").strip()
    if not key:
        raise RuntimeError("FERNET_KEY is not set - cannot encrypt or decrypt stored API keys")
    f = _cache.get(key)
    if f is None:
        try:
            f = Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as e:
            raise RuntimeError("FERNET_KEY is not a valid Fernet key") from e
        _cache.clear()
        _cache[key] = f
    return f


def encrypt(plain: str) -> str:
    """Encrypt a secret string -> URL-safe token (str)."""
    return _fernet().encrypt((plain or "").encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    """Decrypt a token produced by `encrypt`. Raises ValueError when it cannot be decrypted
    (wrong/rotated FERNET_KEY or corrupted value)."""
    try:
        return _fernet().decrypt((token or "").encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError) as e:
        raise ValueError("stored API key cannot be decrypted (was FERNET_KEY changed?)") from e


def mask(plain: str) -> str:
    """Display form of a key: 'sk-or-v1-...a1b2' -> 'sk-or-...a1b2'.

    Prefix = everything up to and including the 2nd '-' when that is short (<= 8 chars), otherwise the
    first 5 characters; then '...' and the last 4 characters. Short keys reveal almost nothing.
    """
    plain = (plain or "").strip()
    if not plain:
        return ""
    if len(plain) <= 12:
        return "..." + plain[-2:] if len(plain) > 6 else "***"
    prefix = plain[:5]
    first = plain.find("-")
    if first != -1:
        second = plain.find("-", first + 1)
        if second != -1 and second + 1 <= 8:
            prefix = plain[:second + 1]
    # never show more than about half of the key
    if len(prefix) + 4 > len(plain) // 2:
        prefix = plain[:3]
    return f"{prefix}...{plain[-4:]}"
