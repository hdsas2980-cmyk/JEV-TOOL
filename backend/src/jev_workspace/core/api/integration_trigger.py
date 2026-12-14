"""Fixed-URL NX state synchronization with an explicit delivery/target boundary."""
from __future__ import annotations

import json
import re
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
from jev_workspace.core.integrations.trigger_guard import LIFECYCLE, OPERATION_OPTIONS, TriggerOperation


class FixedExternalTriggerRequest(BaseModel):
    """Only caller-owned business identity; operational IDs belong to JEV."""
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=1, max_length=64, strict=True)
    record_id: str | None = Field(default=None, min_length=1, max_length=128, strict=True)
    business_no: str | None = Field(default=None, min_length=1, max_length=128, strict=True)

    operation: TriggerOperation = "auto"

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


def _include_identity(payload, result):
    for key in ("kingdee_fid", "kingdee_bill_no", "kingdee_document_status", "kingdee_document_status_name",
                "kingdee_forbid_status", "kingdee_entry_ids"):
        if result.get(key) not in (None, "", []):
            payload[key] = result[key]
    if result.get("kingdee_document_status"):
        payload["kingdee_status_verified"] = result.get("kingdee_status_verified") is True


_STEPS = {"push": "下推", "unaudit": "反审核", "withdraw": "撤销提交", "save": "保存", "submit": "提交", "audit": "审核", "delete": "删除"}
_ERRORS = {"kingdee_auth_failed": "金蝶登录失败，请核对目标连接的账套和账号权限。",
           "kingdee_timeout": "金蝶响应超时，请检查目标服务和网络。",
           "kingdee_network_error": "金蝶请求中断或超时，请检查目标服务和网络。",
           "kingdee_http_error": "金蝶返回 HTTP 错误，请检查目标服务日志。",
           "kingdee_server_error": "金蝶服务端发生异常，请核对相应操作的服务日志。",
           "kingdee_invalid_response": "金蝶响应格式无效，请检查目标服务日志。",
           "kingdee_action_identity_mismatch": "金蝶操作返回内码与原单不一致，请按命令号核对原单。",
           "kingdee_update_identity_mismatch": "保存返回的内码与原单不一致，未继续提交或审核。",
           "kingdee_missing_fid": "保存未返回内码，未继续提交或审核。"}


def _external_writeback_payload(result: dict) -> dict:
    """One projection for every task, including command history. Never infer NX persistence."""
    response = result.get("response") or {}
    mutation = response.get("mutation") or {}
    operation = mutation.get("operation", "insert")
    status = result.get("status", result.get("delivery_status", "unknown"))
    if status == "completed":
        status = {**LIFECYCLE, "delete": "deleted"}.get(operation, status)
    task = result.get("trigger_task_id") or str(result.get("source_system") or "").removeprefix("nx-task:")
    payload = {"contract_version": 2, "task_id": task, "record_id": result.get("source_record_id"),
               "command_id": result.get("command_id") or result.get("outbox_id"), "operation": operation,
               "lookup_mode": result.get("lookup_mode"), "delivery_status": status,
               "target_type": result.get("document_type") or result.get("target_type"),
               "target_form_id": result.get("form_id") or result.get("target_form_id")}
    _include_identity(payload, result)
    exists = result.get("kingdee_document_exists")
    if type(exists) is bool:
        payload.update(kingdee_document_exists=exists, kingdee_query_status="found" if exists else "not_found")
    elif result.get("kingdee_query_status") in {"query_failed", "binding_unavailable"}:
        payload["kingdee_query_status"] = result["kingdee_query_status"]
    if status in {"failed", "unknown"}:
        failed = response.get("failed_operation") or next((op for op in _STEPS
            if result.get(f"kingdee_{op}_status") in {"failed", "unknown"}), "dispatch")
        code = result.get("error_code") or "kingdee_dispatch_failed"
        reason = _ERRORS.get(code, f"目标调用返回 {code}，请按命令号核对金蝶服务日志。")
        if code in {f"kingdee_{op}_failed" for op in (*_STEPS, "group_save")}:
            reason = " ".join(str(result.get("error_message") or "").split())[:500] or reason
        if (status == "failed" and failed == "save" and code in {"kingdee_save_failed", "kingdee_group_save_failed"}
                and re.search(r"(?:编码|单号|编号)(?:唯一|[^；。]{0,80}(?:重复|已存在|不允许相同|已经被使用))", reason)):
            code = "duplicate_number"
            if operation == "insert":
                payload.pop("kingdee_fid", None)
                payload.pop("kingdee_bill_no", None)
        done = [k for k in _STEPS if k in response and k != failed]
        if done:
            payload["completed_operations"] = done
        prefix = "已完成" + "、".join(_STEPS[k] for k in done) + "；" if done else ""
        outcome = "结果未确认" if status == "unknown" else "失败"
        action = ("请按 command_id 查询原命令并核对金蝶，不要自动重投。" if status == "unknown" else
                  "请核对目标编码或单号，已绑定的原单请使用 update。" if code == "duplicate_number" else
                  reason if code in _ERRORS else
                  "请按金蝶提示核对原单状态、权限和下游关联。" if failed in {"delete", *LIFECYCLE} else
                  "请按金蝶提示修正来源或目标资料。")
        payload.update(error_code=code, failed_operation=failed, error_message=reason, action=action,
                       message=f"{prefix}金蝶{_STEPS.get(failed, '投递')}{outcome}：{reason}" + (f" {action}" if action != reason else ""))
    elif status in {"saved", "submitted", "audited", "completed", "deleted", "unaudited", "withdrawn"}:
        payload["message"] = {"insert": "新增", "update": "更新", **_STEPS}.get(operation, "投递") + "成功。"
        if payload["lookup_mode"] == "command_id":
            payload["message"] = "原命令" + payload["message"]
        if exists is not None and exists == (operation == "delete"):
            payload["message"] += "当前目标仍存在。" if exists else "当前目标已不存在。"
        if payload.get("kingdee_query_status") in {"query_failed", "binding_unavailable"}:
            payload["message"] += "目标状态回查失败，请按 command_id 复查，不要重复投递。"
    else:
        payload["message"] = "投递处理中，请按 command_id 查询进度。"
        if result.get("error_code") == "kingdee_not_configured":
            payload.update(error_code="kingdee_not_configured", message="目标连接未配置，尚未写入。请检查任务目标连接。")
    return {key: value for key, value in payload.items() if value is not None}


def _error(error: KingdeeRequestError) -> JSONResponse:
    details = {
        "new_dispatch_started": False,
        **error.details,
    }
    return JSONResponse(status_code=409, headers=NO_STORE, content={
        "error": error.code, "error_code": error.code, "delivery_status": "rejected",
        "failed_operation": details.get("stage", "task_validation"), "message": str(error), "details": details,
        **{k: details[k] for k in ("operation", "task_id", "action") if k in details},
    })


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
                                                  operation="auto" if operation is None else operation)
        except ValidationError:
            return JSONResponse(status_code=422, headers=NO_STORE, content={
                "error": "invalid_external_request",
                "message": f"请提供 task_id 和 record_id 或 business_no；operation 仅支持 {OPERATION_OPTIONS}。",
                "details": {},
            })
    try:
        result = await run_in_threadpool(
            request.app.state.kingdee_service.trigger_task,
            payload.task_id, selector=payload.selector(),
            **({"operation": payload.operation} if payload.operation != "auto" else {}),
        )
    except KingdeeRequestError as error:
        error.details.setdefault("task_id", payload.task_id)
        error.details.setdefault("operation", payload.operation)
        if payload.record_id is not None:
            error.details.setdefault("source_record_id", payload.record_id)
        else:
            error.details.setdefault("business_no", payload.business_no)
        return _error(error)
    # Verify current target state using the command's original target binding.
    # This is read-only; a verification failure does not change delivery outcome.
    command_id = result.get("command_id") or result.get("outbox_id")
    completed = result.get("status") in {"saved", "submitted", "audited", "completed"}
    if command_id and (completed or result.get("kingdee_fid")):
        try:
            observed = await run_in_threadpool(request.app.state.kingdee_service.query_command, command_id)
            if observed:
                for key in ("kingdee_fid", "kingdee_bill_no", "kingdee_document_status",
                            "kingdee_document_status_name", "kingdee_forbid_status",
                            "kingdee_status_verified", "kingdee_document_exists",
                            "kingdee_query_status", "kingdee_status_checked_at", "kingdee_entry_ids"):
                    if observed.get(key) is not None:
                        result[key] = observed[key]
        except Exception:  # noqa: BLE001 - delivery result remains authoritative
            result["kingdee_query_status"] = "query_failed"
            result["kingdee_status_verified"] = False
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
