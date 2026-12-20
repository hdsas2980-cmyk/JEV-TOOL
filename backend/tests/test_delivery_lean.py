"""Regression gates for request-local metadata and atomic Save-only delivery."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from jev_workspace.core.api.integration_trigger import (
    FixedExternalTriggerRequest,
    _deliver_and_verify,
)
from jev_workspace.core.integrations import org_storage
from jev_workspace.core.integrations.kingdee.client import KingdeeClientError
from jev_workspace.core.integrations.kingdee.inspection import (
    KingdeeInspection,
    delivery_form_scope,
)
from jev_workspace.core.services.kingdee import _finished_fields


class Reader:
    def __init__(self):
        self._session_id = "same-visible-id"
        self.calls = []

    def _post(self, path, payload, *_args, **_kwargs):
        self.calls.append(path.split(".")[-3])
        form = payload["data"]["FormId"]
        return {
            "Result": {
                "ResponseStatus": {"IsSuccess": True},
                "NeedReturnData": {"Id": form, "Entrys": [{"Fields": []}]},
            }
        }


def test_one_post_reads_metadata_once_but_always_checks_status():
    client = Reader()
    queries = []

    def deliver(*args, **kwargs):
        KingdeeInspection(client).business_info("PO")["Entrys"].clear()
        return {"command_id": "one", "status": "saved"}

    def verify(command):
        queries.append(command)
        assert KingdeeInspection(client).business_info("PO")["Entrys"]
        return {"kingdee_status_verified": True}

    service = SimpleNamespace(trigger_task=deliver, query_command=verify)
    payload = FixedExternalTriggerRequest(task_id="test", record_id="r")
    for _ in range(2):
        result, completed = _deliver_and_verify(service, payload)
        assert completed and result["kingdee_status_verified"]
    assert queries == ["one", "one"] and len(client.calls) == 2
    verify("later")
    assert len(client.calls) == 3


def test_scope_excludes_other_clients_sessions_forms_and_live_reads():
    a, b = Reader(), Reader()
    with delivery_form_scope():
        for c in (a, b, a):
            KingdeeInspection(c).business_info("PO")
        a._session_id = "renewed"
        KingdeeInspection(a).business_info("PO")
        KingdeeInspection(a).business_info("IO")
        for _ in range(2):
            KingdeeInspection(a)._request("ExecuteBillQuery", {"FormId": "PO"})
    assert len(a.calls) == 5 and len(b.calls) == 1


def test_invalid_forms_are_not_cached_and_failure_ends_scope(monkeypatch):
    client = Reader()
    api = KingdeeInspection(client)
    with pytest.raises(RuntimeError, match="abort"), delivery_form_scope():
        with monkeypatch.context() as mp:
            mp.setattr(api, "_data", lambda x: {})
            with pytest.raises(KingdeeClientError):
                api.business_info("PO")
        api.business_info("PO")
        raise RuntimeError("abort")
    api.business_info("PO")
    assert len(client.calls) == 3


def test_verification_error_never_reposts():
    service = MagicMock()
    service.trigger_task.return_value = {"command_id": "id", "status": "saved"}
    service.query_command.side_effect = TimeoutError()
    result, completed = _deliver_and_verify(
        service, FixedExternalTriggerRequest(task_id="test", record_id="r")
    )
    assert completed and result["kingdee_status_verified"] is False
    assert result["kingdee_query_status"] == "query_failed"
    assert service.trigger_task.call_count == service.query_command.call_count == 1


def test_projection_checks_three_objects_in_one_statement_and_fails_closed():
    store = MagicMock(engine="mssql")
    db = store._connection.__enter__.return_value
    org_storage.require_projection(store)
    db.execute.assert_called_once()
    sql = db.execute.call_args.args[0]
    for name in (*org_storage.PROJECTION_VIEWS, "JEV_OrgIdentity"):
        assert f"FROM dbo.{name}" in sql
    db.execute.side_effect = RuntimeError("missing")
    with pytest.raises(org_storage.BindingConflict):
        org_storage.require_projection(store)


def test_fresh_projection_only_installs_identity_and_entry_receipt_objects():
    db = MagicMock()
    cursor = db.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = []
    org_storage.provision_projection(db)
    statements = [call.args[0] for call in cursor.execute.call_args_list]
    assert statements[:-1] == [org_storage.DDL, *org_storage.PROJECTION_VIEWS.values()]
    assert set(org_storage.PROJECTION_VIEWS) == {"V_JEV_MASTER_IDENTITY", "V_JEV_ENTRY_RECEIPT"}
    assert "org-master:" in statements[-1] and "org-receipt:" in statements[-1]
    assert not any("org-status:" in sql or "JEV_MasterStatus" in sql for sql in statements)


def test_multirow_projection_keeps_keys_bound_and_batches_bounded():
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    record = {
        "scope": {
            "master": False,
            "org_code": "01",
            "source_id": "s",
            "source_database": "NX",
            "source_table": "dbo.MMPO",
            "source_key": "7",
            "account_id": "account",
            "form_id": "PO",
        },
        "record_id": "7",
        "command": "c",
        "state": "ready",
        "fid": "80",
        "number": "B",
        "version": "v",
        "rows": [
            {"entity": "detail", "source_entry_key": f"O'{i}", "entry_id": i + 1}
            for i in range(101)
        ],
    }
    org_storage.project(connection, "key", record)
    delete, *batches = cursor.execute.call_args_list
    assert delete.args[0].startswith("DELETE")
    assert [len(b.args[1]) for b in batches] == [950, 950, 19]
    for b in batches:
        assert b.args[0].count("%s") == len(b.args[1]) and "O'" not in b.args[0]
    assert [v for b in batches for v in b.args[1][14::19]] == [
        f"O'{i}" for i in range(101)
    ]


def test_save_only_preserves_inbound_manual_finance_boundary():
    fields = _finished_fields({"document_type": "purchase_in_stock"})
    assert fields["status"] == "saved" and fields["finished_at"]
    assert fields["kingdee_audit_status"] == "manual_kingdee"
    assert fields["kingdee_downstream_status"] == "finance_review_required"
