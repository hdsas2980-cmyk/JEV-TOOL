"""Local admin sessions are deliberately separate from NX machine credentials."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

COOKIE_NAME = "jev_admin_session"


def hash_password(password: str) -> str:
    if not 12 <= len(password) <= 256:
        raise ValueError("管理密码长度必须为12～256字符。")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000)
    return f"pbkdf2-sha256$600000${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt, digest = stored.split("$")
        count = int(iterations)
        if algorithm != "pbkdf2-sha256" or not 100_000 <= count <= 2_000_000:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), count)
        return hmac.compare_digest(actual.hex(), digest)
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class Session:
    csrf: str
    expires_at: float


class AdminSessions:
    def __init__(self, password_hash: str, *, lifetime: int = 28800):
        self.password_hash = password_hash
        self.lifetime = lifetime
        self._sessions: dict[str, Session] = {}
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.RLock()

    def login(self, password: str, peer: str) -> tuple[str, Session]:
        with self._lock:
            now = time.monotonic()
            self._failures = {key: [t for t in values if now - t < 60]
                              for key, values in self._failures.items() if any(now - t < 60 for t in values)}
            recent = self._failures.setdefault(peer, [])
            if len(recent) >= 5 or len(self._failures) > 4096:
                raise HTTPException(429, "登录尝试过多，请稍后再试。")
            if not verify_password(password, self.password_hash):
                recent.append(now)
                raise HTTPException(401, "管理员密码错误。")
            self._failures.pop(peer, None)
            self._sessions = {key: value for key, value in self._sessions.items() if value.expires_at > now}
            if len(self._sessions) >= 100:
                raise HTTPException(429, "管理会话过多，请先退出旧会话。")
            return self._issue_session_locked(now)

    def dev_login(self) -> tuple[str, Session]:
        """Create a local development session without accepting a password."""
        with self._lock:
            now = time.monotonic()
            self._sessions = {key: value for key, value in self._sessions.items() if value.expires_at > now}
            if len(self._sessions) >= 100:
                raise HTTPException(429, "管理会话过多，请先退出旧会话。")
            return self._issue_session_locked(now)

    def _issue_session_locked(self, now: float) -> tuple[str, Session]:
        token = secrets.token_urlsafe(32)
        session = Session(secrets.token_urlsafe(32), now + self.lifetime)
        self._sessions[hashlib.sha256(token.encode()).hexdigest()] = session
        return token, session

    def get(self, token: str) -> Session | None:
        with self._lock:
            key = hashlib.sha256(token.encode()).hexdigest()
            session = self._sessions.get(key)
            if session and session.expires_at <= time.monotonic():
                self._sessions.pop(key, None)
                return None
            return session

    def logout(self, token: str):
        with self._lock:
            self._sessions.pop(hashlib.sha256(token.encode()).hexdigest(), None)


def assert_same_origin(request: Request):
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "拒绝跨站管理请求。")
    origin = request.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme != request.url.scheme or parsed.netloc != request.url.netloc:
            raise HTTPException(403, "管理请求来源不匹配。")


def require_admin(request: Request) -> Session:
    auth = getattr(request.app.state, "admin_sessions", None)
    if auth is None:
        raise HTTPException(503, "管理服务尚未就绪。")
    session = auth.get(request.cookies.get(COOKIE_NAME, ""))
    if not session:
        raise HTTPException(401, "请先登录JEV工作台。")
    assert_same_origin(request)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        supplied = request.headers.get("X-JEV-CSRF", "")
        if not hmac.compare_digest(supplied.encode(), session.csrf.encode()):
            raise HTTPException(403, "管理请求缺少有效的CSRF凭据，请刷新后重试。")
    return session
