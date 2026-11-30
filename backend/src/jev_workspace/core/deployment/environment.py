"""Small dependency-free .env loader for local and packaged Windows runs."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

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
    "JEV_ALLOW_LAN_REVIEW": ("JEV_IDCARD_ALLOW_LAN_REVIEW",),
    "JEV_OCR_THREADS": ("JEV_IDCARD_OCR_THREADS",),
}
_LEGACY_NAME_MAP = {legacy: canonical for canonical, names in _LEGACY_ENV_NAMES.items() for legacy in names}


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

    The file stores deployment constants such as host and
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
