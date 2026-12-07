"""Read-only replay wrapper guards; no live credentials, source or target writes."""

import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("integration_live_recheck")


@pytest.fixture
def args(tmp_path):
    binding = {"allowed_host": "test.invalid", "allowed_account": "test"}
    (tmp_path / "baseline.json").write_text(json.dumps(binding))
    (tmp_path / "execution.json").write_text(
        json.dumps(
            {**binding, "results": [{"id": "task", "response": {"command_id": "cmd"}}]}
        )
    )
    return SimpleNamespace(
        evidence=tmp_path,
        output="result.json",
        execution="execution.json",
        host="test.invalid",
        account="test",
        expectations=None,
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("output", "../escape.json"),
        ("execution", "../escape.json"),
        ("expectations", "../escape.json"),
        ("output", "execution.json"),
        ("host", "other.invalid"),
        ("account", "other"),
    ],
)
def test_inputs_rejected_before_store_access(module, args, monkeypatch, field, value):
    monkeypatch.setattr(
        module, "KingdeeStore", lambda *a: pytest.fail("Store must not be opened")
    )
    setattr(args, field, value)
    with pytest.raises(ValueError):
        module.recheck(args)


@pytest.mark.parametrize(
    "method,host,account,allowed",
    [
        ("View", "test.invalid", "test", True),
        ("Save", "test.invalid", "test", False),
        ("Audit", "test.invalid", "test", False),
        ("Delete", "test.invalid", "test", False),
        ("View", "test.invalid.evil", "test", False),
        ("View", "test.invalid", "production", False),
    ],
)
def test_transport_readonly_and_no_redirects(
    module, monkeypatch, method, host, account, allowed
):
    calls = []
    original = lambda *a, **kw: calls.append(kw) or {}
    monkeypatch.setattr(module.KingdeeClient, "_post", original)
    client = SimpleNamespace(base_url="http://" + host, account_id=account)
    with module.readonly_transport("test.invalid", "test"):
        if allowed:
            module.KingdeeClient._post(
                client, f"/DynamicFormService.{method}.common.kdsvc", {}
            )
            assert calls == [{"no_redirects": True}]
        else:
            with pytest.raises(ValueError, match="guard"):
                module.KingdeeClient._post(
                    client, f"/DynamicFormService.{method}.common.kdsvc", {}
                )
            assert not calls
    assert module.KingdeeClient._post is original


def test_transport_restored_when_service_initialization_fails(
    module, args, monkeypatch
):
    original = module.KingdeeClient._post

    def fail(*a):
        raise RuntimeError("initialization failed")

    monkeypatch.setattr(module, "KingdeeStore", fail)
    with pytest.raises(RuntimeError):
        module.recheck(args)
    assert module.KingdeeClient._post is original


def fake_service(
    module,
    monkeypatch,
    *,
    owner="nx-task:task",
    close_error=False,
    binding_changed=False,
    form="FORM",
):
    payload = {"Model": {"FBillNo": "TEST"}}
    store = SimpleNamespace(
        get=lambda key: {
            "source_system": owner,
            "data": payload,
            "kingdee_fid": "42",
            "form_id": "FORM",
        },
        setting=lambda key: (
            {
                "base_url": "http://test.invalid",
                "account_id": "other" if binding_changed else "test",
                "profile_id": "p",
                "system": "kingdee",
            }
            if key.startswith("integration-command-target:")
            else {
                "id": "p",
                "system": "kingdee",
                "base_url": "http://test.invalid",
                "account_id": "test",
            }
        ),
    )
    queries = []
    metadata = {
        "Entrys": [
            {
                "Key": "FBillHead",
                "EntityType": "HeadEntity",
                "EntryName": "Head",
                "Fields": [{"Key": "FBillNo", "PropertyName": "BillNo"}],
            }
        ]
    }
    inspector = SimpleNamespace(
        client=SimpleNamespace(lcid=2052), business_info=lambda key: metadata
    )

    def query(*a, **kw):
        queries.append(kw)
        return {
            "kingdee_document_exists": True,
            "target_form_id": form,
            "target_data_json": json.dumps({"BillNo": "TEST"}),
        }

    closed = []

    def close():
        closed.append(True)
        if close_error:
            raise RuntimeError("close failed")

    service = SimpleNamespace(
        store=store,
        close=close,
        query_target=query,
        configurations=SimpleNamespace(get=lambda key: {"target_profile_id": "p"}),
        targets=SimpleNamespace(readonly_inspection=lambda cfg: (inspector, None)),
    )
    monkeypatch.setattr(module, "KingdeeStore", lambda *a: store)
    monkeypatch.setattr(module, "KingdeeService", lambda *a: service)
    monkeypatch.setattr(
        module, "IntegrationConfig", SimpleNamespace(from_dict=lambda raw: raw)
    )
    return queries, closed


def test_real_public_store_data_key_and_default_assertions(module, args, monkeypatch):
    queries, closed = fake_service(module, monkeypatch)
    args.expectations = "defaults.json"
    (args.evidence / args.expectations).write_text(
        json.dumps({"task": {"Model": {"FBillNo": "TEST"}}})
    )
    report = module.recheck(args)
    assert report["target_writes"] is False
    result = report["results"][0]
    assert result["field_verification"]["status"] == "verified"
    assert result["default_verification"]["status"] == "verified"
    assert queries == [{"target_id": "42"}]
    assert closed == [True]
    assert json.loads(
        (args.evidence / args.output).read_text(encoding="utf-8")
    ) == json.loads(json.dumps(report))


def test_command_ownership_checked_before_query(module, args, monkeypatch):
    queries, closed = fake_service(module, monkeypatch, owner="nx-task:another-task")
    report = module.recheck(args)
    assert report["results"][0]["field_verification"]["status"] == "unverified"
    assert queries == [] and closed == [True]


def test_guard_restored_even_if_close_fails(module, args, monkeypatch):
    fake_service(module, monkeypatch, close_error=True)
    original = module.KingdeeClient._post
    with pytest.raises(RuntimeError, match="close failed"):
        module.recheck(args)
    assert module.KingdeeClient._post is original


def test_empty_execution_still_writes_report(module, args, monkeypatch):
    execution = json.loads((args.evidence / args.execution).read_text())
    execution["results"] = []
    (args.evidence / args.execution).write_text(json.dumps(execution))
    fake_service(module, monkeypatch)
    assert module.recheck(args)["results"] == []
    assert (args.evidence / args.output).is_file()


def test_original_binding_change_blocks_read(module, args, monkeypatch):
    queries, _ = fake_service(module, monkeypatch, binding_changed=True)
    report = module.recheck(args)
    assert not queries
    assert report["results"][0]["field_verification"]["status"] == "unverified"


def test_wrong_form_never_verifies_fields(module, args, monkeypatch):
    fake_service(module, monkeypatch, form="OTHER_FORM")
    report = module.recheck(args)
    assert report["results"][0]["field_verification"]["status"] == "unverified"


@pytest.mark.parametrize("failed_read", [False, True])
def test_optional_payable_result_is_separate_from_primary_fields(
    module, args, monkeypatch, failed_read
):
    fake_service(module, monkeypatch, form="PUR_MRB")
    service = module.KingdeeService(None)
    original_get = service.store.get
    service.store.get = lambda key: {**original_get(key), "form_id": "PUR_MRB"}
    calls = []

    def inspect(*a):
        calls.append(True)
        if failed_read:
            raise ValueError("Upstream read unavailable")
        return {"status": "mismatch"}

    monkeypatch.setattr(module, "inspect_return_payable_prices", inspect)
    args.verify_return_payables = True
    item = module.recheck(args)["results"][0]
    assert calls == [True]
    assert item["field_verification"]["status"] == "verified"
    assert item["payable_price_verification"]["status"] == (
        "unverified" if failed_read else "mismatch"
    )
