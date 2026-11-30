"""Keep editable env and managed identity in one local transaction.

This adapter is used by both HTTP and desktop settings, never by an alternate
GUI-only writer. Immutable release identity and user settings remain separate.
"""
from __future__ import annotations

import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .controller import ReleaseController
from .store import ReleaseError, digest, no_links


def binding(path: Path):
    path = Path(path).absolute()
    folder = path.parent.parent
    if path.parent.name != "data" or folder.parent.name != "profiles":
        return None
    if not (folder / "profile.json").exists():
        raise ReleaseError("受管数据目录缺少配置身份，未修改。")
    no_links(path)
    controller = ReleaseController(folder.parent.parent)
    profile = controller.profile(folder.name)
    if controller.data(profile) != path.parent:
        raise ReleaseError("受管配置路径不一致。")
    return controller, profile


def replace_bytes(path, raw):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".jev-settings-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


@contextmanager
def managed_edit(path: Path):
    from fastapi import HTTPException
    try:
        with _managed_edit(path):
            yield
    except ReleaseError as exc:
        raise HTTPException(409, str(exc)) from exc


@contextmanager
def _managed_edit(path: Path):
    managed = binding(path)
    if managed is None:
        yield
        return
    controller, initial = managed
    with controller.store.lock():
        profile = controller.profile(initial["name"])
        controller.validate_config(profile)
        before = path.read_bytes()
        try:
            yield
            controller.validate_config(profile, hash_check=False)
            new_hash = digest(path)
            if new_hash != profile["config_hash"]:
                controller.save(profile | {"config_hash": new_hash, "revision": profile["revision"] + 1})
        except BaseException:
            if path.read_bytes() != before:
                replace_bytes(path, before)
            raise


def accept_configuration(path: Path, expected_revision):
    """Explicit local recovery only; never silently trust an out-of-band edit."""
    from ..settings_api import configuration_lock, configuration_view

    managed = binding(path)
    if managed is None:
        raise ReleaseError("当前安装不使用受管配置。")
    controller, initial = managed
    with controller.store.lock(), configuration_lock(path):
        profile = controller.profile(initial["name"])
        if digest(path) != expected_revision:
            raise ReleaseError("配置已变化，请重新读取并核对后再接纳。")
        controller.acknowledge(profile["name"], profile["revision"], expected_revision)
        return configuration_view(path, desktop=True)
