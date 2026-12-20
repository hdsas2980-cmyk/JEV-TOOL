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
from jev_workspace.core.integrations import org_delivery
from jev_workspace.core.integrations.delivery_receipt import (
    batch_payload,
    execution_payload,
)
from jev_workspace.core.integrations.delivery_receipt import (
    delivery_payload as _external_writeback_payload,
)
from jev_workspace.core.integrations.delivery_receipt import (
    include_identity as _include_identity,
)
from jev_workspace.core.integrations.kingdee.inspection import delivery_form_scope
from jev_workspace.core.integrations.org_routing import MAX_BRANCHES, ORG_PATTERN
from jev_workspace.core.integrations.trigger_guard import (
    OPERATION_OPTIONS,
    TriggerOperation,
)
from jev_workspace.core.services.kingdee import KingdeeRequestError

BATCH_PATTERN = r"^[a-zA-Z0-9_-]{8,64}$"


class FixedExternalTriggerRequest(BaseModel):
    """Only caller-owned business identity; operational IDs belong to JEV."""
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=1, max_length=64, strict=True)
    record_id: str | None = Field(default=None, min_length=1, max_length=128, strict=True)
    business_no: str | None = Field(default=None, min_length=1, max_length=128, strict=True)

    org_code: str | None = Field(default=None, strict=True, pattern=ORG_PATTERN)
    org_codes: list[Annotated[str, Field(strict=True, pattern=ORG_PATTERN)]] | None = Field(default=None, min_length=2, max_length=MAX_BRANCHES)
    operation: TriggerOperation = "auto"

    @model_validator(mode="after")
    def validate_selector(self):
        for field in ("org_codes",):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError("多组织参数不允许显式传空。")
        if self.org_codes:
            keys = {code.upper() for code in self.org_codes}
            if (self.org_code or "ALL" in keys
                    or len(keys) != len(self.org_codes)):
                raise ValueError("多组织请求须传2–5 个不同组织，且不能同时传 org_code。")
        if "org_code" in self.model_fields_set and self.org_code is None:
            raise ValueError("org_code 不可显式传空。")
        if (self.record_id is None) == (self.business_no is None):
            raise ValueError("record_id 与 business_no 必须且只能提供一个。")
        for value in (self.task_id, self.record_id, self.business_no):
            if value is not None and (not value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value)):
                raise ValueError("任务及定位值不能为空白或包含控制字符。")
        return self

    def selector(self):
        return {"record_id": self.record_id} if self.record_id is not None else {"business_no": self.business_no}


trigger_router = APIRouter(prefix="/v1/nx/integration", tags=["nx-integration"])


def _target_read_payload(result: dict) -> dict:
    """Target existence is independent of delivery and NX writeback."""
    mode = result["lookup_mode"]
    found = result["kingdee_document_exists"]
    payload = {"contract_version": 2, "task_id": result["task_id"], "lookup_mode": mode,
               mode: result[mode], "target_type": result["target_type"],
               "kingdee_query_status": "found" if found else "not_found", "kingdee_document_exists": found,
               "message": "目标记录存在。" if found else "未找到目标记录。"}
    if found:
        _include_identity(payload, result)
        raw = result.get("target_data_json")
        if raw is not None:
            payload["target_data_format"] = result.get("target_data_format")
            payload["target_data"] = json.loads(raw) if isinstance(raw, str) else raw
    return payload


def _error(error: KingdeeRequestError, *, label="", multi=False) -> JSONResponse:
    details = {
        "new_dispatch_started": False,
        **error.details,
    }
    message = str(error)
    action = details.get("action")
    if action and action not in message:
        message = f"{message} {action}"
    result = {
        "success": False, "error": error.code, "error_code": error.code,
        "delivery_status": "pending_verification" if error.code == "org_reconcile" else "rejected",
        "failed_operation": details.get("stage", "task_validation"), "message": label + message, "details": details,
        **{k: details[k] for k in ("operation", "task_id", "action") if k in details},
    }
    return JSONResponse(status_code=200, headers=NO_STORE, content=batch_payload(result) if multi else result)


@delivery_form_scope()
def _deliver_and_verify(service, payload):
    # Keep the same profile-bound client on one worker; only form metadata is reusable.
    result = service.trigger_task(
        payload.task_id, selector=payload.selector(),
        **({"org_code": payload.org_code} if payload.org_code else {}),
        **({"operation": payload.operation} if "operation" in payload.model_fields_set else {}),
    )
    from ..integrations.delivery_receipt import verify_command
    if "nx_writeback" in (result.get("response") or {}):
        return result, result.get("status") in {"saved", "submitted", "audited", "completed"}
    return verify_command(service, result)


@trigger_router.post("/external-executions")
async def execute_external_task_fixed(
    request: Request,
    payload: Annotated[FixedExternalTriggerRequest | None, Body()] = None,
    task_id: str | None = Query(default=None, min_length=1, max_length=64),
    record_id: str | None = Query(default=None, min_length=1, max_length=128),
    business_no: str | None = Query(default=None, min_length=1, max_length=128),
    operation: str | None = Query(default=None),
    compact: bool = Query(default=False),
) -> JSONResponse:
    """Fixed URL; one explicitly named selector matching the published task."""
    del compact  # All responses are the same safe scalar envelope.
    if not has_valid_access_token(request):
        return invalid_access_token_response("任务触发需要有效的 JWT；仅支持 Authorization: Bearer 请求头。")
    allowed = {"task_id", "record_id", "business_no", "operation", "compact"}
    unknown = set(request.query_params) - allowed
    repeated = any(len(request.query_params.getlist(key)) > 1 for key in allowed)
    mixed = payload is not None and any(value is not None for value in (task_id, record_id, business_no, operation))
    if unknown or repeated or mixed:
        return JSONResponse(status_code=422, headers=NO_STORE, content={
            "error": "invalid_external_request",
            "message": "使用 task_id + record_id 或 task_id + business_no；禁止重复参数、同时传两种定位值或混用JSON和Query。",
            "details": {},
        })
    if payload is None:
        try:
            payload = FixedExternalTriggerRequest(task_id=task_id, record_id=record_id, business_no=business_no,
                                                  **({"operation": operation} if operation is not None else {}))
        except ValidationError:
            return JSONResponse(status_code=422, headers=NO_STORE, content={
                "error": "invalid_external_request",
                "message": f"请提供 task_id 和 record_id 或 business_no；operation 仅支持 {OPERATION_OPTIONS}。",
                "details": {},
            })
    try:
        if payload.org_codes:
            response = await run_in_threadpool(org_delivery.execute, request.app.state.kingdee_service, payload)
            return JSONResponse(status_code=200, headers=NO_STORE,
                                content=batch_payload(response))
        result, completed = await run_in_threadpool(_deliver_and_verify, request.app.state.kingdee_service, payload)
    except KingdeeRequestError as error:
        error.details.setdefault("task_id", payload.task_id)
        error.details.setdefault("operation", payload.operation)
        if payload.record_id is not None:
            error.details.setdefault("source_record_id", payload.record_id)
        else:
            error.details.setdefault("business_no", payload.business_no)
        return _error(error, multi=bool(payload.org_codes), label=_org_label(request, error.details.get("org_code") or payload.org_code))
    content = execution_payload(result, completed, _org_label(request, payload.org_code))
    return JSONResponse(status_code=200, headers=NO_STORE, content=content)


def _org_label(request, code):
    if not code:
        return ""
    store = getattr(request.app.state.kingdee_service, "store", None)
    try:
        labels = org_delivery.org_names(store) if store else {}
    except Exception:  # noqa: BLE001 - A directory outage must not hide an already executed operation.
        labels = {}
    return (labels.get(code) or code) + "："


@trigger_router.get("/commands")
def get_command(
    request: Request,
    command_id: str | None = Query(default=None, min_length=1, max_length=128),
    task_id: str | None = Query(default=None, min_length=1, max_length=64),
    target_id: str | None = Query(default=None, min_length=1, max_length=128),
    target_number: str | None = Query(default=None, min_length=1, max_length=128),
    batch_id: str | None = Query(default=None, pattern=BATCH_PATTERN, description="多组织批次，单独查汇总"),
    org_code: str | None = Query(default=None, pattern=ORG_PATTERN, description="仅与 batch_id 一起查指定组织分支"),
) -> JSONResponse:
    if not has_valid_access_token(request):
        return invalid_access_token_response("命令查询需要有效的 JWT；仅支持 Authorization: Bearer 请求头。")
    params = request.query_params
    if batch_id is not None:
        if set(params) - {"batch_id", "org_code"} or any(len(params.getlist(k)) != 1 for k in params):
            return JSONResponse(status_code=422, headers=NO_STORE, content={"error": "invalid_batch_lookup"})
        try:
            result = org_delivery.summary(request.app.state.kingdee_service.store, batch_id, org_code)
        except KingdeeRequestError as error:
            return JSONResponse(status_code=404, headers=NO_STORE, content={"error": error.code, "message": str(error)})
        result["lookup_mode"] = "branch" if org_code else "batch_id"
        return JSONResponse(headers=NO_STORE, content=result)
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
            "message": "批次用 batch_id，可加 org_code；其他方式：command_id 单独提供；task_id + target_id 查询金蝶内码；"
                       "task_id + target_number 查询金蝶编码/单号。RecordID 不用于此查询接口；禁止混用、缺项或重复参数。",
            "details": {},
        })
    service = request.app.state.kingdee_service
    if target_lookup:
        try:
            result = service.query_target(task_id, target_id=target_id, target_number=target_number)
            if type(result.get("kingdee_document_exists")) is not bool:
                raise KingdeeRequestError("无法核实金蝶目标是否存在。", code="target_query_failed")
            payload = _target_read_payload(result)
        except KingdeeRequestError as error:
            code = {"integration_task_not_found": 404, "target_identity_ambiguous": 409,
                    "target_query_binding_invalid": 409}.get(error.code, 502)
            return JSONResponse(status_code=code, headers=NO_STORE, content={
                "error": error.code, "message": str(error),
                "details": {"task_id": task_id, "new_dispatch_started": False,
                            "kingdee_document_exists": None,
                            "kingdee_query_status": "query_failed"},
            })
        return JSONResponse(headers=NO_STORE, content=payload)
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
