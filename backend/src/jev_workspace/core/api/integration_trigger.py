"""Fixed-URL NX state synchronization with an explicit delivery/target boundary."""
from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from jev_workspace.core.api.auth import (
    NO_STORE,
    has_valid_query_access_token,
    invalid_access_token_response,
)
from jev_workspace.core.services.kingdee import KingdeeRequestError


class FixedExternalTriggerRequest(BaseModel):
    """Only caller-owned business identity; operational IDs belong to JEV."""
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=1, max_length=64, strict=True)
    record_id: str = Field(min_length=1, max_length=128, strict=True)


trigger_router = APIRouter(prefix="/v1/nx/integration", tags=["nx-integration"])


def _external_writeback_payload(result: dict) -> dict:
    """Flat scalar values supported by NX, never an instruction to lock its form.

    Delivery history is not live Kingdee state. No ambiguous ``status`` or
    inferred kdStatus is exposed by this external contract.
    """
    verified = result.get("kingdee_status_verified") is True
    source_system = str(result.get("source_system") or "")
    task_id = result.get("trigger_task_id")
    if not task_id and source_system.startswith("nx-task:"):
        task_id = source_system.removeprefix("nx-task:")
    record_id = result.get("source_record_id") or result.get("source_document_id")
    envelope = {
        "task_id": task_id,
        "record_id": record_id,
        "source_record_id": record_id,
        "source_document_id": result.get("source_document_id"),
        "source_document_no": result.get("source_document_no"),
        "source_version": result.get("source_version"),
        "mapping_version": result.get("mapping_version"),
        "command_id": result.get("command_id") or result.get("outbox_id"),
        "request_id": result.get("request_id"),
        "delivery_status": result.get("status", "unknown"),
        "deduplicated": bool(result.get("deduplicated", False)),
        "target_system": "kingdee",
        "target_type": result.get("document_type"),
        "target_form_id": result.get("form_id"),
        "target_workflow": result.get("workflow_target"),
        "kingdee_fid": result.get("kingdee_fid"),
        "kingdee_bill_no": result.get("kingdee_bill_no"),
        "kingdee_save_status": result.get("kingdee_save_status"),
        "kingdee_submit_status": result.get("kingdee_submit_status"),
        "kingdee_audit_status": result.get("kingdee_audit_status"),
        "kingdee_push_status": result.get("kingdee_push_status"),
        "kingdee_document_status": result.get("kingdee_document_status") if verified else None,
        "kingdee_document_status_name": result.get("kingdee_document_status_name") if verified else None,
        "kingdee_forbid_status": result.get("kingdee_forbid_status"),
        "kingdee_status_verified": verified,
        "kingdee_document_exists": result.get("kingdee_document_exists"),
        "kingdee_query_status": result.get("kingdee_query_status", "not_queried"),
        "kingdee_query_error_code": result.get("kingdee_query_error_code"),
        "kingdee_status_checked_at": result.get("kingdee_status_checked_at"),
        "nx_writeback_persisted": False,
    }
    if result.get("lookup_mode"):
        envelope.update(
            lookup_mode=result["lookup_mode"],
            history_count=int(result.get("history_count") or 0),
            has_previous_commands=bool(result.get("has_previous_commands", False)),
        )
    failed_operation = next((op for op in ("push", "save", "submit", "audit")
                             if result.get(f"kingdee_{op}_status") in {"failed", "unknown"}), None)
    envelope.update(
        failed_operation=failed_operation,
        error_code=result.get("error_code"),
        # Do not expose upstream diagnostics, which can contain secrets or data.
        error_message=(f"目标系统 {failed_operation} 执行失败或结果未确认；请查询命令并核查目标，勿重复创建。"
                       if failed_operation else None),
    )
    envelope["responseJson"] = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))
    return envelope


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
    access_token: str | None = Query(default=None),
    compact: bool = Query(default=False),
) -> JSONResponse:
    """Query/Bearer token transport, with a fixed URL and two business fields."""
    del access_token, compact  # All responses are the same safe scalar envelope.
    if not has_valid_query_access_token(request):
        return invalid_access_token_response("任务触发需要有效的 access_token；可放在查询参数或 Authorization: Bearer 请求头。")
    unknown = set(request.query_params) - {"task_id", "record_id", "access_token", "compact"}
    if unknown or (payload is not None and (task_id is not None or record_id is not None)):
        return JSONResponse(status_code=422, headers=NO_STORE, content={
            "error": "invalid_external_request",
            "message": "业务参数只允许 task_id 和 record_id；请仅用 JSON Body 或 Query 一种方式传入。",
            "details": {},
        })
    if payload is None:
        if task_id is None or record_id is None:
            return JSONResponse(status_code=422, headers=NO_STORE, content={
                "error": "invalid_external_request", "message": "必须提供 task_id 和 record_id。", "details": {},
            })
        payload = FixedExternalTriggerRequest(task_id=task_id, record_id=record_id)
    try:
        result = await run_in_threadpool(
            request.app.state.kingdee_service.trigger_task,
            payload.task_id, selector={"record_id": payload.record_id},
        )
    except KingdeeRequestError as error:
        error.details.setdefault("task_id", payload.task_id)
        error.details.setdefault("source_record_id", payload.record_id)
        return _error(error)
    completed = result.get("status") in {"saved", "submitted", "audited", "completed"}
    status_code = 200 if completed else 409 if result.get("status") in {"failed", "unknown"} else 202
    return JSONResponse(status_code=status_code, headers=NO_STORE,
                        content=_external_writeback_payload(result))


@trigger_router.get("/commands")
def get_command(
    request: Request,
    command_id: str | None = Query(default=None, min_length=1, max_length=128),
    task_id: str | None = Query(default=None, min_length=1, max_length=64),
    record_id: str | None = Query(default=None, min_length=1, max_length=128),
    target_id: str | None = Query(default=None, min_length=1, max_length=128),
    target_number: str | None = Query(default=None, min_length=1, max_length=128),
    access_token: str | None = Query(default=None),
) -> JSONResponse:
    del access_token
    if not has_valid_query_access_token(request):
        return invalid_access_token_response("命令查询需要有效的 access_token；可放在查询参数或 Authorization: Bearer 请求头。")
    allowed = {"command_id", "task_id", "record_id", "target_id", "target_number", "access_token"}
    unknown = set(request.query_params) - allowed
    repeated = [name for name in allowed if len(request.query_params.getlist(name)) > 1]
    values = [command_id, task_id, record_id, target_id, target_number]
    invalid_value = any(value is not None and (not value.strip()
                        or any(ord(c) < 32 or ord(c) == 127 for c in value)) for value in values)
    command_id, task_id, record_id, target_id, target_number = [
        value.strip() if value is not None else None for value in values]
    no_target = target_id is None and target_number is None
    command_lookup = command_id is not None and task_id is None and record_id is None and no_target
    source_lookup = command_id is None and task_id is not None and record_id is not None and no_target
    target_lookup = (command_id is None and task_id is not None and record_id is None
                     and ((target_id is None) != (target_number is None)))
    if unknown or repeated or invalid_value or not (command_lookup or source_lookup or target_lookup):
        return JSONResponse(status_code=422, headers=NO_STORE, content={
            "error": "invalid_command_lookup",
            "message": "查询参数必须四选一：command_id；task_id + record_id（JEV历史）；"
                       "task_id + target_id（金蝶内码）；task_id + target_number（金蝶编码/单号）。禁止混用、缺项或重复参数。",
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
        result["responseJson"] = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
        return JSONResponse(headers=NO_STORE, content=result)
    if source_lookup:
        result = service.query_command_by_task_record(task_id, record_id)
    else:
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
