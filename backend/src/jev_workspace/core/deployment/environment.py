"""Small dependency-free .env loader for local and packaged Windows runs."""

from __future__ import annotations

import os
import secrets
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

_KEY_NAME = "JEV_API_KEY"
_CONFIG_FILE_NAME = "jev.env"
_LEGACY_CONFIG_FILE_NAME = "credentials.env"
# Compatibility is intentionally one-way: canonical code and generated files
# use JEV_* names; these aliases only let an older installation start once and
# migrate its settings without forcing a manual re-entry.
_LEGACY_ENV_NAMES = {
    "JEV_CONFIG_FILE": ("JEV_IDCARD_KEY_FILE",),
    "JEV_HOST": ("JEV_IDCARD_HOST",),
    "JEV_PORT": ("JEV_IDCARD_PORT",),
    "JEV_PERSIST_UPLOADS": ("JEV_IDCARD_PERSIST_UPLOADS",),
    "JEV_MODEL_DIR": ("JEV_IDCARD_MODEL_DIR",),
    "JEV_TOKEN_TTL_SECONDS": ("JEV_IDCARD_TOKEN_TTL_SECONDS",),
    "JEV_ENABLE_LOCAL_KEY_EXPORT": ("JEV_IDCARD_ENABLE_LOCAL_KEY_EXPORT",),
    "JEV_ALLOW_LAN_REVIEW": ("JEV_IDCARD_ALLOW_LAN_REVIEW",),
    "JEV_OCR_THREADS": ("JEV_IDCARD_OCR_THREADS",),
}
_LEGACY_NAME_MAP = {legacy: canonical for canonical, names in _LEGACY_ENV_NAMES.items() for legacy in names}
_KEY_LOCK = threading.RLock()


def _env_value(name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value is not None and value.strip():
        return value
    for legacy in _LEGACY_ENV_NAMES.get(name, ()):
        value = os.getenv(legacy)
        if value is not None and value.strip():
            return value
    return default


def config_file() -> Path:
    """Return the editable JEV-level configuration file.

    The file stores the JEV API key and deployment constants such as host and
    port. It deliberately stays outside SQLite so operators can update runtime
    settings without editing task data.
    """
    override = _env_value("JEV_CONFIG_FILE").strip()
    if override:
        path = Path(override)
        if not path.is_absolute():
            raise ValueError("JEV_CONFIG_FILE 必须是绝对路径。")
        return path
    if getattr(sys, "frozen", False):
        return runtime_root() / _CONFIG_FILE_NAME
    base = (
        Path(os.environ["LOCALAPPDATA"])
        if os.getenv("LOCALAPPDATA")
        else Path.home() / ".local/share"
    )
    return base / "jev-workspace" / _CONFIG_FILE_NAME


def api_key_file() -> Path:
    """Backward-compatible function name; the file now stores JEV config."""
    return config_file()


def _legacy_config_file() -> Path:
    if getattr(sys, "frozen", False):
        return runtime_root() / _LEGACY_CONFIG_FILE_NAME
    base = (
        Path(os.environ["LOCALAPPDATA"])
        if os.getenv("LOCALAPPDATA")
        else Path.home() / ".local/share"
    )
    return base / "jev-workspace" / _LEGACY_CONFIG_FILE_NAME


def _normalise_config_lines(path: Path) -> list[str]:
    lines = []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        if "=" not in raw:
            lines.append(raw)
            continue
        name, value = raw.split("=", 1)
        canonical = _LEGACY_NAME_MAP.get(name.strip(), name.strip())
        lines.append(f"{canonical}={value}")
    return lines


def _is_bootstrap_config(path: Path) -> bool:
    if not path.is_file():
        return False
    return any(line.strip() == "JEV_CONFIG_VERSION=1" for line in path.read_text(encoding="utf-8-sig").splitlines())


def _read_key(path: Path) -> str | None:
    if not path.exists():
        return None
    values = set()
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        if "=" not in raw or raw.split("=", 1)[0].strip() != _KEY_NAME:
            continue
        value = raw.split("=", 1)[1].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        values.add(_validate_key(value))
    if len(values) > 1:
        raise ValueError("配置中有多个不同的长期 Key，请人工确认后导入。")
    return next(iter(values), None)


def _validate_key(value: str) -> str:
    if (
        not value
        or len(value) > 512
        or any(ord(c) < 33 or ord(c) > 126 for c in value)
        or value == "replace-with-a-long-random-secret"
    ):
        raise ValueError("长期 Key 为空、格式无效或仍是示例值，请检查配置。")
    return value


def service_api_key() -> str:
    """Return the single unified Jev long-term key."""
    return os.getenv(_KEY_NAME, "").strip()


@contextmanager
def _locked_key(path: Path):
    """Serialize first creation/rotation across service and CLI processes."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _KEY_LOCK, path.with_name(path.name + ".lock").open("a+b") as lock:
        if lock.seek(0, 2) == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt

            deadline = time.monotonic() + 3
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise OSError("长期 Key 配置正在使用，请稍后重试。") from None
                    time.sleep(0.05)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def runtime_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[4]


def load_environment_file(path: Path | None = None) -> Path:
    """Load editable JEV constants without overriding explicit process values."""
    environment_file = path or config_file()
    legacy_source = None
    if path is None and not environment_file.is_file():
        legacy = _legacy_config_file()
        if legacy.is_file():
            environment_file = legacy
            legacy_source = legacy
        else:
            legacy = runtime_root() / ".env"
            if legacy.is_file():
                environment_file = legacy
                legacy_source = legacy
    if not environment_file.is_file():
        return environment_file
    raw_lines = _normalise_config_lines(environment_file) if legacy_source else environment_file.read_text(encoding="utf-8-sig").splitlines()
    for raw_line in raw_lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if name and not os.getenv(name):
            os.environ[name] = value
    return environment_file


def set_environment_value(path: Path, name: str, value: str) -> None:
    """Upsert one simple KEY=VALUE entry, preserving unrelated local settings."""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else []
    replaced = False
    output: list[str] = []
    for line in lines:
        if "=" in line and line.split("=", 1)[0].strip() == name:
            if not replaced:
                output.append(f"{name}={value}")
                replaced = True
        else:
            output.append(line)
    if not replaced:
        output.append(f"{name}={value}")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8-sig", dir=path.parent, prefix=".jev-config-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write("\n".join(output) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    os.environ[name] = value


def _ensure_config_header(path: Path) -> None:
    if path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text("JEV_CONFIG_VERSION=1\n", encoding="utf-8-sig")


def ensure_api_key(path: Path | None = None) -> str:
    """Persist once; saved key wins over stale env variables or release-local files."""
    target = path if path is not None else api_key_file()
    with _locked_key(target):
        if path is None and not target.exists():
            legacy = _legacy_config_file()
            if legacy.is_file():
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                target.write_text("\n".join(_normalise_config_lines(legacy)) + "\n", encoding="utf-8-sig")
        saved = _read_key(target)
        if saved:
            os.environ[_KEY_NAME] = saved
            return saved
        if path is None and target.exists() and not _is_bootstrap_config(target):
            raise ValueError("JEV 配置已存在但缺少长期 Key，请导入原配置或手动更新。")
        current = service_api_key()
        if not current:
            current = _read_key(runtime_root() / ".env") if path is None else None
        value = _validate_key(current) if current else secrets.token_urlsafe(32)
        if path is None:
            _ensure_config_header(target)
        set_environment_value(target, _KEY_NAME, value)
        return value


def rotate_api_key(path: Path | None = None) -> str:
    """Explicit user action only. Caller must stop the API service before rotating."""
    target = path if path is not None else api_key_file()
    with _locked_key(target):
        value = secrets.token_urlsafe(32)
        if path is None:
            _ensure_config_header(target)
        set_environment_value(target, _KEY_NAME, value)
        return value


def import_api_key(source: Path, path: Path | None = None) -> str:
    """Import only an existing credential, not the old file's other settings."""
    value = _read_key(source)
    if value is None:
        raise ValueError("所选配置中没有长期 Key。")
    target = path if path is not None else api_key_file()
    with _locked_key(target):
        if path is None:
            _ensure_config_header(target)
        set_environment_value(target, _KEY_NAME, value)
    return value
