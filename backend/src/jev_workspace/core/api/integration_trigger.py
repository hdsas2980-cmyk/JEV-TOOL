"""Fixed-URL NX state synchronization with an explicit delivery/target boundary."""
from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool

from jev_workspace.core.api.auth import (
    NO_STORE,
    has_valid_access_token,
    invalid_access_token_response,
)
from jev_workspace.core.services.kingdee import KingdeeRequestError


class FixedExternalTriggerRequest(BaseModel):
    """Only caller-owned business identity; operational IDs belong to JEV."""
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=1, max_length=64, strict=True)
    record_id: str | None = Field(default=None, min_length=1, max_length=128, strict=True)
    business_no: str | None = Field(default=None, min_length=1, max_length=128, strict=True)

    @model_validator(mode="after")
    def validate_selector(self):
        if (self.record_id is None) == (self.business_no is None):
            raise ValueError("record_id 与 business_no 必须且只能提供一个。")
        for value in (self.task_id, self.record_id, self.business_no):
            if value is not None and (not value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value)):
                raise ValueError("任务及定位值不能为空白或包含控制字符。")
        return self

    def selector(self):
        return {"record_id": self.record_id} if self.record_id is not None else {"business_no": self.business_no}


trigger_router = APIRouter(prefix="/v1/nx/integration", tags=["nx-integration"])


def _external_writeback_payload(result: dict, *, include_target_data: bool = False) -> dict:
    """Compact NX writeback projection with stable, flat target identifiers."""
    source_system = str(result.get("source_system") or "")
    task_id = result.get("trigger_task_id")
    if not task_id and source_system.startswith("nx-task:"):
        task_id = source_system.removeprefix("nx-task:")
    record_id = result.get("source_record_id")
    command_id = result.get("command_id") or result.get("outbox_id")
    failed_operation = next((op for op in ("push", "save", "submit", "audit")
                             if result.get(f"kingdee_{op}_status") in {"failed", "unknown"}), None)
    error_code = result.get("error_code")
    business_rejection = error_code in {"kingdee_save_failed", "kingdee_group_save_failed",
                                       "kingdee_submit_failed", "kingdee_audit_failed", "kingdee_push_failed"}
    rejection_detail = " ".join(str(result.get("error_message") or "").split())[:500] if business_rejection else ""
    payload = {
        "contract_version": 2,
        "task_id": task_id,
        "record_id": record_id,
        "command_id": command_id,
        "lookup_mode": result.get("lookup_mode"),
        "delivery_status": result.get("status", result.get("delivery_status",
            "not_applicable" if str(result.get("lookup_mode", "")).startswith("target_") else "unknown")),
        "target_system": result.get("target_system") or "kingdee",
        "target_type": result.get("document_type") or result.get("target_type"),
        "target_form_id": result.get("form_id") or result.get("target_form_id"),
        "kingdee_fid": result.get("kingdee_fid"),
        "kingdee_bill_no": result.get("kingdee_bill_no"),
        "kingdee_document_status": result.get("kingdee_document_status"),
        "kingdee_document_status_name": result.get("kingdee_document_status_name"),
        "kingdee_forbid_status": result.get("kingdee_forbid_status"),
        "kingdee_status_verified": result.get("kingdee_status_verified") is True,
        "kingdee_document_exists": result.get("kingdee_document_exists"),
        "kingdee_query_status": result.get("kingdee_query_status", "not_queried"),
        "kingdee_status_checked_at": result.get("kingdee_status_checked_at"),
        "failed_operation": failed_operation,
        "error_code": result.get("error_code"),
        "error_message": (rejection_detail or f"目标系统 {failed_operation} 执行失败或结果未确认；请查询命令并核查目标，勿重复创建。") if failed_operation else None,
        "nx_writeback_persisted": False,
    }
    if "kingdee_entry_ids" in result:
        payload["kingdee_entry_ids"] = result["kingdee_entry_ids"]
    if include_target_data:
        raw = result.get("target_data_json")
        if isinstance(raw, str):
            try:
                payload["target_data"] = json.loads(raw)
            except (TypeError, ValueError):
                payload["target_data"] = None
        elif raw is not None:
            payload["target_data"] = raw
        if result.get("target_data_format"):
            payload["target_data_format"] = result["target_data_format"]
    return {key: value for key, value in payload.items() if value is not None}


def _error(error: KingdeeRequestError) -> JSONResponse:
    details = {
        "new_dispatch_started": False,
        "manual_review_required": error.code in {
            "unknown_manual_review", "blocked_existing_document", "target_preflight_blocked"},
        **error.details,
    }
    return JSONResponse(status_code=409, headers=NO_STORE, content={
        "error": error.code, "message": str(error), "details": details,
    })


@trigger_router.post("/external-executions")
async def execute_external_task_fixed(
    request: Request,
    payload: Annotated[FixedExternalTriggerRequest | None, Body()] = None,
    task_id: str | None = Query(default=None, min_length=1, max_length=64),
    record_id: str | None = Query(default=None, min_length=1, max_length=128),
    business_no: str | None = Query(default=None, min_length=1, max_length=128),
    compact: bool = Query(default=False),
) -> JSONResponse:
    """Fixed URL; one explicitly named selector matching the published task."""
    del compact  # All responses are the same safe scalar envelope.
    if not has_valid_access_token(request):
        return invalid_access_token_response("任务触发需要有效的 JWT；仅支持 Authorization: Bearer 请求头。")
    allowed = {"task_id", "record_id", "business_no", "compact"}
    unknown = set(request.query_params) - allowed
    repeated = any(len(request.query_params.getlist(key)) > 1 for key in allowed)
    mixed = payload is not None and any(value is not None for value in (task_id, record_id, business_no))
    if unknown or repeated or mixed:
        return JSONResponse(status_code=422, headers=NO_STORE, content={
            "error": "invalid_external_request",
            "message": "使用 task_id + record_id 或 task_id + business_no；禁止重复参数、同时传两种定位值或混用JSON和Query。",
            "details": {},
        })
    if payload is None:
        try:
            payload = FixedExternalTriggerRequest(task_id=task_id, record_id=record_id, business_no=business_no)
        except ValidationError:
            return JSONResponse(status_code=422, headers=NO_STORE, content={
                "error": "invalid_external_request",
                "message": "必须提供task_id及一种有效定位值：record_id或business_no。",
                "details": {},
            })
    try:
        result = await run_in_threadpool(
            request.app.state.kingdee_service.trigger_task,
            payload.task_id, selector=payload.selector(),
        )
    except KingdeeRequestError as error:
        error.details.setdefault("task_id", payload.task_id)
        if payload.record_id is not None:
            error.details.setdefault("source_record_id", payload.record_id)
        else:
            error.details.setdefault("business_no", payload.business_no)
        return _error(error)
    # Verify current target state using the command's original target binding.
    # This is read-only; a verification failure does not change delivery outcome.
    command_id = result.get("command_id") or result.get("outbox_id")
    if command_id:
        try:
            observed = await run_in_threadpool(request.app.state.kingdee_service.query_command, command_id)
            if observed:
                for key in ("kingdee_fid", "kingdee_bill_no", "kingdee_document_status",
                            "kingdee_document_status_name", "kingdee_forbid_status",
                            "kingdee_status_verified", "kingdee_document_exists",
                            "kingdee_query_status", "kingdee_status_checked_at", "kingdee_entry_ids"):
                    if key in observed:
                        result[key] = observed[key]
        except Exception:  # noqa: BLE001 - delivery result remains authoritative
            result["kingdee_query_status"] = "query_failed"
            result["kingdee_status_verified"] = False
    completed = result.get("status") in {"saved", "submitted", "audited", "completed"}
    status_code = 200 if completed else 409 if result.get("status") in {"failed", "unknown"} else 202
    return JSONResponse(status_code=status_code, headers=NO_STORE,
                        content=_external_writeback_payload(result))


@trigger_router.get("/commands")
def get_command(
    request: Request,
    command_id: str | None = Query(default=None, min_length=1, max_length=128),
    task_id: str | None = Query(default=None, min_length=1, max_length=64),
    target_id: str | None = Query(default=None, min_length=1, max_length=128),
    target_number: str | None = Query(default=None, min_length=1, max_length=128),
) -> JSONResponse:
    if not has_valid_access_token(request):
        return invalid_access_token_response("命令查询需要有效的 JWT；仅支持 Authorization: Bearer 请求头。")
    allowed = {"command_id", "task_id", "target_id", "target_number"}
    unknown = set(request.query_params) - allowed
    repeated = [name for name in allowed if len(request.query_params.getlist(name)) > 1]
    values = [command_id, task_id, target_id, target_number]
    invalid_value = any(value is not None and (not value.strip()
                        or any(ord(c) < 32 or ord(c) == 127 for c in value)) for value in values)
    command_id, task_id, target_id, target_number = [
        value.strip() if value is not None else None for value in values]
    no_target = target_id is None and target_number is None
    command_lookup = command_id is not None and task_id is None and no_target
    target_lookup = (command_id is None and task_id is not None
                     and ((target_id is None) != (target_number is None)))
    if unknown or repeated or invalid_value or not (command_lookup or target_lookup):
        return JSONResponse(status_code=422, headers=NO_STORE, content={
            "error": "invalid_command_lookup",
            "message": "查询参数仅支持三种组合：command_id 单独提供；task_id + target_id 查询金蝶内码；"
                       "task_id + target_number 查询金蝶编码/单号。RecordID 不用于此查询接口；禁止混用、缺项或重复参数。",
            "details": {},
        })
    service = request.app.state.kingdee_service
    if target_lookup:
        try:
            result = service.query_target(task_id, target_id=target_id, target_number=target_number)
        except KingdeeRequestError as error:
            code = {"integration_task_not_found": 404, "target_identity_ambiguous": 409,
                    "target_query_binding_invalid": 409}.get(error.code, 502)
            return JSONResponse(status_code=code, headers=NO_STORE, content={
                "error": error.code, "message": str(error),
                "details": {"task_id": task_id, "new_dispatch_started": False,
                            "nx_writeback_persisted": False, "kingdee_document_exists": None,
                            "kingdee_query_status": "query_failed"},
            })
        return JSONResponse(headers=NO_STORE, content=_external_writeback_payload(result, include_target_data=True))
    result = service.query_command(command_id)
    if result is not None:
        result["lookup_mode"] = "command_id"
    if result is None:
        return JSONResponse(status_code=404, headers=NO_STORE, content={
            "error": "integration_command_not_found",
            "message": "未找到对应的 JEV 集成命令历史；本次未查询金蝶，不能据此判定目标不存在。"
                       "读取金蝶现存数据请使用 task_id + target_id 或 task_id + target_number。",
            "details": {"target_queried": False},
        })
    return JSONResponse(headers=NO_STORE, content=_external_writeback_payload(result))
