"""Small metadata repository on the existing portable core store, with CAS."""
from copy import deepcopy
from datetime import UTC, datetime
from uuid import uuid4

from .activity import activity, collection_work
from .catalog import capability
from .checkpoints import EditorCheckpoint
from .contracts import TaskDefinition, normalized_definition

KEY = "collection-workspace-v1"


class CollectionConflict(ValueError):
    pass


class CollectionRepository:
    def __init__(self, store):
        self.store = store

    def read(self):
        return self.store.setting(KEY) or {"schema": 1, "revision": 0, "tasks": {}}

    @collection_work
    def _change(self, revision, change):
        return self._commit(revision, change)

    def _commit_maintenance(self, revision, change):
        activity.require_maintenance()
        return self._commit(revision, change)

    def _commit(self, revision, change):
        before = self.store.setting(KEY)
        current = deepcopy(before) if before else self.read()
        if revision != current["revision"]:
            raise CollectionConflict("采集配置已变化，请刷新后重试。")
        result = change(current)
        # Any new metadata change belongs to the collection-only runtime.
        current["attendance_retirement_contract"] = 1
        current["revision"] += 1
        try:
            self.store.compare_and_put_setting(KEY, before, current)
        except ValueError:
            raise CollectionConflict("采集配置已被其他窗口修改，请刷新。") from None
        return {"revision": current["revision"], "item": deepcopy(result)}

    def save(self, revision, definition, identifier=None, *, checkpoint_id=None):
        checked = TaskDefinition.model_validate(definition)
        spec = capability(checked.source.kind, checked.source.adapter_version)
        if not spec or not spec["can_create"]:
            raise ValueError("该来源尚不支持创建任务；请使用已开放的适配器。")
        identifier = identifier or uuid4().hex

        def change(state):
            checkpoint = state.get("checkpoints", {}).get(checkpoint_id) if checkpoint_id else None
            if checkpoint_id:
                if not checkpoint:
                    raise CollectionConflict("编辑暂存已不存在，请刷新。")
                editor = checkpoint["editor"]
                if editor["kind"] != checked.source.kind or editor.get("task_id") != (identifier if identifier in state["tasks"] else None):
                    raise ValueError("编辑暂存与目标任务不匹配。")
                self._check_editor_base(state, editor)
            previous = state["tasks"].get(identifier)
            if previous is None and (sum(not t.get("archived") for t in state["tasks"].values()) >= 200 or len(state["tasks"]) >= 1000):
                raise ValueError("活动任务上限200，含归档历史总上限1000；请先核对任务与保留策略。")
            if previous and previous.get("archived"):
                raise ValueError("归档任务不能直接修改。")
            if previous and previous["draft"]["source"]["kind"] != checked.source.kind:
                raise ValueError("更换来源类型请创建新任务，不能继承原进度。")
            item = deepcopy(previous) if previous else {"id": identifier, "draft_revision": 0, "releases": [], "archived": False}
            item.update(draft=checked.model_dump(mode="json"), draft_revision=item["draft_revision"] + 1,
                        updated_at=datetime.now(UTC).isoformat())
            state["adapter_contract"] = 1
            state["tasks"][identifier] = item
            if checkpoint_id:
                del state["checkpoints"][checkpoint_id]
            return item
        return self._change(revision, change)

    @staticmethod
    def _check_editor_base(state, editor):
        identifier = editor.get("task_id")
        if not identifier:
            return
        task = state["tasks"].get(identifier)
        if not task or task.get("archived") or task["draft_revision"] != editor["base_draft_revision"]:
            raise CollectionConflict("原任务草稿已变更或归档，请重新打开核对；暂存内容仍保留。")
        if task["draft"]["source"]["kind"] != editor["kind"]:
            raise ValueError("编辑暂存不能更换任务来源类型。")

    def save_checkpoint(self, revision, editor, identifier=None, *, owner=None):
        checked = EditorCheckpoint.model_validate(editor).model_dump(mode="json")
        creating = identifier is None
        identifier = identifier or uuid4().hex

        def change(state):
            checkpoints = state.setdefault("checkpoints", {})
            old = checkpoints.get(identifier)
            if not creating and not old:
                raise CollectionConflict("编辑暂存不存在，请刷新。")
            if not old and len(checkpoints) >= 200:
                raise ValueError("编辑暂存上限200，请先完成或删除旧暂存。")
            if old and any(old["editor"][k] != checked[k] for k in ("kind", "task_id", "base_draft_revision")):
                raise ValueError("不能更换暂存的来源或任务身份。")
            self._check_editor_base(state, checked)
            item = {"id": identifier, "editor": checked, "status": "incomplete",
                    "revision": (old or {}).get("revision", 0) + 1,
                    "updated_at": datetime.now(UTC).isoformat()}
            if old and old.get("owner"):
                item["owner"] = old["owner"]
            elif owner:
                item["owner"] = owner
                state["authorization_contract"] = 1
            checkpoints[identifier] = item
            return item
        return self._change(revision, change)

    def delete_checkpoint(self, revision, identifier):
        def change(state):
            if identifier not in state.get("checkpoints", {}):
                raise ValueError("编辑暂存不存在。")
            del state["checkpoints"][identifier]
            return {"id": identifier, "deleted": True, "task_changed": False}
        return self._change(revision, change)

    def publish(self, revision, identifier):
        def change(state):
            item = state["tasks"].get(identifier)
            if not item or item.get("archived"):
                raise ValueError("任务不存在或已归档。")
            definition = TaskDefinition.model_validate(item["draft"])
            draft = normalized_definition(definition)
            old = normalized_definition(item["releases"][-1]["definition"]) if item["releases"] else None
            spec = capability(definition.source.kind, definition.source.adapter_version)
            if not spec or not spec["can_publish"]:
                raise ValueError("来源执行器尚未通过验收，不能发布。")
            if definition.source.kind == "database.reader":
                if not state.get("databases", {}).get(definition.source.connection_ref) or not state.get("targets", {}).get(definition.sink.connection_ref):
                    raise ValueError("数据库来源或目标未配置。")
                if item["releases"] and any(old[key] != draft[key] for key in ("source", "sink")):
                    raise ValueError("已发布数据库任务的来源/水位/目标变更需复制新任务，不得继承旧进度。")

            if definition.source.kind == "dingtalk.attendance":
                app = state.get("applications", {}).get(definition.source.application_ref)
                target = state.get("targets", {}).get(definition.sink.connection_ref)
                if not app or not app.get("protected_secret") or not target:
                    raise ValueError("应用凭据或目标存储尚未配置。")
            if old == draft:
                raise ValueError("草稿与已发布版本一致，无需重复发布。")
            state["adapter_contract"] = 1
            item["schedule_enabled"] = False
            item["releases"].append({"version": len(item["releases"]) + 1, "definition": draft,
                                     "published_at": datetime.now(UTC).isoformat()})
            return item
        return self._change(revision, change)

    def archive(self, revision, identifier, *, allow_published=False):
        def change(state):
            item = state["tasks"].get(identifier)
            if not item or item.get("archived"):
                raise ValueError("任务不存在或已归档。")
            if item["releases"] and not allow_published:
                raise ValueError("已发布任务须通过运行管理确认停用后归档。")
            if item.get("schedule_enabled"):
                raise CollectionConflict("请先停用计划，再归档任务。")
            imported = state.get("legacy_import") or {}
            if imported.get("task_id") == identifier and not imported.get("ownership_transferred"):
                raise CollectionConflict("旧配置导入任务尚未交接，不能归档；暂不迁移可保留草稿，不影响旧考勤。")
            item.update(archived=True, schedule_enabled=False,
                        archived_at=datetime.now(UTC).isoformat())
            return item
        return self._change(revision, change)
