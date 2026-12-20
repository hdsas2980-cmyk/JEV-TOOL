"""NX response and latest-observation rules, no real target writes."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_org_delivery import routed as routed_fixture
from test_org_delivery import task
from test_org_fanout import (
    KingdeeClientError,
    KingdeeOperationResult,
    mock_views,
)

from jev_workspace.core.api import integration_trigger as api
from jev_workspace.core.integrations import delivery_receipt as receipt
from jev_workspace.core.integrations.kingdee import mutations
from jev_workspace.core.integrations.kingdee.client import _error_message


@pytest.fixture
def env(monkeypatch):
    gen = routed_fixture.__wrapped__(monkeypatch)
    s, targets = next(gen)
    states = mock_views(monkeypatch, targets)

    def view(binding, form, fid, *args):
        code = binding["account_id"][-2:]
        status = states.get(code, "A")
        return {
            "kingdee_fid": fid,
            "kingdee_document_exists": True,
            "kingdee_status_verified": True,
            "kingdee_document_status": status,
            "kingdee_document_status_name": {"A": "创建", "B": "审核中", "C": "已审核"}[
                status
            ],
            "kingdee_entry_ids": [{"entry_id": "not-a-receipt"}],
        }

    s.targets.command_document_status = view
    s.store.put_setting(
        "integration-organizations:v1",
        {"items": [{"code": "01", "name": "优品"}, {"code": "02", "name": "智能"}]},
    )
    app = FastAPI()
    app.state.kingdee_service = s
    app.include_router(api.trigger_router)
    monkeypatch.setattr(api, "has_valid_access_token", lambda request: True)
    with TestClient(app) as client:

        def post(**kw):
            res = client.post(
                "/v1/nx/integration/external-executions",
                json={"task_id": "org-supplier", "record_id": "7", **kw},
            )
            assert res.status_code == 200
            return res.json()

        yield s, targets, states, post
    gen.close()


def identities(s):
    return {row["scope"]["org_code"]: row for row in s.store.settings("org-master:")}


@pytest.mark.parametrize("params", [{"org_code": "01"}, {"org_codes": ["01", "02"]}])
def test_master_auto_ignores_legacy_fid_and_uses_each_binding_on_repeat(env, params):
    service, targets, _states, post = env
    original = service.sources.integration_preview
    legacy = 1067166

    def preview(*args, **kwargs):
        doc = original(*args, **kwargs)
        doc["documents"][0]["identity"]["fid"] = legacy
        return doc

    service.sources.integration_preview = preview
    first = post(operation="auto", **params)
    assert first["success"], first
    codes = params.get("org_codes", ["01"])
    assert {k: v["fid"] for k, v in identities(service).items()} == {k: "900" + k for k in codes}
    if len(codes) == 1:
        assert first["kingdee_fid"] == "90001"
    else:
        assert set(first) == {"message", "success", "delivery_status"}
    legacy = 999999
    assert post(operation="auto", **params)["success"]
    assert [len(targets[k].calls) for k in codes] == [1] * len(codes)


@pytest.mark.parametrize("params", [{"org_code": "01"}, {"org_codes": ["01", "02"]}])
@pytest.mark.parametrize("operation", ["auto", "save"])
def test_nx_explicit_operation_reaches_every_selected_branch(env, monkeypatch, params, operation):
    service, _targets, _states, post = env
    original = service.trigger_task
    received = []

    def trigger(*args, **kwargs):
        received.append((kwargs["org_code"], kwargs["operation"]))
        return original(*args, **kwargs)

    monkeypatch.setattr(service, "trigger_task", trigger)
    assert post(operation=operation, **params)["success"]
    assert received == [(code, operation) for code in params.get("org_codes", ["01"])]


def test_raw_text_and_failed_without_fid(env):
    s, targets, _states, post = env

    def ok(**kw):
        return KingdeeOperationResult(
            "save",
            True,
            "90001",
            "S7",
            {
                "Result": {
                    "ResponseStatus": {"SuccessEntitys": [{"Message": "新增报表成功"}]}
                }
            },
        )

    def fail(**kw):
        raise KingdeeClientError(
            "kingdee_save_failed",
            _error_message(
                {
                    "Result": {
                        "ResponseStatus": {"Errors": [{"Message": "分组不存在。"}]}
                    }
                }
            ),
        )

    targets["01"].save = ok
    targets["02"].save = fail
    b = post(org_codes=["01", "02"])
    assert b == {
        "message": "优品：新增报表成功；智能：分组不存在。",
        "success": False,
        "delivery_status": "partial_success",
    }
    rows = identities(s)
    assert rows["01"]["fid"] == "90001" and rows["01"]["state"] == "bound"
    assert not rows.get("02", {}).get("fid")
    assert not s.store.settings("org-status:")
    assert len(s.store.settings("org-target:")) == 1
    assert set(post(task_id="missing", org_codes=["01", "02"])) == set(b)


def test_noop_no_manifest_no_extra_lookup_and_verified_single(env, monkeypatch):
    s, targets, _states, post = env
    assert post(org_codes=["01", "02"])["success"]
    original = mutations.read_target_document

    def read(*args, **kwargs):
        return dict(
            original(*args, **kwargs),
            kingdee_status_verified=True,
            kingdee_document_status_name="创建",
        )

    monkeypatch.setattr(mutations, "read_target_document", read)
    monkeypatch.setattr(s, "query_command", lambda *args: pytest.fail("second lookup"))
    before = identities(s)
    for _ in range(10):
        assert post(org_codes=["01", "02"])["success"]
    assert len(s.store.settings("org-delivery:")) == 1 and identities(s) == before
    b = post(org_code="01")
    assert (
        b["kingdee_document_status_name"] == "创建"
        and b["kingdee_status_verified"]
        and "command_id" not in b
    )
    assert len(s.store.integration_execution_records("org-supplier")) == 2
    assert [len(t.calls) for t in targets.values()] == [1, 1]


def test_audit_failure_keeps_saved_fid_and_observed_state(env):
    s, targets, states, post = env
    config = task(True)
    config.target_actions = ["Save", "Submit", "Audit"]
    s.configurations.save(config.to_dict())

    def submit(**kw):
        states["01"] = "B"
        return KingdeeOperationResult(
            "submit", True, "90001", "S7", {"Message": "已提交"}
        )

    def audit(**kw):
        raise KingdeeClientError("kingdee_audit_failed", "资料校验未通过。")

    targets["01"].submit = submit
    targets["01"].audit = audit
    b = post(org_code="01")
    row = identities(s)["01"]
    assert (
        b["message"] == "优品：已完成保存、提交；资料校验未通过。" and not b["success"]
    )
    assert (
        "kingdee_entry_ids" not in b
        and b["kingdee_fid"] == row["fid"] == "90001"
    )
    assert b["kingdee_status_verified"] and b["kingdee_document_status_name"] == "审核中"
    assert row["state"] == "bound" and not s.store.settings("org-status:")

    def recheck(**kw):
        states["01"] = "C"
        return KingdeeOperationResult(
            "audit", True, "90001", "S7", {"Result": {"Message": "审核完成！"}}
        )

    targets["01"].audit = recheck
    b = post(org_code="01")
    assert b["message"] == "优品：审核完成！" and b["success"]
    assert (
        len(targets["01"].calls) == 1 and b["kingdee_document_status_name"] == "已审核"
    )


def test_failed_read_does_not_invent_status_or_lose_identity(env):
    s, targets, _states, post = env
    s.targets.command_document_status = lambda *args: (_ for _ in ()).throw(
        RuntimeError("network")
    )
    b = post(org_code="01")
    row = identities(s)["01"]
    assert (
        b["success"]
        and b["kingdee_query_status"] == "query_failed"
        and "kingdee_document_status" not in b
    )
    assert (
        row["fid"] == "90001" and row["state"] == "bound" and not s.store.settings("org-status:")
    )
    assert len(targets["01"].calls) == 1


@pytest.mark.parametrize("codes", [["01"], ["01", "02"]])
def test_verified_once_per_written_branch_without_display_storage(env, monkeypatch, codes):
    s, targets, _states, post = env
    original = s.query_command
    checked = []

    def query(command):
        checked.append(command)
        return original(command)

    monkeypatch.setattr(s, "query_command", query)
    params = {"org_code": codes[0]} if len(codes) == 1 else {"org_codes": codes}
    assert post(**params)["success"]
    assert post(**params)["success"]
    assert len(set(checked)) == len(checked) == len(codes)
    assert all(len(targets[c].calls) == 1 for c in codes)
    assert not s.store.settings("org-status:")


def test_message_fallback_and_redaction():
    assert (
        receipt.success_text(
            {
                "status": "audited",
                "response": {"save": {"Message": "已保存"}, "audit": {}},
            }
        )
        == ""
    )
    assert receipt.operation_text({"Message": "token=private"}) == ""
    assert (
        receipt.operation_text(
            {"Result": {"ResponseStatus": {"MsgInfos": [{"Message": "提示"}]}}}
        )
        == "提示"
    )
    assert _error_message({"Result": {"Message": "不可用"}}) == "不可用"
    assert "private" not in _error_message({"Message": "password=private"})


def test_no_live_entries_on_document_lifecycle():
    result = {
        "status": "completed",
        "kingdee_fid": "100",
        "kingdee_entry_ids": [{"entry_id": "11"}],
        "kingdee_subentry_ids": [{}],
        "response": {
            "mutation": {
                "operation": "withdraw",
                "org_scope": {"master": False, "org_code": "01"},
            }
        },
    }
    body = receipt.execution_payload(result, True, "优品：")
    assert "kingdee_entry_ids" not in body and "kingdee_subentry_ids" not in body
    assert body["delivery_status"] == "withdrawn" and body["success"]
