"""Explicit, stopped-only conversion of a developer-style installed catalog.

Preparing never changes or removes the old installation. The bootstrap commits
its state only after health checks; cleanup is a separate post-commit action.
"""
from __future__ import annotations

import os
import shutil
import stat
import uuid
from pathlib import Path

from .controller import ReleaseController
from .store import ReleaseError, atomic_json, digest, no_links, read_json


def prepare(controller, name, revision):
    old = controller
    if old.store.installed or name != "production" or old.store.root.name != "store":
        raise ReleaseError("仅支持旧正式安装的显式迁移。")
    root = old.store.root.parent
    profile = old.profile(name)
    old.cas(profile, revision)
    old.require_stopped(profile)
    old.validate_config(profile)
    if len(old.list_profiles()) != 1:
        raise ReleaseError("旧安装包含多个实例，须先人工核对，未迁移。")
    for name_ in ("app", "data", ".installation"):
        if no_links(root / name_).exists():
            raise ReleaseError("新安装目录已存在，未覆盖任何数据；请核对未完成的迁移。")
    keep = list(dict.fromkeys(filter(None, [profile["release_id"], profile.get("previous_release_id")])))
    for release in keep:
        old.store.verify(release)
    backup = old.snapshot(profile)
    stage = no_links(root / (".migration-" + uuid.uuid4().hex))
    stage.mkdir()
    promoted = []
    try:
        meta = stage / ".installation"
        meta.mkdir()
        atomic_json(meta / "installation.json", {"format": "jev-installation-v2"})
        modern = ReleaseController(meta)
        for release in keep:
            source = old.store.release_root / release
            for path in source.rglob("*"):
                no_links(path)
            shutil.copytree(source, modern.store.release_root / release)
            modern.store.verify(release)
        source_data = old.data(profile)
        # Copy every non-runtime data file; SQLite snapshots include committed WAL.
        from ..cli import import_database
        target_data = stage / "data"
        target_data.mkdir()
        rows = []
        for source in source_data.rglob("*"):
            no_links(source)
            if not source.is_file():
                continue
            rel = source.relative_to(source_data)
            if source.name.endswith(("-wal", "-shm")) or source.name.startswith(".jev-"):
                continue
            target = target_data / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.suffix in {".db", ".sqlite", ".sqlite3"}:
                import_database(source, target)
            else:
                shutil.copyfile(source, target)
            rows.append({"path": rel.as_posix(), "sha256": digest(target)})
        modern.save(profile | {"last_backup": backup})
        modern.validate_config(profile)
        atomic_json(meta / "migration.json", {"format": 1, "old_store": str(old.store.root),
                    "profile": profile, "backup": backup, "copied_data": rows})
        # No overwrite. If promotion fails, roll back only our own newly moved paths.
        for name_ in ("app", "data", ".installation"):
            target = no_links(root / name_)
            if target.exists():
                raise ReleaseError("迁移目标在准备期间出现，未覆盖。")
            os.rename(stage / name_, target)
            promoted.append(target)
        return {"store": str(root / ".installation"), "backup": backup, "profile": profile}
    except BaseException:
        for target in reversed(promoted):
            os.rename(target, stage / target.name)
        raise
    finally:
        # Only our private staging tree; never remove existing installation data.
        if stage.exists() and stage.parent == root and stage.name.startswith(".migration-"):
            for path in stage.rglob("*"):
                no_links(path)
            if os.name == "nt":
                for path in stage.rglob("*"):
                    if path.is_file():
                        path.chmod(stat.S_IREAD | stat.S_IWRITE)
            shutil.rmtree(stage)


def finalize(controller):
    """Remove only old immutable programs; retain old metadata/data as recovery evidence."""
    if not controller.store.installed:
        raise ReleaseError("不是新版安装布局。")
    root = controller.store.root.parent
    state = read_json(root / "bootstrap-state.json", 65536)
    if state.get("layout_version") != 2:
        raise ReleaseError("新安装尚未提交，禁止清理旧程序。")
    migration_path = controller.store.root / "migration.json"
    if not migration_path.exists():
        return {"changed": False}
    migration = read_json(migration_path)
    old_root = no_links(root / "store")
    recovery = no_links(controller.store.root / "legacy-recovery")
    if old_root.exists():
        old = ReleaseController(old_root)
        with old.store.lock():
            if old.profile("production") != migration["profile"]:
                raise ReleaseError("旧安装身份已变化，保留旧程序。")
            old.require_stopped(old.profile("production"))
            for path in old_root.rglob("*"):
                no_links(path)
        if recovery.exists():
            raise ReleaseError("旧安装归档已存在，未覆盖。")
        os.rename(old_root, recovery)
    if recovery.exists():
        for name in ("releases", "objects"):
            path = no_links(recovery / name)
            if path.exists():
                if path.parent != recovery or recovery.parent != controller.store.root:
                    raise ReleaseError("清理路径越界。")
                for child in path.rglob("*"):
                    no_links(child)
                if os.name == "nt":
                    for child in path.rglob("*"):
                        if child.is_file():
                            child.chmod(stat.S_IREAD | stat.S_IWRITE)
                shutil.rmtree(path)
    atomic_json(migration_path, migration | {"recovery": str(recovery), "recovery_backup": str(recovery / Path(migration["backup"]).relative_to(root / "store"))})
    return {"changed": True, "recovery": str(recovery)}


def abandon(controller):
    if not controller.store.installed:
        raise ReleaseError("不是新安装。")
    root = controller.store.root.parent
    state = read_json(root / "bootstrap-state.json", 65536)
    if state.get("layout_version", 1) != 1:
        raise ReleaseError("安装已提交，拒绝撤销。")
    migration = read_json(controller.store.root / "migration.json")
    old = ReleaseController(root / "store")
    if old.profile("production") != migration["profile"]:
        raise ReleaseError("原安装身份已变化，未撤销。")
    controller.require_stopped(controller.profile("production"))
    recovery = no_links(root / ("failed-installation-" + uuid.uuid4().hex[:12]))
    paths = [no_links(root / name) for name in ("app", "data", ".installation")]
    for path in paths:
        for child in path.rglob("*"):
            no_links(child)
    recovery.mkdir()
    for path in paths:
        os.rename(path, recovery / path.name)
    return {"recovery": str(recovery)}
