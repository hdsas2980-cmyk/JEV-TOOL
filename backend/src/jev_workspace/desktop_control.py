"""Local desktop adapter. Same configuration schema and writer as the Web API."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

from fastapi import HTTPException

from .config import Settings
from .settings_api import (
    SettingsUpdate,
    configuration_view,
    read_config,
    reveal_secret,
    save_configuration,
    validate_configuration,
)


def dispatch(root: Path, action: str, payload=None):
    root = root.resolve()
    if not (root / "jev.env").is_file():
        raise ValueError("当前安装缺少 jev.env。")
    if action in {"module-settings", "save-module-settings"}:
        from .module_settings import desktop_modules
        return desktop_modules(root, payload if action == "save-module-settings" else None)
    if action == "settings":
        from .security import IdentityStore
        account = IdentityStore(root).view()
        return {**configuration_view(root / "jev.env", desktop=True), "account": account}
    if action == "auth-reset":
        from pydantic import BaseModel, ConfigDict, Field

        from .security import IdentityStore
        class Reset(BaseModel):
            model_config = ConfigDict(extra="forbid")
            username: str = Field(min_length=1, max_length=64)
            password: str = Field(min_length=8, max_length=256)
            confirmation: str = Field(min_length=8, max_length=256)
            revision: int = Field(ge=1)
        value = Reset.model_validate(payload)
        return IdentityStore(root).reset(**value.model_dump())
    if action == "save-settings":
        result = save_configuration(root / "jev.env", SettingsUpdate.model_validate(payload), desktop=True)
        from .security import IdentityStore
        return {**result, "account": IdentityStore(root).view()}
    if action == "accept-settings":
        from .releases.configuration import accept_configuration
        return accept_configuration(root / "jev.env", payload.get("expected_revision"))
    if action == "reveal-secret":
        return reveal_secret(root / "jev.env", payload.get("key"), payload.get("expected_revision"))
    if action.startswith("data-"):
        from . import data_management as data
        if action in {"data-legacy-align-preview", "data-legacy-align", "data-legacy-unalign-preview", "data-legacy-unalign"}:
            from .collection import storage_retirement_alignment as alignment
            request = payload or {}
            try:
                if action == "data-legacy-align-preview":
                    return alignment.preview(root, request.get("id"))
                if action == "data-legacy-align":
                    return alignment.apply(root, request.get("id"), request.get("fingerprint"), confirm=request.get("confirm"))
                if action == "data-legacy-unalign-preview":
                    return alignment.preview_undo(root, request.get("id"))
                return alignment.undo(root, request.get("id"), confirm=request.get("confirm"))
            except data.DataError as error:
                return {"blocked": True, "message": str(error)}
        if action in {"data-legacy-preview", "data-legacy-retire", "data-legacy-restore", "data-legacy-restore-preview", "data-legacy-resume"}:
            _, saved = read_config(root / "jev.env")
            if saved.get("JEV_STORAGE_ENGINE", "sqlite") == "sqlite":
                from .collection import storage_retirement as maintenance
            else:
                from .collection import storage_retirement_external as maintenance
            request = payload or {}
            try:
                if action == "data-legacy-preview":
                    return maintenance.preview(root)
                if action == "data-legacy-restore-preview":
                    return maintenance.preview_restore(root, request.get("id"))
                if action == "data-legacy-retire":
                    return maintenance.apply(root, request.get("fingerprint"), confirm=request.get("confirm"))
                if action == "data-legacy-resume":
                    if not hasattr(maintenance, "resume"):
                        raise data.DataError("当前SQLite维护没有待续办的外部DDL操作。")
                    return maintenance.resume(root, request.get("id"), confirm=request.get("confirm"))
                return maintenance.restore(root, request.get("id"), confirm=request.get("confirm"))
            except data.DataError as error:
                return {"blocked": True, "message": str(error)}
        if action == "data-status":
            return data.status(root)
        if action in {"data-import-preview", "data-import"}:
            from .database_import import import_core, preview
            return (preview if action == "data-import-preview" else import_core)(root, payload)
        if action == "data-migrate":
            return data.migrate(root)
        if action == "data-backup":
            _, saved = read_config(root / "jev.env")
            return data.backup(root, saved.get("JEV_BACKUP_INCLUDE_CACHE", "true") == "true")
        if action == "data-verify":
            return data.verify_backup(root, payload.get("id", ""))
        if action == "data-test":
            _, saved = read_config(root / "jev.env")
            from .db_drivers import test_target
            if payload is not None:
                request = SettingsUpdate.model_validate(payload)
                _, _, _, saved = validate_configuration(root / "jev.env", request, desktop=True)
            return test_target(saved)
        if action == "data-preflight":
            return data.preflight(root)
        if action == "data-external-migrate":
            return data.migrate_to_external(root)
        if action == "data-external-rollback":
            return data.rollback_from_external(root)
        raise ValueError("不支持的数据管理操作。")
    if action not in {"status", "start", "stop"}:
        raise ValueError("不支持的桌面操作。")
    from .process_control import _read_state, _start, _stop, _view
    from .runtime import DeploymentGuard
    name = "JevWorkspace.Desktop." + hashlib.sha256(str(root).casefold().encode()).hexdigest()[:20]
    guard = DeploymentGuard(name=name, lock_path=root / ".jev-desktop.lock")
    guard.name = name
    if not guard.acquire():
        raise ValueError("服务操作进行中，请稍后重试。")
    try:
        before = _view(root)
        if action == "stop":
            result = _stop(root, 30)
        elif action == "start":
            if before["status"] != "stopped":
                raise ValueError("当前安装不是已停止状态，请刷新。")
            from .core.deployment.environment import load_environment_file
            load_environment_file(root / "jev.env")
            os.environ["JEV_WORKSPACE_ROOT"] = str(root)
            result = _start(Settings.from_environment(), 30)
        else:
            result = before
        _, saved = read_config(root / "jev.env")
        running = _read_state(root)
        host = running["host"] if running else saved.get("JEV_HOST", "0.0.0.0")
        port = int(running["port"] if running else saved.get("JEV_PORT", "8766"))
        deployment_profile = running.get("deployment_profile") if running else None
        if result["status"] == "stopped":
            deployment_profile = saved.get("JEV_DEPLOYMENT_PROFILE", "production")
        identity_file = root / "BUILD-IDENTITY.json"
        identity = json.loads(identity_file.read_text(encoding="utf-8-sig")) if identity_file.exists() else {}
        runtime = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else (
            root / "Runtime" / "jev-runtime.exe" if (root / "Runtime" / "jev-runtime.exe").is_file()
            else root / "jev-workspace.exe"
        )
        return {**result, "data_root": str(root), "executable": str(runtime),
                "profile": {"name": "installed", "revision": 1, "host": host, "port": port,
                            "release_id": identity.get("release_id", "本机安装"),
                            "content_hash": identity.get("source", {}).get("source_hash", "0" * 64),
                            "deployment_profile": deployment_profile,
                            "saved_deployment_profile": saved.get("JEV_DEPLOYMENT_PROFILE", "production"),
                            "test_only": identity.get("test_only", False)}}
    finally:
        guard.release()


def main(root, action):
    from .collection_store import CollectionError
    from .data_management import DataError
    from .db_drivers import DriverError
    from .releases.store import ReleaseError
    try:
        payload = None
        if action in {"save-module-settings", "save-settings", "accept-settings", "reveal-secret", "data-verify", "data-test", "data-import-preview", "data-import", "data-legacy-retire", "data-legacy-restore", "data-legacy-restore-preview", "data-legacy-resume", "data-legacy-align-preview", "data-legacy-align", "data-legacy-unalign-preview", "data-legacy-unalign", "auth-reset"}:
            raw = sys.stdin.read(65537)
            if len(raw) > 65536:
                raise ValueError("配置请求过长。")
            payload = json.loads(raw)
        result = dispatch(root, action, payload)
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False))
        return 0
    except HTTPException as error:
        from .desktop_errors import desktop_error
        print(json.dumps(desktop_error(error), ensure_ascii=False))
    except (DataError, DriverError, ReleaseError, CollectionError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
    except ValueError:
        print(json.dumps({"ok": False, "error": "操作未完成。请核对服务已停止、配置、数据库完整性或目标连接/TLS；原运行存储未切换。"}, ensure_ascii=False))
    except Exception:  # noqa: BLE001 - redact arbitrary driver/validation details
        # Never echo payload, passwords, environment or exception repr to the GUI/logs.
        print(json.dumps({"ok": False, "error": "操作失败，请检查配置或服务状态。"}, ensure_ascii=False))
    return 1
