"""Passwords, signed share links, login sessions and brute-force protection.

Everything here uses only the Python standard library.

About the "encrypted link"
--------------------------
An event link looks like ``https://your-site/e/<token>``. The token is:

* an event id and a link version, and
* an HMAC-SHA256 signature of those, made with the server's secret key.

Nobody can guess or forge a token without the secret, and changing the link
version ("rotate link") instantly kills old links. The token is *signed*
rather than encrypted: it proves the link came from us. Keeping it private
(sharing it only with guests) and serving the site over HTTPS is what protects
the photos.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional, Tuple


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _derive(secret: str, purpose: bytes) -> bytes:
    return hmac.new(secret.encode("utf-8"), b"dds-key|" + purpose, hashlib.sha256).digest()


# -- passwords -----------------------------------------------------------------
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt,
                            n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64e(salt)}${_b64e(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        candidate = hashlib.scrypt(password.encode("utf-8"), salt=_b64d(salt),
                                   n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(candidate, _b64d(digest))
    except (ValueError, TypeError):
        return False


# -- share links -----------------------------------------------------------------
class LinkSigner:
    """Creates and checks event share tokens."""

    def __init__(self, secret: str):
        self._key = _derive(secret, b"event-link")

    def _sig(self, payload: bytes) -> bytes:
        return hmac.new(self._key, payload, hashlib.sha256).digest()

    def make(self, event_id: str, version: int) -> str:
        payload = bytes.fromhex(event_id) + int(version).to_bytes(4, "big")
        return f"{_b64e(payload)}.{_b64e(self._sig(payload))}"

    def parse(self, token: str) -> Optional[Tuple[str, int]]:
        """Return ``(event_id, version)`` for a genuine token, otherwise ``None``."""
        try:
            payload_part, sig_part = token.split(".")
            payload, sig = _b64d(payload_part), _b64d(sig_part)
            # Only the exact text we issued is valid. The last base64 character has spare bits, so
            # without this check a token with an altered final character would decode to the same
            # bytes and still be accepted.
            if _b64e(payload) != payload_part or _b64e(sig) != sig_part:
                return None
            if len(payload) != 20 or not hmac.compare_digest(sig, self._sig(payload)):
                return None
            return payload[:16].hex(), int.from_bytes(payload[16:], "big")
        except (ValueError, TypeError, AttributeError):
            return None


# -- login sessions ----------------------------------------------------------------
class SessionSigner:
    """Signed, expiring login tokens (stateless, so no session table is needed)."""

    def __init__(self, secret: str):
        self._key = _derive(secret, b"session")

    def make(self, user_id: str, ttl_seconds: int) -> str:
        body = _b64e(json.dumps({"u": user_id, "exp": int(time.time()) + int(ttl_seconds)},
                                separators=(",", ":")).encode("utf-8"))
        sig = _b64e(hmac.new(self._key, body.encode("ascii"), hashlib.sha256).digest())
        return f"{body}.{sig}"

    def parse(self, token: str) -> Optional[str]:
        try:
            body, sig = token.split(".")
            expected = _b64e(hmac.new(self._key, body.encode("ascii"), hashlib.sha256).digest())
            if not hmac.compare_digest(sig, expected):
                return None
            data = json.loads(_b64d(body))
            if data["exp"] < time.time():
                return None
            return str(data["u"])
        except (ValueError, TypeError, KeyError, AttributeError):
            return None


# -- brute-force protection ----------------------------------------------------------
class RateLimiter:
    """Blocks a key after too many *failures* inside a sliding time window."""

    def __init__(self, max_failures: int, window_seconds: float):
        self.max_failures = max_failures
        self.window = window_seconds
        self._events: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, key: str, now: float) -> Deque[float]:
        q = self._events[key]
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._trim(key, time.monotonic())) >= self.max_failures

    def failure(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            self._trim(key, now).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)
