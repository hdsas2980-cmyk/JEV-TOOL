"""Admin-only, command-scoped release; never dispatch or modify a task."""
from __future__ import annotations

import hmac
import uuid

from jev_workspace.core.kingdee.mapping import fingerprint
from jev_workspace.core.persistence import utc_now

TERMINAL_STATUSES = frozenset({"saved", "submitted", "audited", "completed", "failed", "unknown"})
QUERY_LABELS = {
    "not_found": "原目标已不存在", "verified": "已读取目标状态",
    "not_applicable": "分组不适用提交/审核状态", "status_unavailable": "对象存在但无审核状态",
    "pending_identity": "原命令未取得目标内码", "binding_unavailable": "缺少原目标连接快照",
    "query_failed": "原目标连接查询失败",
}


def _reject(message, code="command_recovery_conflict"):
    from jev_workspace.core.services.kingdee import KingdeeRequestError

    raise KingdeeRequestError(message, code=code, details={"new_dispatch_started": False})


def _item(service, task_id, command_id):
    item = service.store.get(command_id)
    if item is None or item.get("source_system") != "nx-task:" + task_id:
        _reject("该任务下未找到指定命令。", "integration_command_not_found")
    return item


def _snapshot(service, item):
    state = service.store.command_recovery_state(item["outbox_id"])
    binding = service.store.setting("integration-command-target:" + item["outbox_id"]) or {}
    token = fingerprint({
        "command": {key: item.get(key) for key in (
            "outbox_id", "source_system", "dedupe_key", "status", "updated_at",
            "attempt_count", "kingdee_fid", "source_record_id")},
        "binding": binding, "state": state,
    })
    return state, binding, token


def review_command(service, task_id, command_id):
    # An exclusive gate gives a coherent snapshot. It never interrupts in-flight writes.
    with service._dispatch_lock:
        item = _item(service, task_id, command_id)
        state, binding, token = _snapshot(service, item)
        observed = service.query_command(command_id) or {}
        exists = observed.get("kingdee_document_exists")
        query_status = observed.get("kingdee_query_status")
        released = (str(item["dedupe_key"]).startswith("retired:")
                    and state["claim_count"] == 0 and state["request_key_count"] == 0)
        terminal = item["status"] in TERMINAL_STATUSES
        if released:
            reason = "本命令已解除重投限制；历史保留，未自动重投。"
        elif not terminal:
            reason = "命令仍在排队或执行，不能解除。请等待完成后重新核查。"
        elif exists is True:
            reason = "原账套中仍存在该目标，禁止解除后重复创建。"
        elif exists is False and query_status == "not_found":
            reason = "已确认原目标不存在，可以解除本命令的重投限制。"
        else:
            reason = "无法确认原目标是否存在。请在下列原账套核实；确认不存在后可人工解除。"
        return {
            "task_id": task_id, "command_id": command_id,
            "source_record_id": item.get("source_record_id") or item.get("source_document_id"),
            "mapping_version": item.get("mapping_version"), "status": item["status"],
            "document_type": item["document_type"], "form_id": item["form_id"],
            "kingdee_fid": item.get("kingdee_fid"), "kingdee_bill_no": item.get("kingdee_bill_no"),
            "target": {key: binding.get(key) for key in ("profile_id", "system", "base_url", "account_id")},
            "query_status": query_status, "query_label": QUERY_LABELS.get(query_status, "查询状态未知"),
            "kingdee_document_exists": exists, "checked_at": observed.get("kingdee_status_checked_at"),
            "query_error_code": observed.get("kingdee_query_error_code"),
            "reason": reason, "released": released,
            "can_release_verified": terminal and not released and exists is False and query_status == "not_found",
            "can_release_manual": terminal and not released and exists is None,
            "review_token": token, "new_dispatch_started": False, **state,
        }


def release_evidence(service, item, *, mode, reason, author, observed):
    binding = service.store.setting("integration-command-target:" + item["outbox_id"]) or {}
    return {
        "evidence_id": "ev-" + uuid.uuid4().hex,
        "task_id": item["source_system"].removeprefix("nx-task:"),
        "task_version": int(item.get("mapping_version") or 1),
        "kind": "resolution", "title": "解除单条命令重投限制",
        "detail": reason, "status": "verified" if mode != "manual" else "open",
        "author": author, "source_record_id": item.get("source_record_id"),
        "command_id": item["outbox_id"], "supersedes_id": None, "created_at": utc_now(),
        "snapshot": {"mode": mode, "original_status": item["status"],
                     "original_target": {key: binding.get(key) for key in ("profile_id", "system", "base_url", "account_id")},
                     "kingdee_fid": item.get("kingdee_fid"), "kingdee_bill_no": item.get("kingdee_bill_no"),
                     "query_status": observed.get("kingdee_query_status"),
                     "kingdee_document_exists": observed.get("kingdee_document_exists"),
                     "new_dispatch_started": False, "task_configuration_changed": False},
    }


def release_command(service, task_id, command_id, *, review_token, mode, reason,
                    confirmation_command_id, confirmed_absent):
    if mode not in {"verified_absent", "manual"} or not isinstance(reason, str) or not 4 <= len(reason.strip()) <= 1000:
        _reject("请选择解除方式并填写4～1000字处理原因。")
    if confirmation_command_id != command_id or confirmed_absent is not True:
        _reject("请确认目标已不存在，并输入本条命令ID。")
    with service._dispatch_lock:
        item = _item(service, task_id, command_id)
        state, _, token = _snapshot(service, item)
        if state["release"]:
            return {**state["release"], "already_released": True}
        if not isinstance(review_token, str) or not hmac.compare_digest(review_token, token):
            _reject("核查结果已过期，请重新核查后操作。")
        if item["status"] not in TERMINAL_STATUSES:
            _reject("命令仍在排队或执行，不能解除重投限制。")
        observed = service.query_command(command_id) or {}
        exists = observed.get("kingdee_document_exists")
        if exists is True:
            _reject("原账套中仍存在目标，不能解除。", "blocked_existing_document")
        if mode == "verified_absent" and not (exists is False and observed.get("kingdee_query_status") == "not_found"):
            _reject("本次重新核查未能证明目标不存在；请刷新后核对原账套。")
        evidence = release_evidence(service, item, mode=mode, reason=reason.strip(),
                                    author="admin-session", observed=observed)
        try:
            return service.store.release_command_dedupe(item, evidence)
        except ValueError as error:
            _reject(str(error))


def release_automatically(service, item):
    evidence = release_evidence(
        service, item, mode="automatic_verified_absent", author="system-reconciliation",
        reason="实时核查确认原目标不存在，退役本命令的历史去重指针。",
        observed={"kingdee_document_exists": False, "kingdee_query_status": "not_found"},
    )
    return service.store.release_command_dedupe(item, evidence)
