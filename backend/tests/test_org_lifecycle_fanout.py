"""All actions use the same account fan-out; synthetic target, no live ERP writes."""
from copy import deepcopy

import pytest
from test_org_delivery import FakeTarget, route, task
from test_org_delivery import routed as routed_fixture
from test_org_fanout import mock_views, payload

from jev_workspace.core.integrations import org_delivery as fan
from jev_workspace.core.integrations.kingdee.client import (
    KingdeeClientError,
    KingdeeOperationResult,
)
from jev_workspace.core.integrations.trigger_guard import TRIGGER_OPERATIONS


@pytest.fixture
def env(monkeypatch, request):
    generator = routed_fixture.__wrapped__(monkeypatch)
    s, accounts = next(generator)
    count = getattr(request, "param", 2)
    codes = [f"{i:02}" for i in range(1, count + 1)]
    for code in codes:
        accounts.setdefault(code, FakeTarget(code))
    config = task(True)
    config.target_options["org_routes"] = [route(code) for code in codes]
    s.configurations.save(config.to_dict())
    states = mock_views(monkeypatch, accounts)
    calls, rejected = [], set()
    exists = {code: True for code in accounts}

    def action(code, name):
        def invoke(**kw):
            op = kw.get("action", name)
            calls.append((code, op, deepcopy(kw)))
            assert kw["fid"] == "900" + code
            if (code, op) in rejected:
                raise KingdeeClientError("kingdee_" + op + "_failed", "金蝶实际拒绝文字")
            if op == "delete":
                exists[code] = False
            else:
                states[code] = {"submit": "B", "audit": "C", "unaudit": "A", "withdraw": "A"}[op]
            return KingdeeOperationResult(op, True, kw["fid"], "S7", {
                "Result": {"ResponseStatus": {"SuccessEntitys": [{"Message": op + "原文成功"}]}}
            })
        return invoke

    for code, target in accounts.items():
        target.submit = action(code, "submit")
        target.audit = action(code, "audit")
        target.reverse_action = action(code, "reverse")

    def read(binding, form, fid, kind, data):
        code = binding["account_id"][-2:]
        return {"kingdee_document_exists": exists[code], "kingdee_fid": "900" + code,
                "kingdee_document_status": states.get(code, "A"), "kingdee_status_verified": True}

    s.targets.command_document_status = read
    yield s, accounts, states, calls, rejected, exists
    try:
        next(generator)
    except StopIteration:
        pass


@pytest.mark.parametrize("operation", TRIGGER_OPERATIONS)
def test_all_operations_allowed_on_array(operation):
    assert payload(operation=operation).operation == operation


@pytest.mark.parametrize("operation", ["submit", "audit", "withdraw", "unaudit", "delete"])
def test_lifecycle_uses_each_target_identity_no_save(env, operation):
    s, accounts, states, calls, _, _ = env
    assert fan.execute(s, payload())["success"]
    for code in states:
        states[code] = "A"
    result = fan.execute(s, payload(operation=operation))
    assert result["success"], result
    assert sorted((code, name, kw["fid"]) for code, name, kw in calls) == [
        ("01", operation, "90001"), ("02", operation, "90002")]
    assert [len(t.calls) for t in accounts.values()] == [1, 1]
    assert result["message"].count(operation + "原文成功") == 2


@pytest.mark.parametrize("operation", ["submit", "audit", "withdraw", "unaudit", "delete"])
def test_business_failure_is_local_to_account(env, operation):
    s, _, _, calls, rejected, _ = env
    assert fan.execute(s, payload())["success"]
    rejected.add(("02", operation))
    result = fan.execute(s, payload(operation=operation))
    assert result["delivery_status"] == "partial_success", result
    assert result["succeeded_org_codes"] == "01" and result["failed_org_codes"] == "02"
    assert "金蝶实际拒绝文字" in result["message"]
    assert len(calls) == 2


def test_missing_target_binding_does_not_block_other_account(env):
    s, accounts, _, calls, _, _ = env
    accounts["02"].case = "failed"
    assert not fan.execute(s, payload())["success"]
    result = fan.execute(s, payload(operation="submit"))
    assert result["delivery_status"] == "partial_success", result
    assert [(code, op) for code, op, _ in calls] == [("01", "submit")]


def test_warehouse_fanout_is_not_a_license_module_decision(env, monkeypatch):
    s, accounts, _, _, _, _ = env
    config = task(True)
    config.target_type = "warehouse"
    config.id = "warehouse"
    s.configurations.save(config.to_dict())
    def preview(*a, **kw):
        return {"status": "sample_validated", "errors": [], "has_more": False,
                "documents": [{"source_key": "7", "identity": {"record_id": "7"},
                               "data": {"Model": {"FNumber": "W7"}}}]}
    s.sources.integration_preview = preview
    for code, target in accounts.items():
        def save(*, form_id, data, code=code, target=target):
            assert form_id == "BD_STOCK"
            target.calls.append(deepcopy(data))
            return KingdeeOperationResult("save", True, "900" + code, "W7", {})
        target.save = save
    result = fan.execute(s, payload(task_id="warehouse"))
    assert result["success"], result
    assert [len(t.calls) for t in accounts.values()] == [1, 1]


def test_partial_delete_repeated_full_request_rechecks_successful_branch(env, monkeypatch):
    from jev_workspace.core.integrations.kingdee import mutations
    s, accounts, _, calls, rejected, exists = env
    assert fan.execute(s, payload())["success"]
    read = mutations.read_target_document
    def view(api, *a, **kw):
        if not exists[api.client.code]:
            return {"kingdee_document_exists": False, "kingdee_query_status": "not_found"}
        return read(api, *a, **kw)
    monkeypatch.setattr(mutations, "read_target_document", view)
    rejected.add(("02", "delete"))
    first = fan.execute(s, payload(operation="delete"))
    assert first["delivery_status"] == "partial_success", first
    rejected.clear()
    second = fan.execute(s, payload(operation="delete"))
    assert second["success"], second["message"]
    assert sorted((code, op) for code, op, _ in calls) == [("01", "delete"), ("02", "delete"), ("02", "delete")]
    assert [len(t.calls) for t in accounts.values()] == [1, 1]


def test_delete_ack_without_confirmed_absence_is_not_all_success(env):
    s, _, _, _, _, _ = env
    assert fan.execute(s, payload())["success"]
    s.targets.command_document_status = lambda *a: {"kingdee_document_exists": True}
    result = fan.execute(s, payload(operation="delete"))
    assert not result["success"] and result["pending_count"] == 2, result


@pytest.mark.parametrize("env", [5], indirect=True)
@pytest.mark.parametrize("operation", TRIGGER_OPERATIONS)
def test_five_accounts_all_operations(env, operation):
    s, accounts, _, calls, _, _ = env
    codes = list(accounts)
    if operation not in {"auto", "insert", "save"}:
        assert fan.execute(s, payload(org_codes=codes))["success"]
    result = fan.execute(s, payload(operation=operation, org_codes=codes))
    assert result["success"] and result["success_count"] == 5, result
    if operation in {"delete", "submit", "audit", "withdraw", "unaudit"}:
        assert sorted((c, op) for c, op, _ in calls) == [(c, operation) for c in codes]
        assert [len(t.calls) for t in accounts.values()] == [1] * 5


def test_unknown_delete_is_reconciled_on_next_explicit_request(env, monkeypatch):
    from jev_workspace.core.integrations import master_recovery
    from jev_workspace.core.integrations.kingdee import mutations
    s, accounts, _, calls, _, exists = env
    assert fan.execute(s, payload())["success"]
    original = accounts["02"].reverse_action
    def lost(**kw):
        original(**kw)
        raise KingdeeClientError("kingdee_timeout", "response lost", unknown=True)
    accounts["02"].reverse_action = lost
    original_read = mutations.read_target_document
    def view(api, *a, **kw):
        if not exists[api.client.code]:
            return {"kingdee_document_exists": False, "kingdee_query_status": "not_found"}
        return original_read(api, *a, **kw)
    monkeypatch.setattr(mutations, "read_target_document", view)
    monkeypatch.setattr(master_recovery, "read_target_document", view)
    first = fan.execute(s, payload(operation="delete"))
    assert first["delivery_status"] == "pending_verification", first
    second = fan.execute(s, payload(operation="delete"))
    assert second["success"], second["message"]
    assert len(calls) == 2


def test_single_account_repeat_delete_matches_fanout(env, monkeypatch):
    from jev_workspace.core.integrations.delivery_receipt import execution_payload
    from jev_workspace.core.integrations.kingdee import mutations
    s, _, _, _, _, _ = env
    assert fan.execute(s, payload())["success"]
    assert fan.execute(s, payload(operation="delete"))["success"]
    monkeypatch.setattr(mutations, "read_target_document", lambda *a, **kw: {
        "kingdee_document_exists": False, "kingdee_query_status": "not_found"})
    item = s.trigger_task("org-supplier", selector={"record_id":"7"}, org_code="01", operation="delete")
    result = execution_payload(item, True, "优品：")
    assert result["success"] and "删除已完成" in result["message"], result


def test_published_openapi_accepts_same_nine_multi_operations():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for file in ("jev-external-apifox.openapi.json", "integration-nx-apifox.openapi.json"):
        schemas = json.loads((root / "docs" / file).read_text(encoding="utf8"))["components"]["schemas"]
        for name, selector in (("ExecuteByRecordId", "record_id"), ("ExecuteByBusinessNo", "business_no")):
            schema = schemas[name]
            assert selector in schema["required"]
            assert set(schema["properties"]["operation"]["enum"]) == set(TRIGGER_OPERATIONS)
            assert set(schema["oneOf"][1]["properties"]["operation"]["enum"]) == set(TRIGGER_OPERATIONS)
            assert schema["properties"]["org_codes"]["type"] == "array"
            assert schema["oneOf"][1]["not"]["required"] == ["org_code"]
