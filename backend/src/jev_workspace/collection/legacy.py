"""Explicit legacy configuration copy. Never switch ownership or move records."""
import base64
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .. import data_management, module_settings
from ..core.kingdee.source_reader import protect_secret
from ..security import IdentityStore
from ..settings_api import configuration_lock, read_config
from .activity import activity
from .contracts import TaskDefinition
from .dingtalk_policy import legacy_policy
from .repository import CollectionConflict, CollectionRepository
from .resources import Application, Target

NOTES = [
    "SQL Server通用采集默认校验证书；历史目标缺CA或证书名时，须在Web新增合规连接并重绑，不能以导入成功代替连接验证。",
    "仅复制为未发布草稿，不切换旧配置、不移动历史记录、不初始化目标表。",
    "当前运行版已移除旧考勤入口和调度；旧计划参数仅用于核对，不自动启用新计划。",
    "新任务每次从应用读取人员，不继承旧人员缓存；不继承旧启动即采集选项。",
    "备份为逐库在线快照，不是所有模块的同一事务快照；回滚需停服并配对恢复程序、配置、身份及数据。",
    "凭据与配置快照绑定当前 Windows 账户，复制到其他主机不能保证可解密。",
]


def _hash(value):
    return hashlib.sha256(value).hexdigest()


class LegacyImport(CollectionRepository):
    def __init__(self, store, root):
        super().__init__(store)
        self.root = Path(root).resolve()

    def _snapshot(self):
        config = data_management.safe_path(self.root, "jev.env")
        raw, saved = read_config(config)
        identity = data_management.safe_path(self.root, ".auth/identity.json")
        identity_raw = identity.read_bytes() if identity.exists() else None
        record = self.store.setting(module_settings.RECORD)
        stamp = _hash(json.dumps({"env": _hash(raw), "identity": _hash(identity_raw or b""),
                                 "modules": record}, sort_keys=True, ensure_ascii=False).encode())
        return raw, saved, identity_raw, record, stamp

    def _prepare(self, snapshot):
        _, saved, _, record, _ = snapshot
        if record is None:
            raise ValueError("旧模块配置尚未初始化，不能从环境变量猜测导入。")
        values, unavailable = module_settings._decode(record)
        if any(key.startswith("JEV_DINGTALK_") for key in unavailable):
            raise ValueError("旧钉钉凭据无法解密，请先在原配置中重新保存。")
        if not values["JEV_DINGTALK_APP_KEY"].strip() or not values["JEV_DINGTALK_APP_SECRET"].strip():
            raise ValueError("旧钉钉应用未配置完整 AppKey / AppSecret。")
        if values["JEV_DINGTALK_APP_KEY"] != values["JEV_DINGTALK_APP_KEY"].strip():
            raise ValueError("旧应用标识含首尾空格，需先核对历史命名空间，不能自动更改。")
        if values["JEV_DINGTALK_BASE_URL"].rstrip("/") != "https://oapi.dingtalk.com":
            raise ValueError("旧配置使用自定义钉钉地址，当前固定接口适配器不支持自动导入。")
        if values["JEV_DINGTALK_ACCESS_TOKEN"]:
            raise ValueError("旧配置使用指定平台令牌，请先确认应用鉴权方式，不能静默替换。")
        request_policy = legacy_policy(values)
        try:
            application = Application(name="原考勤应用", app_key=values["JEV_DINGTALK_APP_KEY"],
                app_secret=values["JEV_DINGTALK_APP_SECRET"],
                root_department_id=values["JEV_DINGTALK_ROOT_DEPARTMENT_ID"], request_policy=request_policy)
            engine = saved.get("JEV_COLLECTION_ENGINE", "sqlite")
            target = Target(name="原考勤存储", engine=engine,
                **({key: int(saved.get("JEV_COLLECTION_PORT", "0") or 0) if key == "port"
                    else saved.get("JEV_COLLECTION_" + key.upper(), "")
                    for key in ("host", "port", "username", "password", "tls_ca")} if engine != "sqlite" else {}))
            if engine != "sqlite" and not target.password:
                raise ValueError()
            definition = TaskDefinition.model_validate({"name": "原考勤采集（待发布）",
                "source": {"kind": "dingtalk.attendance", "application_ref": "legacy-app",
                    "window": "lookback", "lookback_days": int(values["JEV_ATTENDANCE_RECORD_LOOKBACK_DAYS"])},
                "execution": {"lifecycle": "finite", "invocation": "schedule",
                    "interval_seconds": int(values["JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS"])},
                "sink": {"connection_ref": "legacy-target", "table": "DingDingAttendanceRecordTable"}})
        except (ValueError, TypeError):
            raise ValueError("旧参数不符合新契约（计划间隔60～604800秒、回溯1～7天及有效连接）；请核对后重试，未自动截断或替换。") from None
        return application, target, definition, values

    def preview(self):
        snapshot = self._snapshot()
        state = self.read()
        result = {"expected_revision": state["revision"], "fingerprint": snapshot[-1],
                  "can_import": False, "notes": NOTES, "blockers": [],
                  "already_imported": bool(state.get("legacy_import"))}
        if result["already_imported"]:
            result["blockers"].append("旧配置已复制；请编辑已有草稿，不重复导入。")
            return result
        try:
            app, target, definition, values = self._prepare(snapshot)
        except ValueError as error:
            result["blockers"].append(str(error))
            return result
        result.update(can_import=True, application={"name": app.name, "app_key_configured": True,
            "secret_configured": True, "root_department_id": app.root_department_id, "request_policy": app.request_policy.model_dump()},
            target={"engine": target.engine, "host": target.host, "port": target.port,
                    "database": "JEV_SC", "table": "DingDingAttendanceRecordTable"},
            task=definition.model_dump(mode="json"),
            legacy_schedule_configured=values["JEV_ATTENDANCE_SCHEDULER_ENABLED"] == "true")
        return result

    def _backup(self, snapshot):
        raw, _, identity, record, fingerprint = snapshot
        # No plaintext credential file is ever written, including intermediate files.
        payload = json.dumps({"schema": 1, "fingerprint": fingerprint,
            "jev.env": base64.b64encode(raw).decode(),
            ".auth/identity.json": base64.b64encode(identity).decode() if identity is not None else None,
            "module_record": record}, ensure_ascii=False, sort_keys=True)
        encrypted = protect_secret(payload)
        result = data_management.backup(self.root, include_cache=True, reason="collection-legacy-import")
        backups = [result] + ([result["collection_backup"]] if result.get("collection_backup") else [])
        covered = set()
        for item in backups:
            manifest_file = data_management.safe_path(self.root, "backups/" + item["id"] + "/manifest.json")
            manifest = json.loads(manifest_file.read_text("utf-8"))
            if manifest["format"] == "jev-backup-v1":
                covered.update(row["path"] for row in manifest["files"])
        # External core backups do not include local caches; capture any remaining
        # recognized SQLite files as a separate, paired snapshot (never raw copy).
        missing = tuple(name for name in data_management.FILES
                        if name not in covered and data_management.safe_path(self.root, name).exists())
        if missing:
            with data_management.data_lock(self.root):
                backups.append(data_management._backup(self.root, True, "collection-import-local-companion", only_files=missing))
        for item in backups:
            data_management.verify_backup(self.root, item["id"])
        base = "backups/" + result["id"] + "/"
        companion = data_management.safe_path(self.root, base + "collection-config.dpapi")
        companion.write_text(encrypted, encoding="ascii")
        if protect_secret(companion.read_text("ascii"), decrypt=True) != payload:
            raise ValueError("配置身份备份核验失败，未导入。")
        manifest = {"format": "jev-collection-import-pair-v1", "fingerprint": fingerprint,
            "created_at": datetime.now(UTC).isoformat(), "database_backups": [b["id"] for b in backups],
            "configuration_file": companion.name, "configuration_sha256": data_management.digest(companion),
            "identity_included": identity is not None, "restore_scope": "same-installation-and-DPAPI-account",
            "consistency": "per-database-online-snapshot"}
        data_management.safe_path(self.root, base + "collection-pair.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"id": result["id"], "database_backups": manifest["database_backups"],
                "pair_manifest": base + "collection-pair.json", "verified": True}

    def import_draft(self, revision, fingerprint, confirm):
        if not confirm:
            raise ValueError("请先预览并确认备份及导入草稿。")
        for relative in (".auth/identity.lock", ".jev-settings.lock", "jev.env"):
            data_management.safe_path(self.root, relative)
        # Same lock order as identity initialization; no nested acquisition of data_lock.
        with activity.maintenance(), IdentityStore(self.root).lock(), configuration_lock(self.root / "jev.env"):
            state = self.read()
            if state["revision"] != revision:
                raise CollectionConflict("采集配置已变化，请重新预览。")
            if state.get("legacy_import"):
                raise CollectionConflict("旧配置已导入，请编辑已有草稿。")
            if len(state["tasks"]) >= 200 or any(len(state.get(k, {})) >= 100 for k in ("applications", "targets")):
                raise ValueError("采集任务或配置数量已达上限，未开始备份或导入。")
            snapshot = self._snapshot()
            if snapshot[-1] != fingerprint:
                raise CollectionConflict("旧配置或身份已变化，请重新预览。")
            app, target, definition, _ = self._prepare(snapshot)
            try:
                backup = self._backup(snapshot)
            except (ValueError, OSError, TimeoutError):
                raise ValueError("配对备份失败，未导入；请核对备份目录、数据库权限及外库备份工具。已生成的备份予以保留。") from None
            if self._snapshot()[-1] != fingerprint:
                raise CollectionConflict("备份期间旧配置发生变化，未导入；请重新预览。")
            app_id, target_id, task_id = (uuid4().hex for _ in range(3))
            app_item = app.model_dump(exclude={"app_secret"}) | {"id": app_id, "revision": 1,
                "protected_secret": protect_secret(app.app_secret)}
            target_item = target.model_dump(exclude={"password"}) | {"id": target_id, "revision": 1,
                "protected_secret": protect_secret(target.password) if target.password else ""}
            definition.source.application_ref = app_id
            definition.sink.connection_ref = target_id
            item = {"id": task_id, "draft_revision": 1, "releases": [], "archived": False,
                    "schedule_enabled": False, "draft": definition.model_dump(mode="json"),
                    "updated_at": datetime.now(UTC).isoformat()}

            def change(current):
                current.setdefault("applications", {})[app_id] = app_item
                current.setdefault("targets", {})[target_id] = target_item
                current["tasks"][task_id] = item
                current["legacy_import"] = {"fingerprint": fingerprint, "task_id": task_id, "backup": backup,
                                            "imported_at": item["updated_at"], "ownership_transferred": False}
                return {"task_id": task_id, "backup": backup, "published": False,
                        "legacy_target_changed": False, "ownership_transferred": False}
            return self._commit_maintenance(revision, change)
