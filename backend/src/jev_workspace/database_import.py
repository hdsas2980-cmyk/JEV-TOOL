"""Explicit local core-database recovery, with read-only preview and backup."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from . import data_management as dm
from .settings_api import configuration_lock, read_config


def integration_counts(path):
    if not path.is_file():
        return {"sources": 0, "targets": 0, "tasks": 0, "available": True}
    try:
        with closing(dm.open_read(path)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='kingdee_settings' AND type='table'").fetchone():
                return {"sources": 0, "targets": 0, "tasks": 0, "available": True}
            names = [row[0] for row in db.execute("SELECT name FROM kingdee_settings")]
        return {"sources": sum(name.startswith("source:") for name in names),
                "targets": sum(name.startswith("integration-target:") for name in names),
                "tasks": sum(name.startswith("integration-config:") for name in names), "available": True}
    except (sqlite3.Error, OSError):
        return {"available": False, "message": "无法只读检查当前集成数据，请核对数据库。"}


def fingerprint(path):
    if not path.is_file():
        return "absent"
    with closing(dm.open_read(path)) as db:
        db.execute("BEGIN")
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise dm.DataError("数据库完整性检查失败，未导入。")
        schemas = db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        result = []
        for name, sql in schemas:
            columns = [row[1] for row in db.execute("PRAGMA table_info(" + dm.quote(name) + ")")]
            order = ",".join(dm.quote(column) for column in columns)
            result.append((name, sql, dm._row_digest(db.execute("SELECT * FROM " + dm.quote(name) + " ORDER BY " + order))))
        return hashlib.sha256(json.dumps(result, ensure_ascii=False).encode()).hexdigest()


def source_path(root, value):
    from .releases.store import no_links
    if not isinstance(value, str) or not value or not Path(value).is_absolute():
        raise dm.DataError("请选择已有 JEV 核心数据库的绝对路径。")
    path = no_links(Path(value))
    if not path.is_file() or path == dm.safe_path(root, "sqlite.db"):
        raise dm.DataError("请选择其他安装或备份中的 JEV 核心数据库，不可选择当前库。")
    with closing(dm.open_read(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='kingdee_settings'").fetchone():
            raise dm.DataError("所选文件不是 JEV 核心数据库。")
        columns = {row[1] for row in db.execute("PRAGMA table_info(kingdee_settings)")}
        if not {"name", "value_json"} <= columns or not dm.unified(path.parent) or path.name != "sqlite.db":
            # Selecting an arbitrary cache or a split legacy DB would silently lose modules.
            raise dm.DataError("请选择统一存储的 sqlite.db；分模块旧库请先在原安装中整理为核心库/缓存库。")
    return path


def preview(root, payload):
    root = Path(root).resolve()
    raw, saved = read_config(root / "jev.env")
    if saved.get("JEV_STORAGE_ENGINE", "sqlite") != "sqlite":
        raise dm.DataError("当前运行于外部数据库，请使用外部库备份/恢复，不可用 SQLite 覆盖。")
    source = source_path(root, payload.get("path"))
    return {"path": str(source), "source_fingerprint": fingerprint(source),
            "current_fingerprint": fingerprint(dm.safe_path(root, "sqlite.db")),
            "expected_revision": hashlib.sha256(raw).hexdigest(),
            "incoming": integration_counts(source), "current": integration_counts(dm.safe_path(root, "sqlite.db")),
            "cache_retained": True}


def import_core(root, payload):
    from .runtime import service_guard
    root = Path(root).resolve()
    guard = service_guard(root)
    if not guard.acquire():
        raise dm.DataError("请先停止当前安装的 JEV 服务，再导入数据库。")
    staging = None
    try:
        with dm.data_lock(root), configuration_lock(root / "jev.env"):
            checked = preview(root, payload)
            for key in ("source_fingerprint", "current_fingerprint", "expected_revision"):
                if checked[key] != payload.get(key):
                    raise dm.DataError("来源、当前库或配置在预览后已变化，请重新选择并核对；未导入。")
            staging = dm.safe_path(root, ".jev-import-" + uuid.uuid4().hex)
            staging.mkdir()
            dm.snapshot(Path(checked["path"]), staging / "sqlite.db")
            if fingerprint(staging / "sqlite.db") != checked["source_fingerprint"]:
                raise dm.DataError("来源库在复制期间已变化，请重新预览。")
            dm._upgrade_unified_sqlite(staging)
            target = dm.safe_path(root, "sqlite.db")
            before = dm._backup(root, True, "before-import") if any(dm.safe_path(root, name).exists() for name in dm.FILES) else None
            if target.exists():
                with closing(dm.sqlite_connect(target, timeout=2)) as db:
                    busy, _, _ = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                    if busy or db.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
                        raise dm.DataError("当前库仍被占用，未导入。")
            os.replace(staging / "sqlite.db", target)
            return {"imported": True, "integration": integration_counts(target), "backup": before,
                    "cache_retained": True, "source_retained": True}
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(dm.safe_path(root, staging.name))
        guard.release()
