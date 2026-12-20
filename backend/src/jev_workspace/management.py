"""Authenticated management operations over the existing Jev domain models."""

from __future__ import annotations

import re
import secrets
import threading
from collections import deque
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, date, datetime
from functools import wraps
from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from jev_workspace.core.api.schemas import to_response
from jev_workspace.core.domain.errors import UnsupportedImageError
from jev_workspace.core.domain.models import CardSide
from jev_workspace.core.integrations.business_parameters import (
    COMMON_PARAMETER_SPECS,
)
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.expression import (
    format_expression,
    parse_expression,
)
from jev_workspace.core.integrations.expression_assistance import check_filter
from jev_workspace.core.integrations.expression_catalog import FUNCTIONS, VARIABLES
from jev_workspace.core.integrations.kingdee.catalog import (
    target_action_chains,
)
from jev_workspace.core.integrations.preview import validate_target
from jev_workspace.core.integrations.reconciliation_projection import (
    ReconciliationSelection,
)
from jev_workspace.core.integrations.target_parameters import (
    JEV_GLOBAL_PARAMETER_VALUES,
)
from jev_workspace.core.integrations.task_draft import normalize_task_draft
from jev_workspace.core.integrations.task_inspection import TaskInspection
from jev_workspace.core.integrations.task_reconciliation import TaskReconciliation
from jev_workspace.core.vision.card_numbers import (
    numbers_in_text,
    rank_card_candidates,
    valid_card_number,
)
from jev_workspace.core.vision.image_io import MAX_UPLOAD_BYTES

from . import connection_management as connections, organizations as orgs
from .configuration_review import (
    dependency_review,
    preserve_confirmation_audit,
    source_catalog_review,
    trigger_configuration_review,
)
from .core.integrations import initial_push
from .ocr_images import bool_parameter, image_object, normalized_image, read_image_form
from .public_errors import configuration_issue
from .security import require_admin
from .target_catalog import FORM_IDS, refresh_target_catalog, target_constraint_errors


def require_management_access(request: Request):
    """One JWT administrator gate; no legacy key/query-token fallback."""
    return require_admin(request)


router = APIRouter(dependencies=[Depends(require_management_access)])


class ActivityLog:
    """Bounded, redacted management activity log for the current service lifetime."""

    def __init__(self, limit: int = 500):
        self._items = deque(maxlen=limit)
        self._lock = threading.RLock()

    def append(
        self,
        module: str,
        action: str,
        status: str = "success",
        *,
        object_id: str | None = None,
        detail: str | None = None,
    ) -> None:
        item = {
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "module": module,
            "action": action,
            "status": status,
            "object_id": object_id,
            "detail": detail,
        }
        with self._lock:
            self._items.appendleft(item)

    def list(self, module: str, limit: int = 100) -> list[dict]:
        with self._lock:
            return [
                dict(item) for item in list(self._items) if item["module"] == module
            ][:limit]


def log_activity(
    request: Request,
    module: str,
    action: str,
    status: str = "success",
    *,
    object_id: str | None = None,
    detail: str | None = None,
) -> None:
    activity = getattr(request.app.state, "activity_log", None)
    if activity is not None:
        activity.append(module, action, status, object_id=object_id, detail=detail)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConnectionRequest(StrictModel):
    organization_ids: list[str] | None = None
    organization_revision: str | None = None
    independent: bool = False
    config: dict
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    confirm_rebind: bool = False
    sync_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    destination_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    destination_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    password: str = Field(default="", max_length=1024)


class StatusRequest(StrictModel):
    status: Literal["enabled", "disabled"]
    expected_version: int = Field(ge=1, strict=True)
    expected_revision: int | None = Field(default=None, ge=1, strict=True)


class CopyTaskRequest(StrictModel):
    expected_version: int = Field(ge=1, strict=True)
    expected_revision: int | None = Field(default=None, ge=1, strict=True)


class PublicationRequest(StrictModel):
    expected_version: int = Field(ge=1, strict=True)
    expected_revision: int = Field(ge=1, strict=True)


class PreviewRequest(StrictModel):
    record_key: str | int | None = Field(default=None)
    document_limit: int = Field(default=20, ge=1, le=100)
    row_limit: int = Field(default=2000, ge=1, le=2000)


class OcrTemplateRequest(StrictModel):
    name: str = Field(min_length=1, max_length=128)
    kind: Literal["identity", "card", "custom"] = "custom"
    sample_count: int = Field(default=1, ge=1, le=10000)
    rules: dict = Field(default_factory=dict)
    model: str = Field(default="RapidOCR / ONNX Runtime", max_length=128)


class OcrTemplateIdRequest(StrictModel):
    """Identify a template in the request body instead of a path segment."""

    template_id: str = Field(min_length=1, max_length=128)


class InspectionRequest(StrictModel):
    """Runs the existing target-only inspection; it never writes business data."""

    confirm_readonly: bool = Field(default=False)


class ReconciliationRequest(StrictModel):
    fields: list[str] = Field(min_length=1, max_length=100)
    keys: list[str] = Field(min_length=1, max_length=30)
    detail_fields: list[str] = Field(default_factory=list, max_length=100)
    detail_keys: list[str] = Field(default_factory=list, max_length=30)


class FilterExpressionContext(StrictModel):
    source_fields: dict[str, str] | None = None
    shared_variables: dict[str, str] = Field(default_factory=dict)


class ExpressionRequest(StrictModel):
    expression: str = Field(max_length=20000)
    filter_context: FilterExpressionContext | None = None


class RecordsSyncRequest(StrictModel):
    work_date_from: date
    work_date_to: date
    ding_userids: list[str] | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_dates(self):
        if not 0 <= (self.work_date_to - self.work_date_from).days <= 30:
            raise ValueError("采集区间必须为正向且不超过31天。")
        if self.ding_userids and any(
            not value.strip() or len(value) > 128 for value in self.ding_userids
        ):
            raise ValueError("人员ID不能为空或超过128字符。")
        return self


def service(request: Request):
    return request.app.state.kingdee_service


def serialize_dispatch(fn):
    @wraps(fn)
    def wrapped(request: Request, *args, **kwargs):
        # Match the legacy task-trigger lock: edits cannot race a real Save/Submit.
        with service(request)._dispatch_lock:
            return fn(request, *args, **kwargs)

    return wrapped


@router.get("/v1/integration/tasks/{task_id}/initial-push")
def initial_push_info(request: Request, task_id: str):
    try:
        return initial_push.describe(service(request), task_id)
    except (ValueError, RuntimeError):
        if service(request).store.engine != "mssql":
            raise HTTPException(409, "批量核对需要 SQL Server 核心库，请先在桌面数据管理完成迁移。") from None
        raise HTTPException(409, "请核对核心库视图、已发布主数据任务、启用状态、RecordID 定位和数据中心绑定。") from None


@router.post("/v1/integration/tasks/{task_id}/initial-push")
def initial_push_page(request: Request, task_id: str, payload: initial_push.PushPage):
    try:
        report = initial_push.execute(service(request), task_id, payload)
    except initial_push.SourceWindowError as exc:
        raise HTTPException(422, str(exc)) from None
    except Exception:  # noqa: BLE001 - do not expose remote responses or private database errors
        raise HTTPException(409, "操作未完成，请核对任务版本、组织和来源预览。若已执行，请先重新检查。") from None
    labels = {"bind": "首次绑定", "deliver": "更新金蝶"}
    if payload.mode in labels:
        log_activity(request, "integration", labels[payload.mode],
                     "success" if report.get("status") == "reconcile_required" else "failed",
                     object_id=task_id, detail=f"组织 {payload.org_code} · 尝试 {report.get('attempted', 0)} 条")
    return JSONResponse(content=report, headers={"Cache-Control": "no-store"})


def get_config(request: Request, task_id: str):
    value = service(request).configurations.get(task_id)
    if value is None:
        raise HTTPException(404, "任务不存在。")
    return value


@router.get("/v1/integration/tasks")
def tasks(request: Request):
    items = service(request).configurations.list_drafts()
    from .core.integrations.org_routing import MASTER_TYPES
    for item in items:
        item["initial_push_available"] = bool(item.get("target_options", {}).get("org_routes")) and item.get("target_type") in MASTER_TYPES
    return {"items": items, "total": len(items)}


@router.get("/v1/integration/tasks/{task_id}/records")
def task_dispatch_records(
    request: Request, task_id: str, limit: int = Query(default=100, ge=1, le=500)
):
    # Trace durable commands even after the task configuration was deleted.
    return {
        "task_id": task_id,
        "items": service(request).store.integration_execution_records(task_id, limit),
        "limit": limit,
    }


@router.get("/v1/integration/tasks/{task_id}/commands/{command_id}/review")
def review_execution_command(request: Request, task_id: str, command_id: str):
    from jev_workspace.core.integrations.command_recovery import review_command
    from jev_workspace.core.services.kingdee import KingdeeRequestError

    try:
        result = review_command(service(request), task_id, command_id)
    except KingdeeRequestError as error:
        return JSONResponse(status_code=404 if error.code == "integration_command_not_found" else 409,
                            headers={"Cache-Control": "no-store"},
                            content={"error": error.code, "message": str(error), "details": error.details})
    return JSONResponse(content=result, headers={"Cache-Control": "no-store"})


@router.post("/v1/integration/tasks/target-fields")
def refresh_task_target_fields(request: Request, payload: dict):
    try:
        from .core.integrations.kingdee.client import KingdeeClientError
        for attempt in range(2):
            try:
                result = refresh_target_catalog(service(request).targets, payload)
                break
            except KingdeeClientError as exc:
                # Only the editor's read-only refresh may retry a transport failure once.
                if attempt or exc.code != "kingdee_network_error":
                    raise
    except Exception as error:  # noqa: BLE001 - redact remote metadata/credential failures
        # Never expose server/driver text, and never fall back to a static success.
        safe = {
            "目标返回的元数据表单与任务不一致；未使用本地目录替代。",
            "存货类别目录读取失败、为空或超限，未返回不完整目录。",
            "当前账套没有可用存货类别，不能猜测类别编码。",
            "单据类型目录读取失败或超限，未返回不完整枚举。",
            "当前目标对象不在支持目录中。",
            "目标适配器尚未提供字段契约；不能将空目录当作刷新成功。",
            "请先选择目标连接和账套，再刷新目标字段。",
            "目标对象与表单标识不一致，请先在基本信息中修正；未读取其他对象。",
            "当前账套未提供物料分组字段；未使用本地目录冒充刷新结果。",
        }
        reasons = {
            "kingdee_network_error": "目标目录网络请求失败，已重试一次。请检查服务地址和网络。",
            "kingdee_auth_failed": "金蝶鉴权失败，请测试目标连接并核对数据中心及凭据。",
            "kingdee_response_too_large": "目标目录响应超过大小限制，请检查表单范围。",
            "kingdee_invalid_response": "金蝶返回的元数据结构异常，请核对表单和目录权限。",
            "kingdee_http_error": "金蝶目录 HTTP 请求失败，请检查服务地址与代理。",
        }
        if isinstance(error, KingdeeClientError) and error.code in reasons:
            raise HTTPException(502, reasons[error.code] + "已保留原映射。") from None
        raise HTTPException(
            400 if str(error) in safe else 502,
            str(error)
            if str(error) in safe
            else "目标字段实时读取失败，请检查账套、已保存凭据和元数据查询权限；保留原映射，未使用本地目录冒充成功。",
        ) from None
    log_activity(request, "integration", "刷新目标字段", object_id=payload.get("id"))
    return result


@router.post("/v1/integration/tasks/dependencies")
def review_dependencies(payload: dict):
    return dependency_review(payload)


@router.post("/v1/integration/tasks/validate")
def validate_config(request: Request, payload: dict):
    issues = []

    def invalid(items):
        normalized = [
            {
                "severity": "error",
                "step": item.get("step", "basic"),
                "field": item.get("field", "configuration"),
                "code": item.get("code", "configuration_invalid"),
                "message": item["message"],
            }
            for item in items
        ]
        return {
            "valid": False,
            "ready_for_enable": False,
            "issues": normalized,
            "errors": [item["message"] for item in normalized],
            "warnings": [],
            "target_written": False,
        }

    try:
        task_id = payload.get("id")
        old = service(request).configurations.get_draft(task_id) if task_id else None
        try:
            orgs.verify_draft(service(request).store, payload, required=True)
        except HTTPException as exc:
            return invalid([{'step':'basic','field':'organization_ids','message':exc.detail}])
        reviewed = preserve_confirmation_audit(old, payload)
        review = dependency_review(reviewed)
        if review["issues"]:
            return invalid(review["issues"])
        identity_errors = trigger_configuration_review(reviewed)
        if identity_errors:
            return invalid([
                {
                    "step": "basic",
                    "field": "target_options/trigger_selector",
                    "code": "trigger_selector_invalid",
                    "message": message,
                }
                for message in identity_errors
            ])
        config = IntegrationConfig.from_dict(reviewed)
        validate_target(config, check_defaults=False)
        if config.target_profile_id:
            remote = refresh_task_target_fields(request, reviewed)
            from jev_workspace.core.integrations.business_parameters import (
                apply_business_parameters,
            )
            resolved = apply_business_parameters(config, field_catalog=remote)
            validate_target(resolved, field_catalog=remote)
            errors = target_constraint_errors(resolved.to_dict(), remote)
            if errors:
                return invalid([
                    {
                        "step": "mapping",
                        "field": "target_metadata",
                        "code": "target_constraint_invalid",
                        "message": message,
                    }
                    for message in errors
                ])
    except (ValueError, TypeError, KeyError) as error:
        return invalid([configuration_issue(error)])

    return {
        "valid": True,
        "ready_for_enable": True,
        "issues": issues,
        "errors": [],
        "warnings": [item["message"] for item in issues],
        "config": reviewed,
        "scope": "configuration_only",
        "target_written": False,
        "message": "仅配置结构通过；不代表来源、目标凭据或业务写入已验证。",
    }


@router.get("/v1/integration/tasks/{task_id}")
def task(request: Request, task_id: str):
    value = service(request).configurations.get_draft(task_id)
    if value is None:
        raise HTTPException(404, "任务不存在。")
    return value


@router.get("/v1/integration/tasks/{task_id}/published")
def published_task(request: Request, task_id: str):
    return get_config(request, task_id)


@router.post("/v1/integration/tasks")
@serialize_dispatch
def create_task(request: Request, payload: dict):
    orgs.verify_draft(service(request).store, payload)
    config = normalize_task_draft(payload)
    if payload.get("enabled") or payload.get("status") == "enabled":
        raise HTTPException(409, "新任务请先保存并校验，再显式启用。")
    if service(request).configurations.get_draft(config["id"]) is not None:
        raise HTTPException(409, "任务ID已存在，请重新载入或使用新的任务ID。")
    normalized = preserve_confirmation_audit(None, config)
    normalized["enabled"] = False
    normalized["status"] = "saved"
    result = service(request).configurations.save_draft(normalized, create=True)
    log_activity(request, "integration", "新建任务", "success", object_id=config["id"])
    return result


@router.put("/v1/integration/tasks/{task_id}")
@serialize_dispatch
def save_task(request: Request, task_id: str, payload: dict):
    orgs.verify_draft(service(request).store, payload)
    config = normalize_task_draft(payload)
    if config["id"] != task_id:
        raise HTTPException(422, "地址任务ID与配置ID不一致。")
    old = service(request).configurations.get_draft(task_id)
    if old is None:
        if service(request).store.settings(f"integration-deleted-config:{task_id}:"):
            raise HTTPException(409, "任务已被删除，不能用旧编辑窗口重新保存；如需重建请显式新建任务。")
        return create_task(request, payload)
    normalized = preserve_confirmation_audit(old, config)
    normalized["revision"] = payload.get("revision")
    try:
        result = service(request).configurations.save_draft(normalized)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    log_activity(request, "integration", "保存任务", "success", object_id=task_id)
    return result


@router.delete("/v1/integration/tasks/{task_id}")
@serialize_dispatch
def delete_task(request: Request, task_id: str, expected_version: int = Query(ge=1),
                expected_revision: int | None = Query(default=None, ge=1)):
    # Shares the configuration gate with Save/Submit so an accepted run finishes first.
    value = task(request, task_id)
    if value["version"] != expected_version:
        raise HTTPException(409, "配置版本已改变，请刷新后重新确认删除。")
    try:
        service(request).configurations.delete(task_id, expected_version=expected_version, expected_revision=expected_revision)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    log_activity(request, "integration", "删除任务", "success", object_id=task_id)
    return {"task_id": task_id, "deleted": True, "version": expected_version,
            "history_preserved": True, "recovery_snapshot_saved": True, "target_written": False}


@router.post("/v1/integration/tasks/{task_id}/copy")
@serialize_dispatch
def copy_task(request: Request, task_id: str, payload: CopyTaskRequest):
    source = task(request, task_id)
    if source["version"] != payload.expected_version:
        raise HTTPException(409, "原任务版本已改变，请刷新后重新确认复制。")
    try:
        service(request).configurations._require_current(task_id, payload.expected_version, payload.expected_revision)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    copied = deepcopy(source)
    copied.update(id="task-" + secrets.token_hex(16), name=source["name"] + "（副本）",
                  version=1, enabled=False, status="saved")
    # Configuration is reusable; prior validation/confirmation evidence is not.
    for key in ("confirmation_records", "confirmation_review_binding", "target_metadata_review"):
        copied.get("target_options", {}).pop(key, None)
    copied = preserve_confirmation_audit(None, copied)
    result = service(request).configurations.save_draft(copied, create=True)
    log_activity(request, "integration", "复制任务", "success", object_id=result["id"],
                 detail=f"来源任务 {task_id} · 版本 {source['version']}")
    return result


def validate_publication(request: Request, value: dict) -> dict:
    """The same full gate protects publishing and enabling a published task."""
    orgs.verify_draft(service(request).store, value, required=True)
    config = IntegrationConfig.from_dict(dict(value, enabled=False, status="saved"))
    if config.target_options.get('org_routes'):
        from .core.integrations.org_routing import MASTER_TYPES
        if config.target_type not in MASTER_TYPES | {'purchase_order','purchase_in_stock'}:
            raise HTTPException(409,'当前目标对象未完成按组织投递验证，不能发布或启用。')
    review = dependency_review(value)
    if review["issues"]:
        raise HTTPException(409, "；".join(item["message"] for item in review["issues"]))
    validate_target(config, check_defaults=False)
    trigger_errors = trigger_configuration_review(value)
    if trigger_errors:
        raise HTTPException(409, "；".join(trigger_errors))
    binding = service(request).targets.binding(config)
    if binding.get("status") == "unbound":
        raise HTTPException(409, "目标连接未绑定，不能发布或启用。")
    source_errors = source_catalog_review(value, service(request).sources)
    if source_errors:
        raise HTTPException(409, "；".join(source_errors))
    remote = refresh_task_target_fields(request, value)
    from jev_workspace.core.integrations.business_parameters import (
        apply_business_parameters,
    )
    resolved = apply_business_parameters(config, field_catalog=remote)
    validate_target(resolved, field_catalog=remote)
    errors = target_constraint_errors(resolved.to_dict(), remote)
    if errors:
        raise HTTPException(409, "；".join(errors))
    if config.target_options.get("org_routes"):
        from jev_workspace.core.integrations.org_routing import (
            check_routes,
            resolve_route,
        )
        try:
            for code in check_routes(config):
                selected, _ = resolve_route(config, code, service(request).targets)
                if selected.target_profile_id == config.target_profile_id:
                    continue
                catalog = refresh_task_target_fields(request, selected.to_dict())
                bound = apply_business_parameters(selected, field_catalog=catalog)
                validate_target(bound, field_catalog=catalog)
                issues = target_constraint_errors(bound.to_dict(), catalog)
                if issues:
                    raise ValueError("；".join(issues))
        except ValueError as exc:
            raise HTTPException(409, f"组织绑定核验失败：{exc}") from exc
    return remote


@router.post("/v1/integration/tasks/{task_id}/publish")
@serialize_dispatch
def publish_task(request: Request, task_id: str, payload: PublicationRequest):
    value = task(request, task_id)
    repository = service(request).configurations
    try:
        repository._require_current(task_id, payload.expected_version, payload.expected_revision)
        metadata = validate_publication(request, value) if value["has_unpublished_changes"] else None
        result = repository.publish(task_id, **payload.model_dump(), target_metadata=metadata)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    if value["has_unpublished_changes"]:
        log_activity(request, "integration", "发布任务", object_id=task_id,
                     detail=f"发布版本 v{result['published_version']}")
    return result


@router.post("/v1/integration/tasks/{task_id}/discard-draft")
@serialize_dispatch
def discard_task_draft(request: Request, task_id: str, payload: PublicationRequest):
    task(request, task_id)
    try:
        result = service(request).configurations.discard_draft(task_id, **payload.model_dump())
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    log_activity(request, "integration", "放弃草稿修改", object_id=task_id)
    return result


@router.post("/v1/integration/tasks/{task_id}/status")
@serialize_dispatch
def set_task_status(request: Request, task_id: str, payload: StatusRequest):
    task(request, task_id)
    repository = service(request).configurations
    try:
        repository._require_current(task_id, payload.expected_version, payload.expected_revision)
        value = repository.get(task_id)
        if value is None:
            raise HTTPException(409, "任务尚未发布，请先发布草稿，再启用任务。")
        if payload.status == "enabled":
            validate_publication(request, value)
        result = repository.set_status(task_id, enabled=payload.status == "enabled",
            expected_version=payload.expected_version, expected_revision=payload.expected_revision)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    log_activity(request, "integration", "启用任务" if result["enabled"] else "停用任务", object_id=task_id)
    return result


@router.post("/v1/integration/tasks/{task_id}/preview")
def preview(request: Request, task_id: str, payload: PreviewRequest):
    value = task(request, task_id)
    orgs.verify_draft(service(request).store, value, required=True)
    config = IntegrationConfig.from_dict(dict(value, enabled=False, status="saved"))
    result = service(request).preview_configuration(config, **payload.model_dump())
    return dict(result, configuration_scope="draft", draft_revision=value["revision"],
                published_version=value["published_version"])


@router.get("/v1/integration/tasks/{task_id}/inspection")
def inspection_description(request: Request, task_id: str):
    config = get_config(request, task_id)
    return TaskInspection.describe(config)


@router.post("/v1/integration/tasks/{task_id}/inspection")
def inspection_run(request: Request, task_id: str, payload: InspectionRequest):
    if not payload.confirm_readonly:
        raise HTTPException(422, "只读核查需要明确确认不会写入来源或目标。")
    config = get_config(request, task_id)
    orgs.verify_draft(service(request).store, config)
    return TaskInspection(
        service(request).configurations, service(request).targets
    ).run(config)


@router.post("/v1/integration/tasks/{task_id}/reconciliation")
def reconciliation_run(request: Request, task_id: str, payload: ReconciliationRequest):
    config = get_config(request, task_id)
    orgs.verify_draft(service(request).store, config)
    selection = ReconciliationSelection(
        fields=tuple(payload.fields),
        keys=tuple(payload.keys),
        detail_fields=tuple(payload.detail_fields),
        detail_keys=tuple(payload.detail_keys),
    )
    return TaskReconciliation(service(request)).run(config, selection)


@router.get("/v1/integration/tasks/{task_id}/readonly-runs")
def readonly_runs(
    request: Request, task_id: str, limit: int = Query(default=50, ge=1, le=100)
):
    get_config(request, task_id)
    return {"items": service(request).readonly_tasks.list_tasks(task_id)[:limit]}


@router.get("/v1/integration/tasks/{task_id}/readonly-plan")
def readonly_plan(request: Request, task_id: str):
    get_config(request, task_id)
    return service(request).readonly_tasks.plan_status(task_id)


@router.get("/v1/integration/organizations")
def organization_catalog(request: Request):
    return orgs.describe(service(request).store)


@router.post("/v1/integration/organizations")
@serialize_dispatch
def organization_create(request: Request, payload: orgs.Organization):
    return orgs.change(service(request).store, None, payload, payload.revision)


@router.put("/v1/integration/organizations/{oid}")
@serialize_dispatch
def organization_update(request: Request, oid: str, payload: orgs.Organization):
    return orgs.change(service(request).store, oid, payload, payload.revision)


@router.delete("/v1/integration/organizations/{oid}")
@serialize_dispatch
def organization_delete(request: Request, oid: str, revision: str):
    return orgs.change(service(request).store, oid, None, revision)


@router.get("/v1/integration/sources")
def sources(request: Request):
    items = [connections.public(x) for x in service(request).store.settings("source:")]
    return {"items": items, "total": len(items)}


@router.get("/v1/integration/sources/{source_id}")
def source_detail(request: Request, source_id: str):
    value = next(
        (x for x in service(request).sources.sources() if x["id"] == source_id), None
    )
    if value is None:
        raise HTTPException(404, "来源连接不存在。")
    return connections.public(connections.current(service(request), "source", source_id))


@router.put("/v1/integration/sources/{source_id}")
@serialize_dispatch
def save_source(request: Request, source_id: str, payload: ConnectionRequest):
    if payload.config.get("id") != source_id:
        raise HTTPException(422, "来源ID不一致。")
    result = connections.save(service(request), "source", source_id, payload)
    log_activity(request, "integration", "保存来源连接", "success", object_id=source_id)
    return result


@router.get("/v1/integration/sources/{source_id}/nx-token-sync")
def nx_token_sync_status(request: Request, source_id: str):
    synchronizer = getattr(request.app.state, "nx_token_sync", None)
    if synchronizer is None:
        raise HTTPException(503, "NX令牌同步服务尚未就绪。")
    try:
        return synchronizer.status(source_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None


@router.post("/v1/integration/sources/{source_id}/nx-token-sync/refresh")
def nx_token_sync_refresh(request: Request, source_id: str):
    synchronizer = getattr(request.app.state, "nx_token_sync", None)
    if synchronizer is None:
        raise HTTPException(503, "NX令牌同步服务尚未就绪。")
    try:
        result = synchronizer.refresh(source_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    log_activity(request, "integration", "刷新NX调用令牌", "success", object_id=source_id)
    return result


@router.post("/v1/integration/sources/discover-databases")
def discover_databases(request: Request, payload: ConnectionRequest):
    return {
        "items": service(request).sources.discover_databases(
            payload.config, payload.password
        )
    }


@router.get("/v1/integration/sources/{source_id}/tables")
def tables(request: Request, source_id: str):
    value = source_detail(request, source_id)
    if not value.get("password_saved"):
        raise HTTPException(409, "来源连接未配置密码，请先在连接维护中保存只读凭据。")
    return {"items": service(request).sources.tables(source_id)}


@router.get("/v1/integration/sources/{source_id}/columns")
def columns(
    request: Request,
    source_id: str,
    schema: str = Query(default="dbo"),
    table: str = Query(min_length=1, max_length=128),
):
    return {
        "items": service(request).sources.columns(source_id, schema, table),
        "key_candidates": service(request).sources.key_candidates(
            source_id, schema, table
        ),
    }


@router.get("/v1/integration/targets")
def targets(request: Request):
    items = [connections.public(x) for x in service(request).store.settings("integration-target:")]
    return {"items": items, "total": len(items)}


@router.get("/v1/integration/targets/{profile_id}")
def target_detail(request: Request, profile_id: str):
    value = next(
        (x for x in service(request).targets.list() if x["id"] == profile_id), None
    )
    if value is None:
        raise HTTPException(404, "目标连接不存在。")
    return connections.public(connections.current(service(request), "target", profile_id))


@router.put("/v1/integration/targets/{profile_id}")
@serialize_dispatch
def save_target(request: Request, profile_id: str, payload: ConnectionRequest):
    if payload.config.get("id") != profile_id:
        raise HTTPException(422, "目标连接ID不一致。")
    result = connections.save(service(request), "target", profile_id, payload)
    log_activity(
        request, "integration", "保存目标连接", "success", object_id=profile_id
    )
    return result


@router.get("/v1/integration/sources/{source_id}/usage")
@serialize_dispatch
def source_usage(request: Request, source_id: str):
    return connections.usage(service(request), "source", source_id)


@router.get("/v1/integration/targets/{profile_id}/usage")
@serialize_dispatch
def target_usage(request: Request, profile_id: str):
    return connections.usage(service(request), "target", profile_id)


@router.delete("/v1/integration/sources/{source_id}")
@serialize_dispatch
def delete_source(request: Request, source_id: str, expected_revision: str = Query(pattern=r"^[a-f0-9]{64}$")):
    result = connections.delete(service(request), "source", source_id, expected_revision)
    log_activity(request, "integration", "删除来源连接", "success", object_id=source_id)
    return result


@router.delete("/v1/integration/targets/{profile_id}")
@serialize_dispatch
def delete_target(request: Request, profile_id: str, expected_revision: str = Query(pattern=r"^[a-f0-9]{64}$")):
    result = connections.delete(service(request), "target", profile_id, expected_revision)
    log_activity(request, "integration", "删除目标连接", "success", object_id=profile_id)
    return result


@router.post("/v1/integration/targets/discover-accounts")
def discover_accounts(request: Request, payload: dict):
    return {"items": service(request).targets.discover_accounts(payload)}


@router.post("/v1/integration/targets/test")
def test_target(request: Request, payload: ConnectionRequest):
    if not payload.password:
        value = next(
            (
                x
                for x in service(request).targets.list()
                if x["id"] == payload.config.get("id")
            ),
            {},
        )
        if not value.get("password_saved"):
            raise HTTPException(409, "目标连接未配置密码，请先保存或输入凭据后再测试。")
    return service(request).targets.probe_draft(payload.config, payload.password)


@router.get("/v1/integration/targets/{profile_id}/organizations")
def organizations(request: Request, profile_id: str):
    return {"items": service(request).targets.organizations(profile_id)}


@router.get("/v1/integration/status")
def integration_status(request: Request):
    integration = service(request)
    sources = integration.sources.sources()
    targets = integration.targets.list()
    return {
        "status": "ready",
        "source_count": len(sources),
        "target_count": len(targets),
        "outbox": integration.store.stats(),
        "readonly_runs": _integration_run_count(integration.store),
    }


def _integration_run_count(store) -> int:
    with store._lock:
        return int(
            store._connection.execute(
                "SELECT COUNT(*) FROM integration_runs"
            ).fetchone()[0]
        )


def _integration_logs(store, limit: int) -> list[dict]:
    with store._lock:
        run_rows = store._connection.execute(
            "SELECT summary_json FROM integration_runs ORDER BY started_at DESC, sequence DESC LIMIT ?",
            (limit,),
        ).fetchall()
        outbox_rows = store._connection.execute(
            "SELECT outbox_id, source_system, source_document_id, source_document_no, document_type, status, "
            "kingdee_save_status, kingdee_submit_status, error_code, created_at, updated_at, finished_at, performance_json "
            "FROM kingdee_outbox ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    import json

    items = []
    allowed = {
        "run_id",
        "config_id",
        "status",
        "mode",
        "started_at",
        "finished_at",
        "error_code",
        "document_count",
        "error_count",
        "source_count",
        "matched_count",
        "target_written",
        "dispatch_allowed",
    }
    for row in run_rows:
        try:
            summary = json.loads(row[0])
        except (TypeError, ValueError):
            summary = {}
        item = {key: summary.get(key) for key in allowed if key in summary}
        item.update({"kind": "readonly_run", "action": "只读预检"})
        items.append(item)
    for row in outbox_rows:
        items.append(
            {
                "kind": "outbox",
                "action": "集成投递",
                "run_id": row["outbox_id"],
                "config_id": row["document_type"],
                "task_id": str(row["source_system"] or "").removeprefix("nx-task:"),
                "source_system": row["source_system"],
                "status": row["status"],
                "source_document_id": row["source_document_id"],
                "source_document_no": row["source_document_no"],
                "kingdee_save_status": row["kingdee_save_status"],
                "kingdee_submit_status": row["kingdee_submit_status"],
                "performance": json.loads(row["performance_json"]),
                "error_code": row["error_code"],
                "started_at": row["created_at"],
                "updated_at": row["updated_at"],
                "finished_at": row["finished_at"],
            }
        )
    return sorted(
        items,
        key=lambda item: (
            item.get("updated_at")
            or item.get("finished_at")
            or item.get("started_at")
            or ""
        ),
        reverse=True,
    )[:limit]


@router.get("/v1/integration/logs")
def integration_logs(request: Request, limit: int = Query(default=100, ge=1, le=500)):
    items = _integration_logs(service(request).store, limit)
    activity = getattr(request.app.state, "activity_log", None)
    if activity is not None:
        items.extend(activity.list("integration", limit))
    items.sort(
        key=lambda item: (
            item.get("updated_at")
            or item.get("timestamp")
            or item.get("finished_at")
            or item.get("started_at")
            or ""
        ),
        reverse=True,
    )
    return {"items": items[:limit], "limit": limit}


@router.get("/v1/integration/catalog")
def catalog():
    # Display labels only; capabilities/fields come from the actual existing adapter.
    labels = {
        "department": "部门",
        "customer": "客户",
        "purchase_requisition": "采购申请单",
        "supplier": "供应商",
        "material_group": "存货组",
        "material": "存货档案",
        "purchase_order": "采购订单",
        "purchase_in_stock": "采购入库",
        "purchase_return": "采购退货",
        "other_out_stock": "生产领料（其他出）",
        "production_return": "生产退料（其他入）",
        "sales_order": "销售订单",
        "production_in_stock": "简单生产入库",
        "sales_out_stock": "销售出库",
        "stock_gain": "盘盈单",
        "stock_loss": "盘亏单",
        "warehouse": "仓库",
        "unit_group": "计量组",
        "unit": "单位",
    }
    # These are controlled values, not a free-form constant editor.  Values
    # that belong to a concrete target field are added from the live account
    # QueryBusinessInfo response by the task editor after the target is bound.
    # Keep the legacy flat list for API consumers, while exposing groups for the
    # field-mapping directory.
    global_parameter_groups = [
        {
            "key": "account_defaults",
            "label": "历史参数预设（待目标核对）",
            "description": "历史配置预设，不代表当前账套默认值；必须核对目标后显式选用。",
            "items": [
                {"key": "kingdee.stock_status_code", "label": "库存状态编码", "value": JEV_GLOBAL_PARAMETER_VALUES["kingdee.stock_status_code"],
                 "type": "text", "description": "当前目标账套内的默认库存状态编码；如账套规则不同，应先调整JEV参数。"},
                {"key": "kingdee.settle_currency_code", "label": "结算币别编码", "value": JEV_GLOBAL_PARAMETER_VALUES["kingdee.settle_currency_code"],
                 "type": "text", "description": "当前目标账套内的默认结算币别编码；如账套规则不同，应先调整JEV参数。"},
                {"key": "kingdee.round_type_code", "label": "舍入类型编码", "value": JEV_GLOBAL_PARAMETER_VALUES["kingdee.round_type_code"],
                 "type": "text", "description": "当前目标账套内的默认舍入类型 Value；用于计量组、计量单位等主数据。必须传目标系统有效 Value，不是显示名称或序号。"},
                {"key": "kingdee.barcode_type_default", "label": "条码类型 · 默认", "value": JEV_GLOBAL_PARAMETER_VALUES["kingdee.barcode_type_default"],
                 "type": "enum", "description": "BD_MATERIAL.FBarCodeEntity_CMK.FCodeType_CMK 的有效 Value：0=默认；只有建立条码明细行时使用。"},
                {"key": "kingdee.barcode_type_auxiliary", "label": "条码类型 · 辅助", "value": JEV_GLOBAL_PARAMETER_VALUES["kingdee.barcode_type_auxiliary"],
                 "type": "enum", "description": "BD_MATERIAL.FBarCodeEntity_CMK.FCodeType_CMK 的有效 Value：1=辅助；只有建立条码明细行时使用。"},
                {"key": "kingdee.over_control_mode_min_issue", "label": "超额控制方式 · 最小发料批量", "value": JEV_GLOBAL_PARAMETER_VALUES["kingdee.over_control_mode_min_issue"],
                 "type": "enum", "description": "BD_MATERIAL.SubHeadEntity5.FOverControlMode 的有效 Value：1=最小发料批量。"},
                {"key": "kingdee.over_control_mode_allow", "label": "超额控制方式 · 允许超发", "value": JEV_GLOBAL_PARAMETER_VALUES["kingdee.over_control_mode_allow"],
                 "type": "enum", "description": "BD_MATERIAL.SubHeadEntity5.FOverControlMode 的有效 Value：2=允许超发。"},
                {"key": "kingdee.over_control_mode_loss", "label": "超额控制方式 · 按损耗率超发", "value": JEV_GLOBAL_PARAMETER_VALUES["kingdee.over_control_mode_loss"],
                 "type": "enum", "description": "BD_MATERIAL.SubHeadEntity5.FOverControlMode 的有效 Value：4=按损耗率超发。"},
                {"key": "kingdee.over_control_mode_forbid", "label": "超额控制方式 · 不允许超发", "value": JEV_GLOBAL_PARAMETER_VALUES["kingdee.over_control_mode_forbid"],
                 "type": "enum", "description": "BD_MATERIAL.SubHeadEntity5.FOverControlMode 的有效 Value：3=不允许超发。"},
            ],
        },
    ]
    global_parameters = [
        {**item, "group": group["label"]}
        for group in global_parameter_groups
        for item in group["items"]
    ]
    return {
        "types": [
            {
                "code": code,
                "label": label,
                "form_id": FORM_IDS[code],
                # Unbound object choices describe transport capabilities only.
                # Account-specific fields must be fetched from the target, not
                # silently seeded from the historical per-object whitelist.
                "fields": [],
                "field_authority": "unbound",
                "action_chains": (
                    target_action_chains(
                        "kingdee",
                        "production_return_misc" if code == "production_return" else code,
                    )
                ),
                "metadata_status": "account_metadata_required",
            }
            for code, label in labels.items()
        ],
        "global_parameters": global_parameters,
        "global_parameter_groups": global_parameter_groups,
        "functions": [asdict(x) for x in FUNCTIONS if x.visible],
        "variables": [asdict(x) for x in VARIABLES],
        "business_parameters": [
            {"key": path, "label": label, "type": kind, "editable": editable}
            for path, label, kind, editable in COMMON_PARAMETER_SPECS
        ],
        "trigger_selectors": [
            {"code": "record_id", "label": "按 RecordID 触发（例如 4571）"},
            {"code": "business_no", "label": "按业务编号触发（保留前导零）"},
        ],
    }


@router.post("/v1/integration/expressions/parse")
def expression_parse(payload: ExpressionRequest):
    node = parse_expression(payload.expression)
    result = {"node": node.to_dict(), "expression": format_expression(node)}
    if payload.filter_context is not None:
        context = payload.filter_context
        result["check"] = check_filter(node, context.source_fields, context.shared_variables)
    return result


def _validate_ocr_rules(rules: dict) -> None:
    if not isinstance(rules, dict):
        raise HTTPException(422, "OCR模板规则必须是JSON对象。")
    fields = rules.get("fields", {})
    if not isinstance(fields, dict):
        raise HTTPException(422, "OCR模板规则的 fields 必须是对象。")
    allowed = {"pattern", "min_length", "max_length", "anchor", "confidence_threshold"}
    for field_name, rule in fields.items():
        if not isinstance(field_name, str) or not field_name.strip() or not isinstance(rule, dict):
            raise HTTPException(422, "OCR模板字段规则必须使用非空字段名和对象值。")
        unknown = set(rule) - allowed
        if unknown:
            raise HTTPException(422, f"OCR模板规则包含不支持的参数：{', '.join(sorted(unknown))}。")
        pattern = rule.get("pattern")
        if pattern is not None:
            if not isinstance(pattern, str) or len(pattern) > 500:
                raise HTTPException(422, f"字段 {field_name} 的 pattern 必须是500字符以内的字符串。")
            try:
                re.compile(pattern)
            except re.error as error:
                raise HTTPException(422, f"字段 {field_name} 的 pattern 无效：{error}。") from None
        for key in ("min_length", "max_length"):
            value = rule.get(key)
            if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > 10000):
                raise HTTPException(422, f"字段 {field_name} 的 {key} 必须是0到10000的整数。")
        if rule.get("min_length") is not None and rule.get("max_length") is not None and rule["min_length"] > rule["max_length"]:
            raise HTTPException(422, f"字段 {field_name} 的最小长度不能大于最大长度。")
        if rule.get("anchor") is not None and (not isinstance(rule["anchor"], str) or len(rule["anchor"]) > 200):
            raise HTTPException(422, f"字段 {field_name} 的 anchor 必须是200字符以内的字符串。")
        threshold = rule.get("confidence_threshold")
        if threshold is not None and (not isinstance(threshold, (int, float)) or isinstance(threshold, bool) or not 0 <= threshold <= 1):
            raise HTTPException(422, f"字段 {field_name} 的 confidence_threshold 必须在0到1之间。")


def _ocr_template(request: Request, template_id: str | None):
    if not template_id:
        return None
    store = request.app.state.kingdee_service.store
    value = store.setting("ocr-templates") or {"items": []}
    for item in value.get("items", []):
        if item.get("id") == template_id:
            return item
    raise HTTPException(404, "识别模板不存在。")


def _card_number_candidates(response: dict) -> list[tuple[str, float]]:
    return rank_card_candidates([
        (value, float(item.get("confidence", 0) or 0))
        for item in response.get("raw_ocr_lines", []) if isinstance(item, dict)
        for value in numbers_in_text(str(item.get("text", "")))
    ])


def _apply_card_template_rule(response: dict) -> None:
    fields = response.setdefault("fields", {})
    candidates = _card_number_candidates(response)
    field = fields.get("card_number")
    if isinstance(field, dict) and field.get("value"):
        value = re.sub(r"[ -]", "", str(field["value"]))
        candidates = rank_card_candidates([*candidates, (value, field.get("confidence") or 0)])
    if not candidates:
        return
    value, confidence = candidates[0]
    valid = valid_card_number(value)
    warnings = [] if valid else ["卡号长度或校验位未通过，禁止自动补位"]
    fields["card_number"] = {"value":value, "confidence":confidence, "valid":valid, "warnings":warnings}


def _apply_ocr_template_rules(response: dict, template: dict) -> dict:
    processing = response.setdefault("processing", {})
    processing["template_id"] = template["id"]
    processing["template_version"] = template.get("version", 1)
    processing["template_kind"] = template.get("kind", "custom")
    processing["template_rules_applied"] = True
    if template.get("kind") == "card":
        _apply_card_template_rule(response)
    raw_text = "\n".join(str(item.get("text", "")) for item in response.get("raw_ocr_lines", []) if isinstance(item, dict))
    failures = [name for name, field in response.get("fields", {}).items()
                if isinstance(field, dict) and field.get("valid") is False]
    for field_name, rule in (template.get("rules") or {}).get("fields", {}).items():
        field = response.setdefault("fields", {}).get(field_name)
        pattern = rule.get("pattern")
        if not isinstance(field, dict) and pattern:
            match = re.search(pattern, raw_text, flags=re.MULTILINE)
            if match:
                field = {"value": match.group(0), "confidence": max((item.get("confidence", 0.0) for item in response.get("raw_ocr_lines", []) if isinstance(item, dict)), default=0.0), "valid": True, "warnings": []}
                response["fields"][field_name] = field
        if not isinstance(field, dict):
            continue
        value = field.get("value")
        value_text = "" if value is None else str(value)
        field_warnings = list(field.get("warnings") or [])
        if value is None or value_text == "":
            continue
        if pattern and re.fullmatch(pattern, value_text) is None:
            field_warnings.append("未通过模板正则规则")
        if rule.get("min_length") is not None and len(value_text) < rule["min_length"]:
            field_warnings.append("长度小于模板最小值")
        if rule.get("max_length") is not None and len(value_text) > rule["max_length"]:
            field_warnings.append("长度超过模板最大值")
        if rule.get("anchor") and rule["anchor"] not in raw_text:
            field_warnings.append("未找到模板锚点")
        threshold = rule.get("confidence_threshold")
        if threshold is not None and (field.get("confidence") is None or field["confidence"] < threshold):
            field_warnings.append("置信度低于模板阈值")
        if field_warnings:
            field["valid"] = False
            field["warnings"] = list(dict.fromkeys(field_warnings))
            failures.append(field_name)
    if failures:
        response["review_required"] = True
        response["status"] = "needs_review"
        response["warnings"] = list(dict.fromkeys([*(response.get("warnings") or []), "模板规则未通过：" + "、".join(dict.fromkeys(failures))]))
        completion = response.get("completion")
        if isinstance(completion, dict):
            completion["complete"] = False
            completion["eligible_for_nx"] = False
    return response


def _ocr_template_item(*, name: str, kind: str, sample_count: int = 0, rules: dict | None = None, model: str = "RapidOCR / ONNX Runtime", sample_summary: dict | None = None) -> dict:
    """Create a built-in or manually-created template without sample inference.

    The identity/card templates are provisioned from the existing recognition
    contract.  Uploading samples is a later calibration step; it never creates
    a new template and never changes the base OCR model.
    """
    now = datetime.now(UTC).isoformat(timespec="seconds")
    initial_rules = rules or _default_ocr_rules(kind)
    parameters = {
        "confidence_threshold": 0.90,
        "anchor_tolerance": 0.15,
        "min_samples_for_calibration": 3,
        "initial_confidence_percent": 90,
    }
    return {
        "id": "ocr-" + secrets.token_hex(6), "name": name, "kind": kind,
        "sample_count": sample_count,
        "sample_summary": sample_summary or {"processed": 0, "succeeded": 0, "failed": 0},
        "model": model, "rules": initial_rules, "initial_rules": initial_rules,
        "parameters": parameters, "initial_parameters": dict(parameters),
        "locked_parameters": ["confidence_threshold", "initial_confidence_percent"],
        "status": "tested" if sample_count else "ready",
        "version": 1, "created_at": now, "updated_at": now,
        "last_sample_test_at": now if sample_count else None,
        "reset_available": True,
        "parameter_notes": {
            "purpose": "基于原有识别逻辑进行字段定位、清洗和校验；样本用于补充位置捕捉和校正，不改变基础 OCR 模型。",
            "range": "初始置信度为 90%；confidence_threshold 取 0 到 1；anchor_tolerance 取 0 到 1；min_samples_for_calibration 为正整数。",
            "locked": "身份证和银行卡模板首次建立时的初始参数锁定为 90% 以上；追加样本可优化定位和校正参数，人工调整后可恢复初始值。",
        },
    }


def _default_ocr_rules(kind: str) -> dict:
    if kind == "identity":
        return {"fields": {"id_number": {"pattern": r"^[0-9Xx]{18}$", "confidence_threshold": 0.90}}}
    if kind == "card":
        return {"fields": {"card_number": {"pattern": r"^[0-9 -]{13,23}$", "confidence_threshold": 0.90}}}
    return {"fields": {}}


def _ensure_builtin_ocr_templates(store) -> list[dict]:
    """Ensure the two fixed templates exist and have a >=90% baseline.

    This is an idempotent data migration for older snapshots that contained
    templates created by the removed sample-to-template flow.
    """
    value = store.setting("ocr-templates") or {"items": []}
    items = list(value.get("items", []))
    changed = False
    labels = {"identity": "身份证识别模板", "card": "银行卡卡号识别模板"}
    for kind, name in labels.items():
        item = next((x for x in items if x.get("kind") == kind), None)
        if item is None:
            items.append(_ocr_template_item(name=name, kind=kind))
            changed = True
            continue
        if item.get("name") in {"证件识别示例模板", "卡片识别示例模板"}:
            item["name"] = name
            changed = True
        baseline = dict(item.get("initial_parameters") or {})
        current = dict(item.get("parameters") or {})
        if float(baseline.get("confidence_threshold", 0) or 0) < 0.90:
            baseline["confidence_threshold"] = 0.90
            changed = True
        if float(current.get("confidence_threshold", 0) or 0) < 0.90:
            current["confidence_threshold"] = 0.90
            changed = True
        baseline["initial_confidence_percent"] = 90
        current["initial_confidence_percent"] = 90
        item["initial_parameters"] = baseline
        item["parameters"] = current
        rules = dict(item.get("rules") or {"fields": {}})
        initial_rules = dict(item.get("initial_rules") or _default_ocr_rules(kind))
        for rule_set in (rules, initial_rules):
            for rule in (rule_set.get("fields") or {}).values():
                if isinstance(rule, dict) and float(rule.get("confidence_threshold", 0) or 0) < 0.90:
                    rule["confidence_threshold"] = 0.90
                    changed = True
        item["rules"] = rules
        item["initial_rules"] = initial_rules
        item["locked_parameters"] = list(dict.fromkeys([*(item.get("locked_parameters") or []), "confidence_threshold", "initial_confidence_percent"]))
        item.setdefault("reset_available", True)
        item.setdefault("parameter_notes", _ocr_template_item(name=name, kind=kind)["parameter_notes"])
    if changed or len(items) != len(value.get("items", [])):
        value["items"] = items
        store.put_setting("ocr-templates", value)
    return items


def _ocr_result_confidence(response: dict) -> float:
    values = [float(item.get("confidence")) for item in response.get("fields", {}).values() if isinstance(item, dict) and isinstance(item.get("confidence"), (int, float))]
    if not values:
        values = [float(item.get("confidence")) for item in response.get("raw_ocr_lines", []) if isinstance(item, dict) and isinstance(item.get("confidence"), (int, float))]
    return round(sum(values) / len(values), 4) if values else 0.0


def _calibrate_ocr_parameters(confidences: list[float], kind: str) -> dict:
    """Build a non-destructive profile from explicit sample uploads.

    OCR confidence is not a truth label, so it must not silently rewrite the
    recognition rules or claim that a model was trained. The fixed 0.90
    baseline remains locked; the sample profile records what was observed and
    is the input for future positional/variant improvements.
    """
    ordered = sorted(confidences)
    mean = round(sum(ordered) / len(ordered), 4) if ordered else 0.0
    p10 = ordered[max(0, int(len(ordered) * 0.10) - 1)] if ordered else 0.0
    p50 = ordered[(len(ordered) - 1) // 2] if ordered else 0.0
    return {
        "confidence_mean": mean,
        "confidence_p10": round(p10, 4),
        "confidence_median": round(p50, 4),
        "confidence_threshold": 0.90,
        "threshold_policy": "locked_initial_0.90",
        "sample_basis": len(confidences),
        "auto_calibrated": bool(confidences),
        "position_capture": "sample-assisted" if confidences else "baseline",
        "calibration_mode": "sample_profile_only",
        "model_training": False,
        "kind": kind,
    }

def _read_ocr_samples(samples: list[UploadFile], kind: str, request: Request) -> dict:
    processed = succeeded = 0
    failures: list[dict] = []
    confidences: list[float] = []
    recognized_fields: set[str] = set()
    positioned_lines = 0
    total_lines = 0
    for sample in samples:
        processed += 1
        try:
            if sample.content_type and not sample.content_type.startswith("image/"):
                raise UnsupportedImageError("上传内容不是图片。")
            content = sample.file.read(MAX_UPLOAD_BYTES + 1)
            if len(content) > MAX_UPLOAD_BYTES:
                raise UnsupportedImageError("样本超过允许大小。")
            if not content:
                raise UnsupportedImageError("样本为空。")
            result = request.app.state.recognition_service.recognize(
                content,
                requested_side=CardSide.UNKNOWN,
                recognition_kind=kind,
            )
            response = to_response(result, reveal_sensitive=True, include_raw_ocr=True).model_dump(mode="json")
            lines = list(getattr(result, "raw_ocr_lines", []) or [])
            total_lines += len(lines)
            positioned_lines += sum(1 for line in lines if getattr(line, "box", None))
            raw_text = "\n".join(str(item.get("text", "")) for item in response.get("raw_ocr_lines", []) if isinstance(item, dict))
            if kind == "card":
                card_value = next((value for value in numbers_in_text(raw_text) if valid_card_number(value)), "")
                if card_value:
                    recognized_fields.add("card_number")
                    succeeded += 1
                else:
                    raise UnsupportedImageError("未从样本 OCR 文本中找到可校验的卡号；样本已处理但需复核。")
            else:
                succeeded += 1
                recognized_fields.update(response.get("fields", {}).keys())
            confidence = _ocr_result_confidence(response)
            if confidence:
                confidences.append(confidence)
        except Exception as error:  # noqa: BLE001 - one bad sample must not abort the batch
            failures.append({"name": sample.filename or "未命名样本", "reason": type(error).__name__ + ": " + str(error)})
        finally:
            sample.file.close()
    calibration = _calibrate_ocr_parameters(confidences, kind)
    calibration["positioned_lines"] = positioned_lines
    calibration["total_lines"] = total_lines
    calibration["position_coverage"] = round(positioned_lines / total_lines, 4) if total_lines else 0.0
    summary = {"processed": processed, "succeeded": succeeded, "failed": processed - succeeded, "failures": failures,
               "recognized_fields": sorted(recognized_fields), "calibration": calibration}
    return summary


@router.get("/v1/workspace/ocr/templates")
def ocr_templates(request: Request, include_examples: bool = Query(default=False)):
    # The directory is seeded from the original recognition logic, never from
    # an uploaded sample.  ``include_examples`` remains accepted for client
    # compatibility but no longer changes the lifecycle.
    items = _ensure_builtin_ocr_templates(request.app.state.kingdee_service.store)
    return {"items": items, "total": len(items)}


@router.post("/v1/workspace/ocr/templates", status_code=201)
def create_ocr_template(request: Request, payload: OcrTemplateRequest):
    _validate_ocr_rules(payload.rules)
    store = request.app.state.kingdee_service.store
    value = store.setting("ocr-templates") or {"items": []}
    if payload.kind in {"identity", "card"} and any(item.get("kind") == payload.kind for item in value.get("items", [])):
        raise HTTPException(409, "身份证和银行卡模板各只有一个固定模板，请在模板详情中追加样本或调整参数。")
    item = _ocr_template_item(name=payload.name, kind=payload.kind, rules=payload.rules, model=payload.model)
    value["items"] = [*value.get("items", []), item]
    store.put_setting("ocr-templates", value)
    log_activity(request, "ocr-template", "创建识别模板", object_id=item["id"], detail="仅创建模板元数据，不从样本自动创建")
    return item


@router.post("/v1/workspace/ocr/template-samples/test")
async def test_ocr_template_samples(
    request: Request,
    template_id: str = Form(...),
    samples: list[UploadFile] = File(default_factory=list),
):
    template = _ocr_template(request, template_id)
    if not samples:
        raise HTTPException(422, "至少上传一个用于校正的样本。")
    summary = await run_in_threadpool(_read_ocr_samples, samples, template.get("kind", "custom"), request)
    store = request.app.state.kingdee_service.store
    value = store.setting("ocr-templates") or {"items": []}
    for item in value.get("items", []):
        if item.get("id") != template_id:
            continue
        previous = item.get("sample_summary") or {}
        previous_fields = set(previous.get("recognized_fields") or [])
        item["sample_count"] = int(item.get("sample_count", 0)) + summary["processed"]
        # Keep only aggregate, non-image metadata. The latest batch is returned
        # separately so the caller can distinguish a new calibration from the
        # cumulative template history.
        item["sample_summary"] = {
            "processed": int(previous.get("processed", 0)) + summary["processed"],
            "succeeded": int(previous.get("succeeded", 0)) + summary["succeeded"],
            "failed": int(previous.get("failed", 0)) + summary["failed"],
            "recognized_fields": sorted(previous_fields | set(summary.get("recognized_fields") or [])),
            "calibration": summary["calibration"],
            "positioned_lines": int(previous.get("positioned_lines", 0)) + summary["calibration"].get("positioned_lines", 0),
            "total_lines": int(previous.get("total_lines", 0)) + summary["calibration"].get("total_lines", 0),
        }
        item["last_sample_summary"] = summary
        item.setdefault("parameters", {}).update({
            "confidence_mean": summary["calibration"].get("confidence_mean", 0.0),
            "confidence_p10": summary["calibration"].get("confidence_p10", 0.0),
            "confidence_median": summary["calibration"].get("confidence_median", 0.0),
            "sample_basis": summary["calibration"].get("sample_basis", 0),
            "position_capture": summary["calibration"].get("position_capture", "sample-assisted"),
            "position_coverage": summary["calibration"].get("position_coverage", 0.0),
            "threshold_policy": "locked_initial_0.90",
            "calibration_mode": "sample_profile_only",
            "model_training": False,
            # The initial threshold is intentionally not replaced by a
            # self-reported confidence value without human truth labels.
            "confidence_threshold": 0.90,
        })
        item["last_sample_test_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        item["status"] = "tested" if summary["succeeded"] else "needs_review"
        item["version"] = int(item.get("version", 1)) + 1
        item["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        store.put_setting("ocr-templates", value)
        log_activity(request, "ocr-template", "补充样本测试", object_id=template_id, detail=f"处理={summary['processed']};成功={summary['succeeded']};失败={summary['failed']}")
        return item
    raise HTTPException(404, "识别模板不存在。")


@router.post("/v1/workspace/ocr/template-parameters/reset")
def reset_ocr_template_parameters(request: Request, payload: OcrTemplateIdRequest):
    template_id = payload.template_id
    store = request.app.state.kingdee_service.store
    value = store.setting("ocr-templates") or {"items": []}
    for item in value.get("items", []):
        if item.get("id") == template_id:
            item["rules"] = item.get("initial_rules", item.get("rules", {"fields": {}}))
            item["parameters"] = dict(item.get("initial_parameters", item.get("parameters", {})))
            item["version"] = int(item.get("version", 1)) + 1
            item["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
            item["status"] = "tested" if item.get("sample_count", 0) else "draft"
            store.put_setting("ocr-templates", value)
            log_activity(request, "ocr-template", "恢复模板初始参数", object_id=template_id)
            return item
    raise HTTPException(404, "识别模板不存在。")


@router.get("/v1/workspace/ocr/logs")
def ocr_logs(request: Request, limit: int = Query(default=100, ge=1, le=500)):
    activity = getattr(request.app.state, "activity_log", None)
    return {"items": activity.list("ocr", limit) if activity else [], "limit": limit}


@router.get("/v1/workspace/ocr/template-logs")
def ocr_template_logs(request: Request, limit: int = Query(default=100, ge=1, le=500)):
    activity = getattr(request.app.state, "activity_log", None)
    items = activity.list("ocr-template", limit) if activity else []
    return {"items": items, "limit": limit}


@router.get("/v1/workspace/ocr/status")
def ocr_status(request: Request):
    warmed = request.app.state.ocr_warmed_up
    return {
        "status": "ready" if warmed else "idle",
        "engine": "RapidOCR / ONNX Runtime",
        "model_status": "warmed_up" if warmed else "lazy_load",
        "persist_uploads": False,
        "image_normalization": {"endpoint":"POST /g/modules/ocr/images/normalize", "inputs":["file", "base64"], "outputs":["base64", "binary"], "size":[1011,638], "manual_corners":True},
        "call_flow": ["GET /g/modules/ocr/status", "GET /g/modules/ocr/templates", "POST /g/modules/ocr/recognitions with template_id"],
    }


@router.post("/v1/workspace/ocr/recognitions")
async def ocr_recognitions(request: Request):
    """Select a template, accept NX file/base64 input, and preserve the OCR response contract."""
    content, values = await read_image_form(request, {"image", "template_id", "requested_side", "reveal_sensitive", "return_image", "print_mode", "corners"})
    template = _ocr_template(request, values.get("template_id"))
    if template is None:
        raise HTTPException(422, "template_id 必填。")
    requested_side = values.get("requested_side", "auto")
    if requested_side not in {"auto", "front", "back"}:
        raise HTTPException(422, "requested_side 必须为 auto/front/back。")
    reveal_sensitive = bool_parameter(values, "reveal_sensitive")
    return_image = bool_parameter(values, "return_image")
    print_mode = bool_parameter(values, "print_mode")
    try:
        result = await run_in_threadpool(
            request.app.state.recognition_service.recognize, content,
            requested_side=CardSide.UNKNOWN if template.get("kind") == "card" or requested_side == "auto" else CardSide(requested_side),
            recognition_kind=template.get("kind"),
        )
        request.app.state.ocr_warmed_up = True
        response = to_response(result, reveal_sensitive=reveal_sensitive, include_raw_ocr=True).model_dump(mode="json")
        response = _apply_ocr_template_rules(response, template)
        if return_image:
            if template.get("kind") not in {"identity", "card"}:
                raise HTTPException(422, "规范裁剪目前仅适用于身份证/银行卡模板。")
            try:
                payload, metadata = await run_in_threadpool(normalized_image, content, corners=values.get("corners"), print_mode=print_mode)
                response["processing"]["normalized_image"] = image_object(payload, metadata)
            except HTTPException as error:
                if error.status_code != 422:
                    raise
                response["processing"]["normalized_image"] = {"status":"needs_corners", "data_base64":None, "message":error.detail}
                response["warnings"] = [*response.get("warnings", []), "normalized_image_needs_corners"]
                response["review_required"] = True
        log_activity(request, "ocr", "模板识别", "success", object_id=template["id"], detail=f"侧面={requested_side}")
        return response
    except Exception as error:
        log_activity(request, "ocr", "模板识别", "failed", object_id=template["id"], detail=type(error).__name__)
        raise


@router.post("/v1/workspace/ocr/images/normalize")
async def ocr_normalize_image(request: Request):
    """Fast crop-only path: no OCR, no sample training and no image persistence."""
    content, values = await read_image_form(request, {"image", "template_id", "corners", "print_mode", "output_type"})
    template = _ocr_template(request, values.get("template_id"))
    if not template or template.get("kind") not in {"identity", "card"}:
        raise HTTPException(422, "请选择身份证或银行卡 template_id。")
    output_type = values.get("output_type", "base64")
    if output_type not in {"base64", "binary"}:
        raise HTTPException(422, "output_type 必须为 base64 或 binary。")
    print_mode = bool_parameter(values, "print_mode")
    try:
        payload, metadata = await run_in_threadpool(normalized_image, content, corners=values.get("corners"), print_mode=print_mode)
        log_activity(request, "ocr", "证件卡片规范裁剪", "success", object_id=template["id"])
        if output_type == "binary":
            return Response(payload, media_type="image/jpeg", headers={"Cache-Control":"no-store", "Content-Disposition":'inline; filename="normalized-card.jpg"'})
        return {"template_id":template["id"], "image":image_object(payload, metadata)}
    except Exception as error:
        log_activity(request, "ocr", "证件卡片规范裁剪", "failed", object_id=template["id"], detail=type(error).__name__)
        raise



@router.get('/v1/integration/target-directory')
def target_directory(request: Request, profile_id: str, account_id: str, form_id: str = '', scope: str = '',
                     purpose: Literal['catalog', 'task', 'inspect', 'picker'] = 'catalog', expected_revision: str = ''):
    """Editor-only, account-bound discovery. No directory calls in the delivery path."""
    from .directory_access import inspect_directory_form
    from .object_directory import directory, licensed_directory
    profile = connections.current(service(request), 'target', profile_id)
    if not account_id or profile['account_id'] != account_id:
        raise HTTPException(409, '目标连接或账套已变化，请重新选择。')
    if expected_revision:
        connections.check_revision(profile, expected_revision, required=True)
    result = directory(request.app.state.settings.root, profile, catalog()['types'])
    result = licensed_directory(result, selectable_only=purpose == 'task')
    if purpose == 'picker':
        result['licenses'] = []
    if not form_id:
        return result
    if scope != result['scope'] or not any(x['form_id'] == form_id and x['license'] != 'denied'
            and x['enabled'] != 'no' and x['permission'] != 'denied' for x in result['items']):
        raise HTTPException(409, '对象不在当前连接可核对的目录中，请刷新目录。')
    return inspect_directory_form(service(request), profile_id, scope, form_id)


class TargetLicenseRequest(StrictModel):
    profile_id: str = Field(min_length=1, max_length=128)
    expected_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    action: Literal['import', 'licenses']
    report: dict | None = None


@router.post('/v1/integration/target-licenses')
def target_license_change(request: Request, payload: TargetLicenseRequest):
    from .directory_access import maintain
    result = maintain(service(request), request.app.state.settings.root, payload)
    log_activity(request, 'integration', '目标许可清单 · ' + payload.action, 'success', object_id=payload.profile_id)
    return result
