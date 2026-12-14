"""Read-only target verification scoped to a recorded task command."""
from jev_workspace.core.services.kingdee import KingdeeRequestError

# Historical storage/audit tools still recognize these completed command states.
TERMINAL_STATUSES = frozenset({"saved", "submitted", "audited", "completed", "failed", "unknown"})
QUERY_LABELS = {
    "not_found": "原目标已不存在", "verified": "已读取目标状态",
    "found": "已查到目标记录", "status_unavailable": "对象存在但无审核状态",
    "pending_identity": "本次命令未取得目标内码", "binding_unavailable": "缺少原目标连接快照",
    "query_failed": "原目标连接查询失败",
}


def review_command(service, task_id, command_id):
    item = service.store.get(command_id)
    if item is None or item.get("source_system") != "nx-task:" + task_id:
        raise KingdeeRequestError("该任务下未找到指定命令。", code="integration_command_not_found")
    observed = service.query_command(command_id) or item
    binding = service.store.setting("integration-command-target:" + command_id) or {}
    query_status = observed.get("kingdee_query_status")
    return {
        "task_id": task_id, "command_id": command_id,
        "source_record_id": item.get("source_record_id") or item.get("source_document_id"),
        "operation": item.get("response", {}).get("mutation", {}).get("operation", "insert"),
        "mapping_version": item.get("mapping_version"), "status": item["status"],
        "document_type": item["document_type"], "form_id": item["form_id"],
        "kingdee_fid": item.get("kingdee_fid"), "kingdee_bill_no": item.get("kingdee_bill_no"),
        "target": {key: binding.get(key) for key in ("profile_id", "system", "base_url", "account_id")},
        "query_status": query_status, "query_label": QUERY_LABELS.get(query_status, "查询状态未知"),
        "kingdee_document_exists": observed.get("kingdee_document_exists"),
        "checked_at": observed.get("kingdee_status_checked_at"),
        "query_error_code": observed.get("kingdee_query_error_code"),
        "new_dispatch_started": False,
    }
