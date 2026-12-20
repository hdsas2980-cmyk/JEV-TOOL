"""Keep editable env and managed identity in one local transaction.

This adapter owns desktop host settings only. Web module settings are stored
in the core database. Immutable program identity stays separate.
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
    marker = folder / ".installation" / "installation.json"
    if path.parent.name == "data" and marker.is_file():
        no_links(path)
        controller = ReleaseController(marker.parent)
        profile = controller.profile("production")
        if controller.data(profile) != path.parent:
            raise ReleaseError("安装数据目录不一致。")
        return controller, profile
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
def managed_edit(path: Path, *, accept_revision=None):
    from fastapi import HTTPException
    try:
        with _managed_edit(path, accept_revision=accept_revision):
            yield
    except ReleaseError as exc:
        raise HTTPException(409, str(exc)) from exc


@contextmanager
def _managed_edit(path: Path, *, accept_revision=None):
    managed = binding(path)
    if managed is None:
        yield
        return
    controller, initial = managed
    with controller.store.lock():
        profile = controller.profile(initial["name"])
        recovering = accept_revision is not None
        if recovering:
            if not controller.store.installed or profile["test_only"] or digest(path) != accept_revision:
                raise ReleaseError("配置文件已改变，请重新读取后保存。")
            controller.require_stopped(profile)
            controller.snapshot(profile)
            if digest(path) != accept_revision:
                raise ReleaseError("配置文件已改变，请重新读取后保存。")
        else:
            original_mode = controller.validate_config(profile)
        before = path.read_bytes()
        try:
            yield
            if recovering:
                proposed = controller.copied_profile(profile)
                controller.validate_config(proposed, hash_check=False)
                controller.save(proposed | {"config_hash": digest(path), "revision": profile["revision"] + 1})
                return
            from .controller import env_values
            values = env_values(path)
            proposed = profile | {"host": values.get("JEV_HOST"), "port": int(values.get("JEV_PORT", "0"))}
            if values.get("JEV_DEPLOYMENT_PROFILE", "production") != original_mode:
                controller.require_stopped(profile)
            if proposed["host"] != profile["host"] or proposed["port"] != profile["port"]:
                # Revert the proposed bytes while checking the original live identity.
                proposed_raw = path.read_bytes()
                replace_bytes(path, before)
                controller.require_stopped(profile)
                controller.validate_address(proposed["host"], proposed["port"], profile["test_only"])
                if any(p.get("name") != profile["name"] and p.get("port") == proposed["port"] for p in controller.list_profiles()):
                    raise ReleaseError("端口已分配给另一个运行配置。")
                controller.snapshot(profile)
                replace_bytes(path, proposed_raw)
            controller.validate_config(proposed, hash_check=False)
            new_hash = digest(path)
            if new_hash != profile["config_hash"]:
                controller.save(proposed | {"config_hash": new_hash, "revision": profile["revision"] + 1})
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
