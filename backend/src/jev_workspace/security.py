"""One username/password JWT authority for Web, modules and gateway applications."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import jwt
from fastapi import HTTPException, Request
from pwdlib import PasswordHash

COOKIE_NAME = "jev_jwt"
ALGORITHM = "HS256"
AUDIENCE = "jev-modules"
_HASHER = PasswordHash.recommended()
_DUMMY = _HASHER.hash(secrets.token_urlsafe(24))


PASSWORD_POLICY = "密码须为8～256字符，包含大写字母、小写字母、数字和符号，不能包含控制字符。"


def validate_password(password: str) -> None:
    # Keep the same ASCII categories as the Windows editor; whitespace is not a symbol.
    if (not isinstance(password, str) or not 8 <= len(password) <= 256
            or any(ord(c) < 32 or ord(c) == 127 for c in password)
            or not all(re.search(pattern, password) for pattern in
                       (r"[A-Z]", r"[a-z]", r"[0-9]", r"[!-/:-@\[-`{-~]"))):
        raise ValueError(PASSWORD_POLICY)


def hash_password(password: str) -> str:
    validate_password(password)
    return _HASHER.hash(password)


def verify_password(password: str, stored: str) -> bool:
    if not isinstance(password, str) or len(password) > 256:
        return False
    try:
        if stored.startswith("pbkdf2-sha256$"):
            _, iterations, salt, digest = stored.split("$")
            count = int(iterations)
            if not 100_000 <= count <= 2_000_000:
                return False
            actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), count)
            return hmac.compare_digest(actual.hex(), digest)
        return _HASHER.verify(password, stored)
    except (ValueError, TypeError):
        return False
    except Exception:  # noqa: BLE001 - secret/driver boundary must fail closed without leaking details
        return False


def _protect(value: str, decrypt=False) -> str:
    if os.name == "nt":
        from .core.kingdee.source_reader import protect_secret
        return protect_secret(value, decrypt=decrypt)
    return value


class IdentityFileError(ValueError):
    """Local identity is malformed or cannot be read. Never recreate it silently."""


class IdentityKeyError(ValueError):
    """An intact identity cannot unlock its signing key in this Windows context."""


def check_local_key(value):
    try:
        if not _protect(value['signing_key'], True):
            raise ValueError()
    except Exception:
        raise IdentityKeyError('当前 Windows 账户无法解开本机认证密钥。请使用原账户，或在系统设置中重置密码后再启动。') from None


class IdentityStore:
    """Host-owned identity, independent of optional business database availability."""
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.path = self.root / ".auth" / "identity.json"

    @contextmanager
    def lock(self):
        from .runtime import DeploymentGuard
        self.path.parent.mkdir(parents=True, exist_ok=True)
        guard = DeploymentGuard(name="JevWorkspace.Identity." + hashlib.sha256(str(self.root).encode()).hexdigest()[:20],
                                lock_path=self.path.parent / "identity.lock")
        if not guard.acquire():
            raise HTTPException(409, "认证配置正在更新，请重试。")
        try:
            yield
        finally:
            guard.release()

    def read(self, *, validate_key=True):
        try:
            value = json.loads(self.path.read_text(encoding='utf-8-sig'))
            if (value['schema'] != 1 or type(value['version']) is not int or value['version'] < 1
                    or not isinstance(value['revoked'], dict) or not isinstance(value['password_hash'], str)
                    or any(not isinstance(value[k], str) or not value[k] for k in ('username', 'issuer', 'signing_key'))):
                raise ValueError()
        except FileNotFoundError:
            return None
        except (OSError, KeyError, TypeError, ValueError, RecursionError):
            raise IdentityFileError('本机认证文件格式无效或不可读。请检查文件权限或从本机完整备份恢复，未覆盖原文件。') from None
        if validate_key:
            check_local_key(value)
        return value

    def check_start(self):
        """Read only. Let first startup create absent keys under the runtime account."""
        try:
            self.read()
        except (IdentityKeyError, IdentityFileError) as exc:
            raise HTTPException(409, 'identity_key_unavailable' if isinstance(exc, IdentityKeyError)
                                else 'identity_file_invalid') from None

    def write(self, value):
        from .releases.configuration import replace_bytes
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            self.path.parent.chmod(0o700)
        replace_bytes(self.path, json.dumps(value, ensure_ascii=False).encode("utf-8"))
        self.path.chmod(0o600)

    def initialize(self, *, validate_key=True):
        """One-time local migration. Never re-import retired settings over an identity."""
        from .releases.configuration import managed_edit, replace_bytes
        from .settings_api import configuration_lock, read_config
        config = self.root / "jev.env"
        with self.lock():
            value = self.read(validate_key=validate_key)
            if not config.exists():
                replace_bytes(config, b"JEV_CONFIG_VERSION=2\n")
            raw, saved = read_config(config)
            if value is None:
                password = saved.get("JEV_ADMIN_PASSWORD", os.getenv("JEV_ADMIN_PASSWORD", ""))
                legacy = saved.get("JEV_ADMIN_PASSWORD_HASH", os.getenv("JEV_ADMIN_PASSWORD_HASH", ""))
                if len(password) > 256 or any(c in password for c in "\r\n\x00"):
                    raise ValueError("旧管理员口令格式无效，请先通过本机维护流程修正，未创建身份。")
                value = {"schema": 1, "username": "admin", "password_hash": _HASHER.hash(password) if password else legacy,
                         "version": 1, "issuer": "jev:" + secrets.token_hex(16),
                         "signing_key": _protect(secrets.token_urlsafe(48)), "revoked": {}}
                self.write(value)
            retired = {"JEV_ADMIN_PASSWORD", "JEV_ADMIN_PASSWORD_HASH", "JEV_API_KEY", "JEV_DEV_AUTO_LOGIN",
                       "JEV_TOKEN_TTL_SECONDS", "JEV_ENABLE_LOCAL_KEY_EXPORT", "JEV_ADMIN_SESSION_SECONDS"}
            if any(key in saved for key in retired):
                with managed_edit(config), configuration_lock(config):
                    lines = raw.decode("utf-8-sig").splitlines()
                    lines = [line for line in lines if line.split("=", 1)[0].strip() not in retired]
                    replace_bytes(config, ("\n".join(lines) + "\n").encode("utf-8"))
            for key in retired:
                os.environ.pop(key, None)
            return value

    def view(self):
        value = self.initialize(validate_key=False)
        result = {"username": value["username"], "configured": bool(value["password_hash"]), "revision": value["version"]}
        try:
            check_local_key(value)
        except IdentityKeyError:
            result['recovery_required'] = True
        return result

    def reset(self, username: str, password: str, confirmation: str, revision: int):
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", username):
            raise ValueError("用户名须为1～64位字母、数字、点、下划线或连字符。")
        if password != confirmation:
            raise ValueError("两次输入的新密码不一致。")
        encoded = hash_password(password)
        with self.lock():
            value = self.read(validate_key=False)
            if value is None or value["version"] != revision:
                raise HTTPException(409, "认证配置已变化，请重新读取。")
            value.update(username=username, password_hash=encoded, version=revision + 1,
                         signing_key=_protect(secrets.token_urlsafe(48)), revoked={})
            self.write(value)
        return {"username": username, "configured": True, "revision": revision + 1, "tokens_revoked": True}


@dataclass(frozen=True)
class Session:
    csrf: str
    expires_at: float
    username: str = "admin"
    role: str = "admin"
    jti: str = ""
    app_id: str | None = None
    issued_at: float = 0
    principal_id: str | None = None


class JwtAuth:
    def __init__(self, store: IdentityStore, *, lifetime=1800, gateway=None, collection_accounts=None):
        if not 300 <= lifetime <= 86400:
            raise ValueError("JWT有效期必须为300～86400秒。")
        self.store, self.lifetime, self.gateway = store, lifetime, gateway
        self.collection_accounts = collection_accounts
        self.store.initialize()
        self._failures = {}
        self._lock = threading.RLock()

    def _account(self, username, identity):
        if username == identity["username"]:
            return {"password_hash": identity["password_hash"], "role": "admin", "version": identity["version"]}
        if username.startswith("collection:") and self.collection_accounts:
            try:
                account = self.collection_accounts().account(username)
                if account and account.get("role") == "collection" and account.get("principal_id") == username[11:]:
                    return account
            except Exception:  # noqa: BLE001 - optional module authority must fail closed
                return None
            return None
        if username.startswith("gateway:") and self.gateway:
            try:
                app = self.gateway().store.get("apps", username[8:])
                if app["enabled"] and app.get("password_hash"):
                    return {"password_hash": app["password_hash"], "role": "gateway", "version": app.get("password_version", 1), "app_id": app["id"]}
            except Exception:  # noqa: BLE001 - optional gateway must fail closed
                return None
        return None

    def login(self, username: str, password: str, peer: str):
        with self._lock:
            now = time.time()
            self._failures = {key: [t for t in values if now - t < 60] for key, values in self._failures.items()
                              if any(now - t < 60 for t in values)}
            recent = self._failures.setdefault(peer, [])
            if len(recent) >= 5 or sum(map(len, self._failures.values())) >= 30 or len(self._failures) > 4096:
                raise HTTPException(429, "登录尝试过多，请稍后再试。", headers={"Retry-After": "60"})
            identity = self.store.read()
            account = self._account(username, identity)
            valid = verify_password(password, account["password_hash"] if account else _DUMMY)
            if not account or not valid:
                recent.append(now)
                raise HTTPException(401, "用户名或密码错误。", headers={"WWW-Authenticate": "Bearer"})
            self._failures.pop(peer, None)
            if account["role"] == "admin" and identity["password_hash"].startswith("pbkdf2-"):
                with self.store.lock():
                    current = self.store.read()
                    if current["version"] != identity["version"]:
                        raise HTTPException(409, "密码已重置，请重新登录。")
                    current["password_hash"] = _HASHER.hash(password)
                    self.store.write(current)
            claims = {"iss": identity["issuer"], "aud": AUDIENCE, "sub": username,
                      "iat": int(now), "nbf": int(now), "exp": int(now) + self.lifetime,
                      "jti": secrets.token_urlsafe(24), "ver": identity["version"],
                      "av": account["version"], "v": 2}
            key = _protect(identity["signing_key"], True)
            token = jwt.encode(claims, key, algorithm=ALGORITHM)
            return token, self._compact_session(claims, account, key)

    def issue_admin_token(self, lifetime_seconds: int = 86400):
        """Mint a long-lived JWT for NX's shared token slot without replaying a password."""
        if type(lifetime_seconds) is not int or not 300 <= lifetime_seconds <= 86400:
            raise ValueError("NX令牌有效期必须为300～86400秒。")
        with self._lock:
            identity = self.store.read()
            if not identity or not identity.get("password_hash"):
                raise ValueError("尚未设置管理员口令，不能签发NX调用令牌。")
            account = self._account(identity["username"], identity)
            if not account or account.get("role") != "admin":
                raise ValueError("管理员身份不可用，不能签发NX调用令牌。")
            now = int(time.time())
            claims = {"iss": identity["issuer"], "aud": AUDIENCE, "sub": identity["username"],
                      "iat": now, "nbf": now, "exp": now + lifetime_seconds,
                      "jti": secrets.token_urlsafe(24), "ver": identity["version"],
                      "av": account["version"], "v": 2}
            key = _protect(identity["signing_key"], True)
            return jwt.encode(claims, key, algorithm=ALGORITHM), claims["exp"]

    @staticmethod
    def _compact_session(claims, account, key):
        # Derive CSRF independently from the signing key, never use jti or JWT as CSRF.
        import base64
        digest = hmac.new(key.encode(), ("jev-csrf-v2:" + claims["jti"]).encode(), hashlib.sha256).digest()
        csrf = base64.urlsafe_b64encode(digest[:24]).decode().rstrip("=")
        return Session(csrf, claims["exp"], claims["sub"], account["role"], claims["jti"],
                       account.get("app_id"), claims["iat"], account.get("principal_id"))

    @staticmethod
    def _session(data):
        return Session(data["csrf"], data["exp"], data["sub"], data["role"], data["jti"], data.get("app_id"), data["iat"])

    def get(self, token: str):
        if not token or len(token) > 4096:
            return None
        try:
            identity = self.store.read()
            key = _protect(identity["signing_key"], True)
            required = {"iss", "aud", "sub", "iat", "nbf", "exp", "jti", "ver"}
            claims = jwt.decode(token, key, algorithms=[ALGORITHM],
                                issuer=identity["issuer"], audience=AUDIENCE,
                                options={"require": sorted(required)})
            if claims["ver"] != identity["version"] or claims["jti"] in identity["revoked"]:
                return None
            account = self._account(claims["sub"], identity)
            if not account:
                return None
            if "v" in claims:
                # v2 resolves current role/app scope from the signed subject, not caller claims.
                if (type(claims["v"]) is not int or claims["v"] != 2
                        or set(claims) != required | {"av", "v"}
                        or type(claims["av"]) is not int or claims["av"] != account["version"]):
                    return None
                return self._compact_session(claims, account, key)
            # Existing v1 sessions retain their original CSRF and expiry across this update.
            if (claims["type"] != "access" or claims["role"] != account["role"]
                    or claims["account_ver"] != account["version"]
                    or claims.get("app_id") != account.get("app_id")):
                return None
            return self._session(claims)
        except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
            return None

    def validate_access_token(self, token):
        session = self.get(token)
        return bool(session and session.role == "admin")

    def token_clock(self, token):
        current = self.get(token)
        if not current:
            return None
        now = time.time()
        return SimpleNamespace(server_at=now, issued_at=current.issued_at, expires_at=current.expires_at,
                               remaining_seconds=max(0, int(current.expires_at - now)), ttl_seconds=int(current.expires_at - current.issued_at))

    def logout(self, token):
        current = self.get(token)
        if not current:
            return
        with self.store.lock():
            identity = self.store.read()
            identity["revoked"] = {k: v for k, v in identity["revoked"].items() if v > time.time()}
            identity["revoked"][current.jti] = current.expires_at
            self.store.write(identity)


def assert_same_origin(request: Request):
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "拒绝跨站管理请求。")
    origin = request.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme != request.url.scheme or parsed.netloc != request.url.netloc:
            raise HTTPException(403, "管理请求来源不匹配。")


def bearer_token(request):
    if "access_token" in request.query_params or "JEV-API-KEY" in request.headers:
        return None
    headers = request.headers.getlist("Authorization")
    if len(headers) != 1:
        return None
    scheme, _, value = headers[0].partition(" ")
    if scheme.lower() != "bearer" or not value or value != value.strip():
        return None
    return value


def request_session(request, *, allow_cookie=False):
    auth = getattr(request.app.state, "auth", None)
    if auth is None:
        raise HTTPException(503, "认证服务尚未就绪。")
    # An invalid header can never fall back to a valid browser cookie.
    token = bearer_token(request)
    if (allow_cookie and "authorization" not in request.headers and "access_token" not in request.query_params
            and "JEV-API-KEY" not in request.headers):
        token = request.cookies.get(COOKIE_NAME, "")
    return auth.get(token or ""), token


def require_management_session(request: Request, *, roles=("admin",)):
    current, _ = request_session(request, allow_cookie=True)
    if not current:
        raise HTTPException(401, "请使用用户名和密码登录。", headers={"WWW-Authenticate": "Bearer"})
    if current.role not in roles:
        raise HTTPException(403, "当前账户无管理权限。")
    assert_same_origin(request)
    if ("authorization" not in request.headers and request.method not in {"GET", "HEAD", "OPTIONS"}
            and not hmac.compare_digest(request.headers.get("X-JEV-CSRF", "").encode(), current.csrf.encode())):
        raise HTTPException(403, "管理请求缺少有效CSRF凭据。")
    return current


def require_admin(request: Request):
    return require_management_session(request)
