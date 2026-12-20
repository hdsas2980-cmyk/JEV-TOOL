"""Shared allowlisted receipt for the NX endpoint and organization branches."""

import re

from .org_routing import MASTER_TYPES
from .trigger_guard import LIFECYCLE


def include_identity(payload, result):
    for key in (
        "kingdee_fid",
        "kingdee_bill_no",
        "kingdee_document_status",
        "kingdee_document_status_name",
        "kingdee_forbid_status",
        "kingdee_entry_ids",
        "kingdee_subentry_ids",
    ):
        if result.get(key) not in (None, "", []):
            payload[key] = result[key]
    if result.get("kingdee_document_status"):
        payload["kingdee_status_verified"] = (
            result.get("kingdee_status_verified") is True
        )


_STEPS = {
    "push": "下推",
    "unaudit": "反审核",
    "withdraw": "撤销提交",
    "save": "保存",
    "submit": "提交",
    "audit": "审核",
    "delete": "删除",
}
_ERRORS = {
    "receipt_persist_failed": "金蝶已保存，回执落库待确认，不可重复新增。",
    "receipt_unverified": "金蝶已保存，明细对应未通过核验，不可自动回填。",
    "org_binding_conflict": "目标身份冲突，请核对当前账套的资料编码和内码。",
    "kingdee_auth_failed": "金蝶登录失败，请核对目标连接的账套和账号权限。",
    "kingdee_timeout": "金蝶响应超时，请检查目标服务和网络。",
    "kingdee_network_error": "金蝶请求中断或超时，请检查目标服务和网络。",
    "kingdee_http_error": "金蝶返回 HTTP 错误，请检查目标服务日志。",
    "kingdee_server_error": "金蝶服务端发生异常，请核对相应操作的服务日志。",
    "kingdee_invalid_response": "金蝶响应格式无效，请检查目标服务日志。",
    "kingdee_action_identity_mismatch": "金蝶操作返回内码与原单不一致，请核对金蝶原单。",
    "kingdee_update_identity_mismatch": "保存返回的内码与原单不一致，未继续提交或审核。",
    "kingdee_missing_fid": "保存未返回内码，未继续提交或审核。",
}


_UNKNOWN_REASON = "金蝶未返回明确原因。"


def safe_text(value):
    if not isinstance(value, str) or re.search(
        r"(?i)bearer\s|(?:password|pwd|secret|token|cookie|authorization|密码)[\s\"']*[:=]|traceback|stacktrace|<html|<!doctype",
        value,
    ):
        return ""
    return " ".join(value.split())[:500]


def operation_text(raw, *, failed=False):
    """Only Kingdee's message fields. Never stringify a response, ID or target model."""
    if not isinstance(raw, dict):
        return ""
    result = raw.get("Result") if isinstance(raw.get("Result"), dict) else raw
    status = result.get("ResponseStatus")
    status = status if isinstance(status, dict) else {}
    for key in (
        ("Errors",) if failed else ("SuccessEntitys", "SuccessEntities", "MsgInfos")
    ):
        rows = status.get(key)
        if isinstance(rows, list):
            texts = [
                safe_text(row.get("Message")) for row in rows if isinstance(row, dict)
            ]
            if any(texts):
                return "；".join(dict.fromkeys(filter(None, texts)))[:500]
    return next(
        (
            text
            for node in (status, result, raw)
            if (text := safe_text(node.get("Message")))
        ),
        "",
    )


def success_text(item):
    response = item.get("response") or {}
    # JSON keys may be sorted in storage. Never present Save text as an Audit result.
    op = (response.get("mutation") or {}).get("operation")
    last = {"saved": "save", "submitted": "submit", "audited": "audit"}.get(
        item.get("status"), op
    )
    return operation_text(response.get(last))


def batch_payload(result):
    return {key: result[key] for key in ("success", "delivery_status", "message")}


def execution_payload(result, completed, label):
    """Single-target POST; keep historical GET and fixed connection contracts independent."""
    payload = delivery_payload(result)
    exists = payload.get("kingdee_document_exists")
    payload["success"] = completed and (
        exists is False if payload["operation"] == "delete" else exists is not False
    )
    if result.get("unchanged"):
        payload["message"] = ("目标记录已不存在，删除已完成。" if payload["operation"] == "delete"
                              else "已完成，资料未变化。")
    from .nx_writeback import message as writeback_message
    failure = writeback_message(result)
    if failure:
        payload["success"] = False
        payload["delivery_status"] = "failed"
        if result.get("unchanged"):
            payload["message"] += "；" + failure
    payload["message"] = label + payload["message"]
    scope = ((result.get("response") or {}).get("mutation") or {}).get(
        "org_scope"
    ) or {}
    if scope or payload.get("target_type") in MASTER_TYPES:
        # A View's array order is not proof of source-line ownership.
        if (
            scope.get("master")
            or payload.get("target_type") in MASTER_TYPES
            or payload.get("entry_receipt_status") != "ready"
        ):
            payload.pop("kingdee_entry_ids", None)
        payload.pop("kingdee_subentry_ids", None)
        if payload.get("kingdee_status_verified") is not True:
            payload.pop("kingdee_document_status", None)
            payload.pop("kingdee_document_status_name", None)
    return payload


def delivery_payload(result: dict) -> dict:
    """One projection for every task, including command history. Never infer NX persistence."""
    response = result.get("response") or {}
    mutation = response.get("mutation") or {}
    operation = mutation.get("operation", "insert")
    status = result.get("status", result.get("delivery_status", "unknown"))
    if status == "completed":
        status = {**LIFECYCLE, "delete": "deleted"}.get(operation, status)
    task = result.get("trigger_task_id") or str(
        result.get("source_system") or ""
    ).removeprefix("nx-task:")
    payload = {
        "contract_version": 2,
        "task_id": task,
        "record_id": result.get("source_record_id"),
        "command_id": result.get("command_id") or result.get("outbox_id"),
        "operation": operation,
        "lookup_mode": result.get("lookup_mode"),
        "delivery_status": status,
        "target_type": result.get("document_type") or result.get("target_type"),
        "target_form_id": result.get("form_id") or result.get("target_form_id"),
    }
    include_identity(payload, result)
    scope = mutation.get("org_scope")
    if scope:
        payload["org_code"] = scope["org_code"]
        if mutation.get("batch_id"):
            payload["batch_id"] = mutation["batch_id"]
        payload["source_version"] = result.get("source_version")
        if mutation.get("entry_plan"):
            # Never conflate a live View array position with a frozen Save receipt.
            payload.pop("kingdee_entry_ids", None)
            receipt = response.get("entry_receipt", {})
            payload["entry_receipt_status"] = receipt.get("state", "pending")
            if receipt.get("state") == "ready":
                payload["kingdee_entry_ids"] = receipt["rows"]
                payload["entry_count"] = len(receipt["rows"])
    exists = result.get("kingdee_document_exists")
    if type(exists) is bool:
        payload.update(
            kingdee_document_exists=exists,
            kingdee_query_status="found" if exists else "not_found",
        )
    elif result.get("kingdee_query_status") in {"query_failed", "binding_unavailable"}:
        payload["kingdee_query_status"] = result["kingdee_query_status"]
    if status in {"failed", "unknown"}:
        failed = response.get("failed_operation") or next(
            (
                op
                for op in _STEPS
                if result.get(f"kingdee_{op}_status") in {"failed", "unknown"}
            ),
            "dispatch",
        )
        code = result.get("error_code") or "kingdee_dispatch_failed"
        reason = _ERRORS.get(code, _UNKNOWN_REASON)
        raw = ""
        if status == "failed" and code in {
            f"kingdee_{op}_failed" for op in (*_STEPS, "group_save")
        }:
            raw = safe_text(result.get("error_message"))
            reason = raw or reason
        if (
            status == "failed"
            and failed == "save"
            and code in {"kingdee_save_failed", "kingdee_group_save_failed"}
            and re.search(
                r"(?:编码|单号|编号)(?:唯一|[^；。]{0,80}(?:重复|已存在|不允许相同|已经被使用))",
                reason,
            )
        ):
            code = "duplicate_number"
            if operation == "insert":
                payload.pop("kingdee_fid", None)
                payload.pop("kingdee_bill_no", None)
        done = [k for k in _STEPS if k in response and k != failed]
        if mutation.get("resume_after"):
            done = list(
                dict.fromkeys(
                    ["save"]
                    + (["submit"] if mutation["resume_after"] == "submit" else [])
                    + done
                )
            )
        if done:
            payload["completed_operations"] = done
        prefix = "已完成" + "、".join(_STEPS[k] for k in done) + "；" if done else ""
        outcome = "结果未确认" if status == "unknown" else "失败"
        action = (
            "重新提交时系统将核对原资料，请勿连续点击。"
            if status == "unknown" and (scope or {}).get("master")
            else "请核对金蝶是否已完成本次操作，不要自动重投。"
            if status == "unknown"
            else reason
        )
        message = raw or (
            f"金蝶{_STEPS.get(failed, '投递')}{outcome}：{reason}"
            + (f" {action}" if action != reason else "")
        )
        if (
            raw
            and failed in {"withdraw", "unaudit", "delete"}
            and _STEPS[failed] not in raw
        ):
            message = f"{_STEPS[failed]}：{raw}"
        payload.update(
            error_code=code,
            failed_operation=failed,
            error_message=reason,
            action=action,
            message=prefix + message,
        )
    elif status in {
        "saved",
        "submitted",
        "audited",
        "completed",
        "deleted",
        "unaudited",
        "withdrawn",
    }:
        payload["message"] = (
            success_text(result)
            or {"insert": "新增", "update": "更新", **_STEPS}.get(operation, "投递")
            + "成功。"
        )
        if payload["lookup_mode"] == "command_id":
            payload["message"] = "原命令" + payload["message"]
        if exists is not None and exists == (operation == "delete"):
            payload["message"] += "当前目标仍存在。" if exists else "当前目标已不存在。"
        if payload.get("kingdee_query_status") in {
            "query_failed",
            "binding_unavailable",
        }:
            payload["message"] += "目标状态回查失败，勿重复新增。"
    else:
        payload["message"] = "投递处理中，请稍后核对金蝶结果，勿连续点击。"
        if result.get("error_code") == "kingdee_not_configured":
            payload.update(
                error_code="kingdee_not_configured",
                message="目标连接未配置，尚未写入。请检查任务目标连接。",
            )
    from .nx_writeback import message as writeback_message
    failure = writeback_message(result)
    if failure:
        payload["message"] = payload.get("message", "") + "；" + failure
    return {key: value for key, value in payload.items() if value is not None}


def verify_command(service, result):
    # Verify current target state using the command's original target binding.
    # This is read-only; a verification failure does not change delivery outcome.
    command_id = result.get("command_id") or result.get("outbox_id")
    completed = result.get("status") in {"saved", "submitted", "audited", "completed"}
    if command_id and (completed or result.get("kingdee_fid")):
        try:
            observed = service.query_command(command_id)
            if observed:
                if (
                    result.get("kingdee_fid")
                    and observed.get("kingdee_fid")
                    and str(result["kingdee_fid"]) != str(observed["kingdee_fid"])
                ):
                    raise ValueError("Target identity changed")
                for key in (
                    "kingdee_fid",
                    "kingdee_bill_no",
                    "kingdee_document_status",
                    "kingdee_document_status_name",
                    "kingdee_forbid_status",
                    "kingdee_status_verified",
                    "kingdee_document_exists",
                    "kingdee_query_status",
                    "kingdee_status_checked_at",
                    "kingdee_entry_ids",
                    "kingdee_subentry_ids",
                ):
                    if observed.get(key) is not None:
                        result[key] = observed[key]
        except Exception:  # noqa: BLE001 - delivery result remains authoritative
            result["kingdee_query_status"] = "query_failed"
            result["kingdee_status_verified"] = False
    return result, completed
