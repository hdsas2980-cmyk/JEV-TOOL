"""NX writeback envelope; business eligibility is task-owned."""
from __future__ import annotations

from typing import Literal, get_args

TriggerOperation = Literal["auto", "insert", "update", "delete", "save", "submit", "audit", "unaudit", "withdraw"]
TRIGGER_OPERATIONS = get_args(TriggerOperation)
OPERATION_OPTIONS = "、".join(TRIGGER_OPERATIONS)
LIFECYCLE = {"submit": "submitted", "audit": "audited", "unaudit": "unaudited", "withdraw": "withdrawn"}
IDENTITY_ONLY = frozenset({"delete", *LIFECYCLE})


def command_status(result: dict) -> dict:
    """Return a writeback suggestion, never pretend NX has persisted it."""
    value = dict(result)
    status = value.get("status", "unknown")
    value["nx_writeback"] = {
        "owner": "nx", "persisted": False,
        "record_id": value.get("source_record_id") or value.get("source_document_id"),
        "source_document_id": value.get("source_document_id"),
        "delivery_status": status,
        "target_type": value.get("document_type"),
        "target_form_id": value.get("form_id"),
        "target_workflow": value.get("workflow_target"),
        "kingdee_save_status": value.get("kingdee_save_status"),
        "kingdee_submit_status": value.get("kingdee_submit_status"),
        "kingdee_audit_status": value.get("kingdee_audit_status"),
        "kingdee_push_status": value.get("kingdee_push_status"),
        "kingdee_document_status": value.get("kingdee_document_status"),
        "kingdee_status_verified": value.get("kingdee_status_verified") is True,
        "command_id": value.get("outbox_id"),
        "kingdee_fid": value.get("kingdee_fid"),
        "kingdee_bill_no": value.get("kingdee_bill_no"),
        "changes_nx_business_state": False,
    }
    return value
