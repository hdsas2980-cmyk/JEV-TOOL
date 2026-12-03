"""Explicit one-way legacy handover; offline paired restore is the rollback boundary."""
from datetime import UTC, datetime

from .. import data_management
from ..core.kingdee.source_reader import protect_secret
from ..security import IdentityStore
from ..settings_api import configuration_lock
from .activity import CollectionBusy, activity
from .contracts import TaskDefinition, normalized_definition
from .dingtalk_policy import DingTalkRequestPolicy
from .legacy import LegacyImport
from .repository import KEY, CollectionConflict
from .resources import Resources


def legacy_transferred(store):
    return bool((store.setting(KEY) or {}).get("legacy_import", {}).get("ownership_transferred"))


def require_legacy_owner(store):
    if legacy_transferred(store):
        raise CollectionBusy("旧考勤已交由采集服务接管；此入口仅供查询历史，请到采集服务执行任务。")


class LegacyHandover(LegacyImport):
    def __init__(self, store, root, legacy, *, legacy_retired=False):
        super().__init__(store, root)
        self.legacy = legacy
        self.legacy_retired = legacy_retired

    def _eligible(self, state, snapshot):
        imported = state.get("legacy_import") or {}
        if not imported:
            raise ValueError("请先预览并导入旧考勤配置。")
        if imported.get("ownership_transferred"):
            message = ("旧配置已完成迁入确认，不重复切换；历史数据保留在备份中。"
                       if self.legacy_retired else "旧考勤已接管，不重复切换；历史记录仍可查询。")
            raise CollectionConflict(message)
        if self.legacy is None and not self.legacy_retired:
            raise ValueError("旧考勤运行状态不可确认，不能切换。")
        task = state["tasks"].get(imported["task_id"])
        if not task or task.get("archived") or not task["releases"]:
            raise ValueError("请先核对并发布导入的采集任务，发布不会自动执行。")
        if any(t.get("schedule_enabled") for t in state["tasks"].values()):
            raise CollectionConflict("请先停用新采集计划，再进行所有权切换。")
        release = task["releases"][-1]
        if normalized_definition(task["draft"]) != normalized_definition(release["definition"]):
            raise CollectionConflict("导入任务仍有未发布修改，请先核对发布版本。")
        definition = TaskDefinition.model_validate(release["definition"])
        if definition.source.kind != "dingtalk.attendance":
            raise ValueError("仅支持将旧考勤交给已导入的钉钉任务。")
        app, target, _, _ = self._prepare(snapshot)
        # Backups cover the original target. Never switch to a different DB/app implicitly.
        expected = (("applications", definition.source.application_ref, app, "app_secret"),
                    ("targets", definition.sink.connection_ref, target, "password"))
        for kind, identifier, model, secret_key in expected:
            resource = state.get(kind, {}).get(identifier) or {}
            if kind == "applications":
                resource = dict(resource, request_policy=DingTalkRequestPolicy.model_validate(resource.get("request_policy", {})).model_dump())
            values = model.model_dump(exclude={"name", secret_key})
            if any(resource.get(key, "JEV_SC" if key == "database" else None) != value for key, value in values.items()):
                raise CollectionConflict("应用或存储与旧配置不一致；请核对绑定，不能用切换隐式迁移数据。")
            protected = resource.get("protected_secret")
            secret = protect_secret(protected, decrypt=True) if protected else ""
            if secret != (getattr(model, secret_key) or ""):
                raise CollectionConflict("旧新连接凭据不一致，请核对后重新预览。")
        sink = Resources(self.store).target_store(self.root, definition.sink.connection_ref, state=state)
        if not sink.status().get("ready"):
            raise ValueError("采集目标尚未就绪，请先核对表结构。")
        return task, release

    def preview_handover(self):
        state, snapshot = self.read(), self._snapshot()
        result = {"expected_revision": state["revision"], "fingerprint": snapshot[-1],
                  "ownership_transferred": bool((state.get("legacy_import") or {}).get("ownership_transferred")),
                  "can_transfer": False, "blockers": [],
                  "notes": ["当前运行版已移除旧入口与旧调度；确认后创建配对备份并登记迁入所有权。",
                            "不会自动启动新任务或启用新计划，不移动或删除历史记录。",
                            "切换不是数据迁移；应用与目标须匹配旧配置，来源窗口请自行核对。",
                            "回退须停服并使用切换前的配对备份恢复，不能只切程序或单独覆盖配置库。"]}
        if result["ownership_transferred"]:
            result["handover"] = state["legacy_import"].get("handover")
            return result
        try:
            task, release = self._eligible(state, snapshot)
            result.update(can_transfer=True, task_id=task["id"], task_name=task["draft"]["name"],
                          version=release["version"], legacy_schedule_running=self.legacy.scheduler_status().get("running", False) if self.legacy else False)
        except ValueError as error:
            result["blockers"].append(str(error))
        return result

    def transfer(self, revision, fingerprint, confirm):
        if not confirm:
            raise ValueError("请预览并明确确认备份及迁入所有权。")
        for relative in (".auth/identity.lock", ".jev-settings.lock", "jev.env"):
            data_management.safe_path(self.root, relative)
        with activity.maintenance(), IdentityStore(self.root).lock(), configuration_lock(self.root / "jev.env"):
            state, snapshot = self.read(), self._snapshot()
            if state["revision"] != revision or snapshot[-1] != fingerprint:
                raise CollectionConflict("配置或身份已变化，请重新预览切换。")
            task, release = self._eligible(state, snapshot)
            try:
                backup = self._backup(snapshot)
            except (ValueError, OSError, TimeoutError):
                raise ValueError("切换配对备份失败，未接管或停止旧计划；请核对备份权限和工具。") from None
            if self._snapshot()[-1] != fingerprint:
                raise CollectionConflict("备份期间配置或身份发生变化，未切换；请重新预览。")
            handover = {"at": datetime.now(UTC).isoformat(), "task_id": task["id"],
                        "version": release["version"], "backup": backup}

            def change(current):
                current["legacy_import"].update(ownership_transferred=True, handover=handover)
                return {"ownership_transferred": True, "handover": handover,
                        "new_schedule_enabled": False, "historical_records_changed": False}
            # Durable ownership is authoritative even if the process exits before stopping the thread.
            result = self._commit_maintenance(revision, change)
            if self.legacy is not None:
                self.legacy.stop_scheduler()
            result["item"]["legacy_stop_confirmed"] = self.legacy_retired or not self.legacy.scheduler_status().get("running")
            return result
