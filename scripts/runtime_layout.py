"""Resolve the internal Python runtime while retaining archived-release compatibility."""
from pathlib import Path


def runtime_executable(bundle: Path) -> Path:
    bundle = Path(bundle)
    current = bundle / "Runtime" / "jev-runtime.exe"
    if current.is_file():
        return current
    legacy = bundle / "jev-workspace.exe"
    if legacy.is_file():
        return legacy
    raise FileNotFoundError(f"JEV runtime not found under {bundle}")
