"""Deployment-local, editable admin password; no bootstrap TXT for new installs."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from jev_workspace.core.deployment.environment import set_environment_value

from .security import hash_password, verify_password

PASSWORD_KEY = "JEV_ADMIN_PASSWORD"
_LEGACY_HEADER = "JEV工作台首次管理员登录密码（仅供本机保管）："


def _file_password(config_file: Path) -> str | None:
    # The deployment file is authoritative, including after an in-process restart.
    # Do not inherit a previous lifespan's generated password over an edited file.
    result = None
    if config_file.is_file():
        for raw in config_file.read_text(encoding="utf-8-sig").splitlines():
            if raw.lstrip().startswith("#") or "=" not in raw:
                continue
            key, value = raw.split("=", 1)
            if key.strip() != PASSWORD_KEY:
                continue
            value = value.strip()
            if value[:1] in {"'", '"'}:
                if len(value) < 2 or value[-1] != value[0]:
                    raise ValueError("JEV_ADMIN_PASSWORD引号未闭合；口令必须写在同一行。")
                value = value[1:-1]
            result = value
    return result


def _checked_hash(password: str) -> str:
    if not 12 <= len(password) <= 256 or any(c in password for c in "\r\n\x00"):
        # Never include a password or configuration line in startup errors.
        raise ValueError("JEV_ADMIN_PASSWORD必须为12～256字符，且不能包含换行或空字符。")
    return hash_password(password)


def _legacy_initial_password(config_file: Path, legacy_hash: str) -> str | None:
    bootstrap = config_file.parent / "admin-first-login.txt"
    try:
        lines = bootstrap.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return None
    if len(lines) != 2 or lines[0] != _LEGACY_HEADER:
        return None
    password = lines[1]
    if not 12 <= len(password) <= 256 or "\x00" in password:
        return None
    # A stale bootstrap must never silently reset a subsequently changed password.
    if legacy_hash and not verify_password(password, legacy_hash):
        return None
    return password


def load_admin_password_hash(config_file: Path) -> str:
    """Use env plaintext first, migrate known legacy passwords, keep hash-only installs."""
    saved = _file_password(config_file)
    password = saved if saved is not None else os.getenv(PASSWORD_KEY, "")
    if password:
        return _checked_hash(password)

    legacy_hash = os.getenv("JEV_ADMIN_PASSWORD_HASH", "").strip()
    password = _legacy_initial_password(config_file, legacy_hash)
    if password is None and legacy_hash:
        # Irreversible hashes cannot be converted to plaintext. Keep the old login
        # until the administrator supplies JEV_ADMIN_PASSWORD in this deployment.
        return legacy_hash
    if password is None:
        password = secrets.token_urlsafe(24)
    password_hash = _checked_hash(password)
    # Quote to preserve literal spaces/#/$/quotes when upgrading a legacy password.
    # The shared writer atomically replaces the file and preserves unrelated keys.
    set_environment_value(config_file, PASSWORD_KEY, '"' + password + '"')
    os.environ[PASSWORD_KEY] = password
    return password_hash
