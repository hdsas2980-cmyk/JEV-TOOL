"""Short-lived, in-memory access tokens for the Nx server-to-server API."""

from __future__ import annotations

import hashlib
import math
import os
import secrets
import threading
import time
from dataclasses import dataclass

_DEFAULT_TTL_SECONDS = 600
_MIN_TTL_SECONDS = 60
_MAX_TTL_SECONDS = 3600


def get_nx_token_ttl_seconds() -> int:
    """Read a bounded token lifetime from the service environment."""
    raw_value = os.getenv("JEV_TOKEN_TTL_SECONDS", str(_DEFAULT_TTL_SECONDS))
    try:
        ttl_seconds = int(raw_value)
    except ValueError:
        return _DEFAULT_TTL_SECONDS
    return min(max(ttl_seconds, _MIN_TTL_SECONDS), _MAX_TTL_SECONDS)


@dataclass(frozen=True)
class IssuedAccessToken:
    """The only point at which the raw short-lived token is available."""

    value: str
    expires_in: int


@dataclass(frozen=True)
class TokenClock:
    """Non-secret timing information for one issued token."""

    server_at: float
    issued_at: float
    expires_at: float
    remaining_seconds: int
    ttl_seconds: int


class NxAccessTokenService:
    """Issues opaque bearer tokens without persisting raw secrets or tokens to disk.

    Tokens are intentionally process-local. A service restart invalidates every issued
    token, which is appropriate for the single-process V1 deployment. A multi-worker
    production deployment needs a shared token store or a separate identity provider.
    """

    def __init__(self, *, ttl_seconds: int | None = None) -> None:
        self._ttl_seconds = ttl_seconds if ttl_seconds is not None else get_nx_token_ttl_seconds()
        self._active_digests: dict[str, float] = {}
        self._lock = threading.Lock()

    def issue(self) -> IssuedAccessToken:
        value = secrets.token_urlsafe(32)
        expires_at = time.time() + self._ttl_seconds
        with self._lock:
            self._remove_expired_locked()
            self._active_digests[self._digest(value)] = expires_at
        return IssuedAccessToken(value=value, expires_in=self._ttl_seconds)

    def validate_access_token(self, value: str) -> bool:
        return self.token_clock(value) is not None

    def token_clock(self, value: str) -> TokenClock | None:
        """Return remaining lifetime without exposing the raw token or its digest."""
        if not value or len(value) > 512 or value != value.strip():
            return None
        digest = self._digest(value)
        with self._lock:
            self._remove_expired_locked()
            expires_at = self._active_digests.get(digest)
            if expires_at is None:
                return None
            now = time.time()
            return TokenClock(
                server_at=now,
                issued_at=expires_at - self._ttl_seconds,
                expires_at=expires_at,
                remaining_seconds=max(0, math.ceil(expires_at - now)),
                ttl_seconds=self._ttl_seconds,
            )

    @staticmethod
    def _digest(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _remove_expired_locked(self) -> None:
        now = time.time()
        expired = [
            digest for digest, expires_at in self._active_digests.items() if expires_at <= now
        ]
        for digest in expired:
            del self._active_digests[digest]
