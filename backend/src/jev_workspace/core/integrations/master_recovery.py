"""Reconcile one uncertain master on the next explicit request, never by a background replay."""

from __future__ import annotations

import json

from ..persistence import utc_now
from .entry_receipts import positive
from .kingdee.client import KingdeeClientError
from .kingdee.inspection import KingdeeInspection
from .kingdee.target_query import read_target_document
from .org_routing import master_key
from .org_storage import release_rejected


def _matches_business_identity(sent, observed):
    # A matching number alone (or a display name alone) cannot prove ownership.
    # Require a second stable identifier explicitly present in the original payload.
    model = json.loads(observed.get("target_data_json") or "{}")
    if not isinstance(model, dict):
        return False
    matched = False
    for field in (
        "FSocialCreditCode",
        "FUnifiedSocialCreditCode",
        "FTaxRegisterCode",
        "FUSCC",
    ):
        value = sent.get(field)
        if not isinstance(value, str) or len(value.strip()) < 8:
            continue
        if model.get(field, model.get(field[1:])) != value:
            return False
        matched = True
    return matched


def reconcile(service, config, scope, client):
    store = service.store
    key = master_key(scope)
    pending = store.setting(key) or {}
    if pending.get("state") != "pending":
        return pending
    command = pending.get("command")
    if not command or pending.get("scope") != scope:
        raise ValueError("原资料所属账套不一致，请核对组织和目标连接。")
    # If another task is still saving this identity, wait for that live command only.
    with service._command_locks.hold(command):
        current = store.setting(key) or {}
        if current != pending:
            return current
        old = store.get(command) or {}
        mutation = (old.get("response") or {}).get("mutation") or {}
        if (
            mutation.get("org_scope") != scope
            or old.get("form_id") != scope["form_id"]
            or store.setting("integration-command-target:" + command)
            != service._command_binding(config)
        ):
            raise ValueError("无法核验原目标身份，请核对原账套和资料编码。")
        prior = pending.get("prior") or {}
        data = old.get("data") or {}
        model = data.get("Model") or data
        number = model.get("FNumber")
        fid = prior.get("fid") or old.get("kingdee_fid")
        if not fid and not number:
            raise ValueError("原资料缺少可核验的编码，请核对金蝶是否已保存。")
        try:
            observed = read_target_document(
                KingdeeInspection(client),
                scope["form_id"],
                config.target_type,
                target_id=str(fid) if fid else None,
                target_number=None if fid else number,
                group_field_key=data.get("GroupFieldKey"),
            )
        except (
            KingdeeClientError,
            ValueError,
            AttributeError,
            TypeError,
            KeyError,
        ) as exc:
            raise ValueError(
                "上次保存结果尚未核验，暂时无法读取金蝶原资料。请检查网络、查看权限和编码唯一性后重新提交。"
            ) from exc
        if service._command_binding(config) != store.setting(
            "integration-command-target:" + command
        ):
            raise ValueError("核验期间目标发生变化，请核对目标账套。")
        if (mutation.get("operation") == "delete" and fid
                and observed.get("kingdee_document_exists") is False
                and observed.get("kingdee_query_status") == "not_found"):
            record = {"command": command, "scope": scope, "state": "deleted", "fid": str(fid)}
            store.update(
                command, org_record=record, status="completed", finished_at=utc_now(),
                error_code=None, error_message=None,
                response_json={**old["response"], "reconciled_delete": True,
                               "original_status": old.get("status")},
            )
            return record
        if (
            not fid
            and observed.get("kingdee_document_exists") is False
            and observed.get("kingdee_query_status") == "not_found"
        ):
            # Only retry a definite absence on an explicit user submission.
            release_rejected(store, scope, command)
            return store.setting(key) or {}
        if (
            observed.get("kingdee_document_exists") is not True
            or observed.get("kingdee_forbid_status") == "B"
            or (fid and str(observed.get("kingdee_fid")) != str(fid))
        ):
            raise ValueError(
                "金蝶原资料不存在、已禁用或内码不一致，请核对原账套后重新提交。"
            )
        if prior and old.get("kingdee_save_status") != "success":
            # An ambiguous update cannot establish the new content. Restore only the known identity.
            store.compare_and_put_setting(
                key, pending, {**prior, "business_hash": None}
            )
            return store.setting(key)
        if (
            not number
            or observed.get("kingdee_bill_no") != number
            or (not fid and not _matches_business_identity(model, observed))
        ):
            raise ValueError(
                f"金蝶已有编码 {number or ''}，无法核验是否为上次保存的资料。请核对编码与原资料归属，排除冲突后重新提交。"
            )
        record = {
            "scope": scope,
            "command": command,
            "state": "bound",
            "fid": positive(observed["kingdee_fid"]),
            "record_id": old["source_record_id"],
            "number": number,
            "recorded_at": utc_now(),
            "version": old["source_version"],
            "rows": [],
            "business_hash": mutation.get("business_hash")
            if fid and old.get("kingdee_save_status") == "success"
            else None,
        }
        # Commit the recovered mapping and verified Save, never invent Submit or Audit success.
        store.update(
            command,
            org_record=record,
            kingdee_fid=record["fid"],
            kingdee_bill_no=number,
            kingdee_save_status="success",
            status="saved",
            finished_at=utc_now(),
            error_code=None,
            error_message=None,
            response_json={
                **old["response"],
                "reconciled_save": True,
                "original_status": old.get("status"),
            },
        )
        return record
