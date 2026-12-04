"""Desktop-maintained runtime module configuration in the existing unified repository.

Env values are a one-time migration input, never a second editable owner.
The record uses the repository's transactional compare-and-put on all engines.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

from fastapi import HTTPException

from .collection.activity import collection_work
from .core.kingdee.source_reader import protect_secret
from .settings_api import (
    EDITABLE_MODULE_SPECS,
    MODULE_GROUPS,
    MODULE_SPECS,
    read_config,
    validate_values,
)

RECORD = "workspace-module-settings-v1"
LEGACY_ALIASES = {"JEV_DINGTALK_APP_KEY": ("DINGTALK_CLIENT_ID", "DINGTALK_APP_KEY"),
                  "JEV_DINGTALK_APP_SECRET": ("DINGTALK_CLIENT_SECRET", "DINGTALK_APP_SECRET")}


def revision(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _encode(values):
    return {key: ({"dpapi": protect_secret(value)} if MODULE_SPECS[key]["kind"] == "secret" and value else value)
            for key, value in values.items()}


def _decode(record):
    values, unavailable = {}, []
    for key, spec in MODULE_SPECS.items():
        value = record.get("values", {}).get(key, spec["default"])
        if isinstance(value, dict):
            try:
                value = protect_secret(value["dpapi"], decrypt=True)
            except (ValueError, KeyError, OSError):
                value = ""
                unavailable.append(key)
        values[key] = value
    return values, unavailable


def migrate_modules(store, config_file, effective=None):
    current = store.setting(RECORD)
    if current is not None:
        return current
    raw, legacy = read_config(config_file)
    # Explicit startup values seed old installs; database values win thereafter.
    defaults = {key: os.getenv(key, spec["default"]) for key, spec in MODULE_SPECS.items()}
    for key, aliases in LEGACY_ALIASES.items():
        if not legacy.get(key) and not defaults.get(key):
            defaults[key] = next((legacy.get(alias) or os.getenv(alias) for alias in aliases if legacy.get(alias) or os.getenv(alias)), "")
    defaults.update(effective or {})
    defaults.update({key: value for key, value in legacy.items() if key in MODULE_SPECS})
    checked, _ = validate_values({}, defaults, MODULE_SPECS)
    record = {"format": 1, "values": _encode(checked), "migration": {
        "env_sha256": hashlib.sha256(raw).hexdigest(), "imported_keys": sorted(set(legacy) & MODULE_SPECS.keys())}}
    try:
        store.compare_and_put_setting(RECORD, None, record)
    except ValueError:
        current = store.setting(RECORD)
        if current is None:
            raise
        return current
    return record


def module_view(store, effective=None):
    record = store.setting(RECORD)
    if record is None:
        raise HTTPException(503, "模块配置尚未初始化。")
    items = []
    _, unavailable = _decode(record)
    for key, spec in EDITABLE_MODULE_SPECS.items():
        secret = spec["kind"] == "secret"
        value = record["values"].get(key, spec["default"])
        item = {"key": key, **spec, "secret": secret, "configured": bool(value), "restart_required": True}
        if not secret:
            item.update(value=value, effective_value=(effective or {}).get(key))
        if key in unavailable:
            item.update(reentry_required=True, help="无法解密，请在当前机器重新输入并保存。")
        items.append(item)
    return {"revision": revision(record), "items": items, "groups": [group for group in MODULE_GROUPS if group["key"] != "attendance"],
            "storage": "core_database", "save_effect": "restart_required", "unavailable_secrets": unavailable}


@collection_work
def save_modules(store, payload, *, config_file):
    current = store.setting(RECORD)
    if current is None or revision(current) != payload.expected_revision:
        raise HTTPException(409, "模块配置已变化，请重新读取后保存。")
    if any(key.startswith(("JEV_DINGTALK_", "JEV_ATTENDANCE_")) for key in payload.values):
        raise HTTPException(422, "旧考勤参数已退役，请在采集服务管理钉钉应用和任务。")
    updates, _ = validate_values({}, payload.values, EDITABLE_MODULE_SPECS)
    # Development profiles are intentionally isolated even after env migration.
    from .releases.configuration import binding
    managed = binding(config_file)
    if managed and managed[1]["test_only"]:
        restricted = {"JEV_GATEWAY_ALLOW_WRITES", "JEV_OCR_WARMUP", "JEV_ATTENDANCE_SCHEDULER_ENABLED", "JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP"}
        if any(updates.get(key) == "true" for key in restricted):
            raise HTTPException(422, "测试实例禁止启用自动采集、预热或网关写入。")
    changed = current | {"values": current["values"] | _encode(updates)}
    try:
        store.compare_and_put_setting(RECORD, current, changed)
    except ValueError as exc:
        raise HTTPException(409, "模块配置已被其他操作修改，请重新读取。") from exc
    return {"restart_required": True, "updated_keys": sorted(updates), "message": "模块参数已保存到数据库，重启服务后生效。"}


def activate_modules(store, settings):
    seeds = {"JEV_OCR_WARMUP": str(settings.warmup_ocr).lower(),
             "JEV_GATEWAY_ENABLED": str(settings.gateway_enabled).lower(),
             "JEV_GATEWAY_ALLOW_WRITES": str(settings.gateway_allow_writes).lower()}
    record = migrate_modules(store, settings.config_file, seeds)
    values, unavailable = _decode(record)
    from .releases.configuration import binding
    managed = binding(settings.config_file)
    if managed and managed[1]["test_only"]:
        for key in ("JEV_GATEWAY_ALLOW_WRITES", "JEV_OCR_WARMUP", "JEV_ATTENDANCE_SCHEDULER_ENABLED", "JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP"):
            values[key] = "false"
    from .collection.ownership import legacy_transferred
    if legacy_transferred(store):
        values["JEV_ATTENDANCE_SCHEDULER_ENABLED"] = "false"
        values["JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP"] = "false"
    if unavailable:
        values["JEV_ATTENDANCE_SCHEDULER_ENABLED"] = "false"
        values["JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP"] = "false"
    # Adapter for existing headless services. Only the DB is persistent authority.
    for aliases in LEGACY_ALIASES.values():
        for alias in aliases:
            os.environ.pop(alias, None)
    # Retired attendance delivery parameters never become effective, even from an old env.
    for key in tuple(os.environ):
        if key.startswith("JEV_NX_ATTENDANCE_"):
            os.environ.pop(key, None)
    # Keep legacy values in storage for explicit migration, never activate them.
    for key in tuple(os.environ):
        if key.startswith(("JEV_DINGTALK_", "JEV_ATTENDANCE_")):
            os.environ.pop(key, None)
    values = {key: value for key, value in values.items()
              if not key.startswith(("JEV_DINGTALK_", "JEV_ATTENDANCE_"))}
    os.environ.update(values)
    return replace(settings, warmup_ocr=values["JEV_OCR_WARMUP"] == "true",
                   gateway_enabled=values["JEV_GATEWAY_ENABLED"] == "true",
                   gateway_allow_writes=values["JEV_GATEWAY_ALLOW_WRITES"] == "true"), values


def desktop_modules(root, payload=None):
    """Local-only UI adapter; same DB record, schema and CAS as the Runtime."""
    from .core.kingdee.storage import KingdeeStore
    from .settings_api import SettingsUpdate, configuration_lock
    root = Path(root).resolve()
    with configuration_lock(root / "jev.env"):
        _, saved = read_config(root / "jev.env")
        engine = saved.get("JEV_STORAGE_ENGINE", "sqlite").strip().lower()
        if engine not in {"sqlite", "mssql", "mysql"}:
            raise ValueError("核心数据库类型无效。")
        if engine == "sqlite":
            database = root / "sqlite.db"
            if not database.is_file():
                raise ValueError("核心数据库不存在；请先完成初始化或恢复数据库。")
            store = KingdeeStore(database, initialize=False)
        else:
            store = KingdeeStore(":external:", engine=engine,
                external_config={**saved, "JEV_STORAGE_TARGET": engine}, initialize=False)
        try:
            result = {} if payload is None else save_modules(store,
                SettingsUpdate.model_validate(payload), config_file=root / "jev.env")
            return {**module_view(store), **result}
        finally:
            store.close()
