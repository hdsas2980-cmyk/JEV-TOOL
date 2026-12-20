"""Default-deny collection route policy and object visibility.

No role/scope arrives from a request body. Login identities are resolved by the
shared JWT authority; grants are read from the core store for each decision.
"""
from fastapi import HTTPException, Request

from ..security import require_management_session
from .checkpoints import EditorCheckpoint, checkpoint_reference
from .contracts import TaskDefinition
from .principals import Principals
from .repository import CollectionRepository
from .resources import Resources

# Route names are checked by tests against the complete collection router. A new
# handler is denied for delegated identities until it has an explicit rule.
FILTERED = {"tasks", "list_resources", "list_runs"}
PUBLIC_METADATA = {"adapters", "collection_permissions"}
OWNER_ONLY = {"collection_backup_plan", "save_collection_backup_plan", "enable_collection_backup_plan", "run_collection_backup_plan", "verify_collection_backup_pair", "list_public_receipts", "public_receipt_detail", "archive_public_receipt", "preview_target_backup", "backup_target", "preview_retired_mqtt", "retire_mqtt_metadata", "preview_legacy", "import_legacy", "preview_legacy_handover", "transfer_legacy_handover",
              "preview_principal_audit", "archive_principal_audit", "list_principal_audit", "list_credential_audit", "list_principals", "create_principal", "update_principal", "archive_principal"}
DIRECT = {
    "save_application": ("source.manage", "applications"),
    "save_database": ("source.manage", "databases"), "save_target": ("target.manage", "targets"),
    "test_application": ("source.use", "applications"),
    "test_database": ("source.use", "databases"), "database_tables": ("source.use", "databases"),
    "database_query_description": ("source.use", "databases"),
    "database_description": ("source.use", "databases"), "test_target": ("target.use", "targets"),
    "preview_ddl": ("target.use", "targets"), "preview_generic_table": ("target.use", "targets"),
    "initialize_target": ("target.ddl", "targets"), "initialize_generic_table": ("target.ddl", "targets"),
    "database_progress": ("read", "tasks"), "reset_database_progress": ("task.execute", "tasks"),
    "archive_task": ("task.edit", "tasks"), "retire_task": ("task.edit", "tasks"),
}
SPECIAL = {"create_task", "save_task", "create_checkpoint", "update_checkpoint", "delete_checkpoint",
           "publish_task", "run_task", "schedule_task", "cancel_run", "delete_resource",
           "confirm_source", "discover_dingtalk_people", "preview_dingtalk_records", "preview_database_records",
           "credential_preview", "rotate_credential"}
CLASSIFIED = FILTERED | PUBLIC_METADATA | OWNER_ONLY | set(DIRECT) | SPECIAL


def identity(request):
    return request.state.collection_identity


def policy(request):
    return Principals(request.app.state.kingdee_service.store)


def visible(request, kind, identifier):
    return policy(request).allows(identity(request), "read", kind, identifier)


def checkpoint_visible(request, checkpoint):
    actor = identity(request)
    return actor.role == "admin" or (checkpoint.get("owner") == actor.username and (
        not checkpoint["editor"].get("task_id") or visible(request, "tasks", checkpoint["editor"]["task_id"])))


def _checkpoint_access(policy, actor, item):
    if not item or item.get("owner") != actor.username:
        raise HTTPException(403, "无权使用其他账户或历史管理员的编辑暂存。")
    editor = item["editor"]
    if editor.get("task_id"):
        policy.require(actor, "task.edit", "tasks", editor["task_id"])
    else:
        policy.require_create_task(actor)


def _definition_access(policy, actor, definition, task_id=None):
    checked = TaskDefinition.model_validate(definition)
    if task_id:
        policy.require_task(actor, "task.edit", task_id, checked)
    else:
        policy.require_create_task(actor)
        policy.require_source(actor, checked.source)
        policy.require(actor, "target.use", "targets", checked.sink.connection_ref)


def _editor_access(policy, actor, editor):
    checked = EditorCheckpoint.model_validate(editor).model_dump(mode="json")
    if checked.get("task_id"):
        policy.require(actor, "task.edit", "tasks", checked["task_id"])
    else:
        policy.require_create_task(actor)
    # Incomplete drafts can omit references, but cannot smuggle forbidden ones.
    for kind in ("applications", "databases", "targets"):
        identifier = checkpoint_reference(checked, kind)
        if identifier:
            policy.require(actor, "target.use" if kind == "targets" else "source.use", kind, identifier)


async def require_collection(request: Request):
    for key in ("identifier", "kind", "run_id", "domain"):
        if len(request.query_params.getlist(key)) > 1:
            raise HTTPException(422, "资源选择参数不能重复。")
    actor = require_management_session(request, roles=("admin", "collection"))
    request.state.collection_identity = actor
    if actor.role == "admin":
        return actor
    name = request.scope["route"].name
    if name not in CLASSIFIED or name in OWNER_ONLY:
        raise HTTPException(403, "此采集操作仅允许本机管理员。")
    if name in FILTERED | PUBLIC_METADATA:
        return actor
    grant = policy(request)
    identifier = request.query_params.get("identifier")
    if name in DIRECT:
        permission, kind = DIRECT[name]
        grant.require(actor, permission, kind, identifier)
        if permission == "target.ddl":
            grant.require(actor, "target.use", kind, identifier)
        return actor
    state = CollectionRepository(grant.store).read()
    kind = request.query_params.get("kind")
    if name in {"delete_resource", "credential_preview", "rotate_credential"}:
        grant.require(actor, "target.manage" if kind == "targets" else "source.manage", kind, identifier)
        if name != "delete_resource":
            # Rotation reveals referenced task names/interrupted run ids. Do not
            # disclose those through a connection-only maintenance grant.
            for ref in Resources(grant.store).references(state, kind, identifier):
                if not ref.startswith("checkpoint:"):
                    grant.require(actor, "read", "tasks", ref)
        return actor
    if name == "cancel_run":
        run = next((r for r in request.app.state.collection_service.runs() if r["id"] == identifier), None)
        if not run:
            raise HTTPException(403, "无权操作该执行记录。")
        grant.require(actor, "task.execute", "tasks", run["task_id"])
        return actor
    try:
        body = await request.json() if request.method not in {"GET", "HEAD"} else {}
        if not isinstance(body, dict):
            raise TypeError()
        if name in {"create_task", "save_task"}:
            _definition_access(grant, actor, body.get("definition"), identifier if name == "save_task" else None)
            if body.get("checkpoint_id"):
                _checkpoint_access(grant, actor, state.get("checkpoints", {}).get(body["checkpoint_id"]))
        elif name in {"create_checkpoint", "update_checkpoint", "delete_checkpoint"}:
            if name != "create_checkpoint":
                _checkpoint_access(grant, actor, state.get("checkpoints", {}).get(identifier))
            if name != "delete_checkpoint":
                _editor_access(grant, actor, body.get("editor"))
        elif name in {"publish_task", "run_task", "schedule_task"}:
            permission = "task.publish" if name == "publish_task" else "task.execute"
            grant.require(actor, permission, "tasks", identifier)
            task = state["tasks"].get(identifier)
            if not task:
                raise HTTPException(403, "无权操作该任务。")
            if name == "schedule_task" and body.get("enabled") is False:
                # Stopping remains possible after source-use permissions change.
                return actor
            definition = task["draft"] if name == "publish_task" else task["releases"][-1]["definition"]
            grant.require_task(actor, permission, identifier, definition)
        elif name in {"preview_dingtalk_records", "discover_dingtalk_people"}:
            grant.require(actor, "source.use", "applications", body.get("application_ref"))
        elif name in {"confirm_source", "preview_database_records"}:
            grant.require_source(actor, body.get("source"))
        else:
            raise HTTPException(403, "采集操作未配置授权策略。")
    except (ValueError, TypeError, KeyError, IndexError):
        raise HTTPException(422, "采集请求或引用格式无效。") from None
    return actor
