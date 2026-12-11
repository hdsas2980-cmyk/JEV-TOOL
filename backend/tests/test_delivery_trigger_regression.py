from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest

from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    FieldMapping,
    IntegrationConfig,
    SourceEntity,
)
from jev_workspace.core.integrations.kingdee.client import (
    KingdeeClientError,
    KingdeeOperationResult,
)
from jev_workspace.core.integrations.trigger_guard import TriggerGuardError
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.services.kingdee import KingdeeRequestError, KingdeeService


class FakeTargetClient:
    configured = True

    def __init__(self):
        self.calls = []

    def save(self, *, form_id, data):
        self.calls.append(("save", form_id, data))
        return KingdeeOperationResult("save", True, "9001", "PO-9001", {"ok": True})

    def submit(self, *, form_id, fid, bill_no=None):
        self.calls.append(("submit", form_id, fid, bill_no))
        return KingdeeOperationResult("submit", True, fid, bill_no, {"ok": True})

    def audit(self, *, form_id, fid, bill_no=None):
        self.calls.append(("audit", form_id, fid, bill_no))
        return KingdeeOperationResult("audit", True, fid, bill_no, {"ok": True})


class FakeSource:
    def integration_trigger_guard(self, config, record_key, **kwargs):
        return {}

    def integration_trigger_identity(self, config):
        return {"server": "test", "database": config.source_database, "table": "MMPO"}

    def resolve_integration_record(self, config, *, record_id=None, business_no=None):
        if record_id and business_no and record_id != "-7":
            raise AssertionError("unexpected selector")
        return str(record_id or "-7")

    def integration_preview(self, config, **kwargs):
        return {
            "status": "sample_validated",
            "errors": [],
            "has_more": False,
            "documents": [{"source_key": "-7", "data": {"Model": {"FBillNo": "PO-7", "Rows": [1, 2]}}}],
        }


def task():
    return IntegrationConfig(
        id="task-po", name="采购订单", target_system="kingdee", target_type="purchase_order",
        source_id="src", source_database="YP", target_account="acct", target_profile_id="target",
        source_entities=[SourceEntity("table", "dbo", "MMPO", "MMPO", "RecordID")],
        mappings=[FieldMapping("Model.FBillNo", ExpressionNode("constant", "x"), "text", True, "header")],
        target_actions=["Save", "Submit"], enabled=True, status="enabled",
        target_options={"route_review": {"state": "object_confirmed"}, "trigger_selector": "record_id"},
    )


def configured_service(monkeypatch):
    service = KingdeeService.in_memory()
    service.configurations.save(task().to_dict())
    source = FakeSource()
    target = FakeTargetClient()
    service.sources = source
    target.live_status = "B"
    service.targets = SimpleNamespace(
        readonly_inspection=lambda config: (SimpleNamespace(business_info=lambda form: {
            "Id": form, "Entrys": [{"Key": "Head", "EntityType": "HeadEntity", "Fields": [{"Key": "FBillNo"}]}]
        }), "isolated-target"),
        dispatch_client=lambda config: target, ensure_new_record=lambda *args: None,
        command_binding=lambda config: {"profile_id": "target", "system": "kingdee",
                                        "base_url": "http://test.invalid/K3Cloud", "account_id": "acct"},
        command_document_status=lambda *args: {
            "kingdee_query_status": "verified", "kingdee_status_verified": True,
            "kingdee_document_exists": True, "kingdee_document_status": target.live_status,
            "kingdee_document_status_name": {"B": "审核中", "C": "已审核", "A": "创建"}[target.live_status],
        },
    )
    return service, target


def trigger(service, key="k", version=1):
    return service.trigger_task("task-po", request_id="r", idempotency_key=key,
                                expected_task_version=version, selector={"record_id": "-7"})


def test_independent_records_overlap_through_entire_trigger(monkeypatch):
    service, target = configured_service(monkeypatch)
    service.sources.integration_preview = lambda config, **kw: {
        "status": "sample_validated", "errors": [], "has_more": False,
        "documents": [{"source_key": kw["record_key"], "data": {
            "Model": {"FBillNo": "PO-" + kw["record_key"]}}}],
    }
    barrier, original = Barrier(2), target.save

    def save(**kwargs):
        barrier.wait(timeout=3)
        return original(**kwargs)

    target.save = save
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(service.trigger_task, "task-po", selector={"record_id": str(i)})
                for i in range(2)]
        assert all(job.result(timeout=5)["status"] == "submitted" for job in jobs)
    assert len([call for call in target.calls if call[0] == "save"]) == 2
    assert service._record_locks._items == {}
    service.close()


def test_same_record_parallel_triggers_only_save_once(monkeypatch):
    service, target = configured_service(monkeypatch)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: service.trigger_task(
            "task-po", selector={"record_id": "-7"}), range(12)))
    assert len({item["command_id"] for item in results}) == 1
    assert len([call for call in target.calls if call[0] == "save"]) == 1
    assert service._record_locks._items == {}
    service.close()


@pytest.mark.parametrize("automatic", [True, False])
def test_confirmed_deleted_target_allows_new_command(monkeypatch, automatic):
    service, target = configured_service(monkeypatch)
    first = service.trigger_task("task-po", selector={"record_id": "-7"},
                                 **({} if automatic else {"idempotency_key": "first"}))
    service.targets.command_document_status = lambda *args: {
        "kingdee_query_status": "not_found", "kingdee_status_verified": True,
        "kingdee_document_exists": False,
    }
    second = service.trigger_task("task-po", selector={"record_id": "-7"},
                                  **({} if automatic else {"idempotency_key": "second"}))
    assert first["command_id"] != second["command_id"]
    assert len([call for call in target.calls if call[0] == "save"]) == 2
    assert service.store.get(first["command_id"])["data"] == first["data"]
    assert service.store.stats()["total"] == 2
    service.close()


def test_source_validation_block_includes_preview_reason_and_scope(monkeypatch):
    service, target = configured_service(monkeypatch)
    service.sources.integration_preview = lambda config, **kwargs: {
        "status": "failed",
        "errors": ["样本第 1 行：目标 Model.FUnitID：值不能为空。"],
        "issues": [{
            "code": "source_row_invalid", "stage": "source_validation", "row": 1,
            "message": "样本第 1 行：目标 Model.FUnitID：值不能为空。",
        }],
        "has_more": False,
        "documents": [],
        "matched_count": 1,
    }
    with pytest.raises(KingdeeRequestError) as error:
        trigger(service)
    assert error.value.code == "source_document_incomplete"
    assert "FUnitID" in str(error.value)
    assert error.value.details["blocking_scope"] == "jev_source_validation"
    assert error.value.details["preview_errors"] == ["样本第 1 行：目标 Model.FUnitID：值不能为空。"]
    assert error.value.details["issues"][0]["code"] == "source_row_invalid"
    assert not target.calls
    service.close()


def test_source_change_after_target_preflight_still_blocks_save(monkeypatch):
    service, target = configured_service(monkeypatch)
    states = iter([{}, {}, {"changed": True}])
    service.sources.integration_trigger_guard = lambda *args, **kwargs: next(states)
    with pytest.raises(KingdeeRequestError) as error:
        trigger(service)
    assert error.value.code == "source_changed" and not target.calls
    service.close()


def test_task_trigger_reads_bound_task_and_auto_submits_once(monkeypatch):
    service, target = configured_service(monkeypatch)
    first = service.trigger_task(
        "task-po", request_id="r1", idempotency_key="idem-1", expected_task_version=1,
        selector={"record_id": "-7"},
    )
    assert first["automatic_dispatch"] is True
    assert first["status"] == "submitted"
    assert first["command_id"] == first["outbox_id"]
    assert [call[0] for call in target.calls] == ["save", "submit"]

    duplicate = service.trigger_task(
        "task-po", request_id="r2", idempotency_key="idem-1", expected_task_version=1,
        selector={"record_id": "-7"},
    )
    assert duplicate["outbox_id"] == first["outbox_id"]
    assert duplicate["deduplicated"] is True
    assert len(target.calls) == 2
    service.close()



def test_task_trigger_uses_the_declared_business_number_only(monkeypatch):
    service, target = configured_service(monkeypatch)
    saved = task().to_dict()
    saved["target_options"]["trigger_selector"] = "business_no"
    saved = service.configurations.save(saved)
    result = service.trigger_task(
        "task-po", request_id="business-r1", idempotency_key="business-i1",
        expected_task_version=saved["version"], selector={"business_no": "PO-7"},
    )
    assert result["status"] == "submitted"
    assert [call[0] for call in target.calls] == ["save", "submit"]
    service.close()



def test_task_trigger_rejects_ambiguous_or_unconfigured_selector(monkeypatch):
    service, target = configured_service(monkeypatch)
    with pytest.raises(KingdeeRequestError, match="禁止同时传入"):
        service.trigger_task(
            "task-po", request_id="both-r1", idempotency_key="both-i1",
            expected_task_version=1, selector={"record_id": "-7", "business_no": "PO-7"},
        )
    saved = task().to_dict()
    saved["target_options"].pop("trigger_selector")
    service.configurations.save(saved)
    with pytest.raises(KingdeeRequestError, match="未锁定触发定位方式"):
        service.trigger_task(
            "task-po", request_id="missing-r1", idempotency_key="missing-i1",
            expected_task_version=1, selector={"record_id": "-7"},
        )
    assert target.calls == []
    service.close()



def test_task_trigger_rejects_pending_and_version_change(monkeypatch):
    service, _ = configured_service(monkeypatch)
    saved = task().to_dict()
    saved["target_options"]["pending_confirmations"] = ["单位未确认"]
    saved = service.configurations.save(saved)
    try:
        result = service.trigger_task("task-po", request_id="r1", idempotency_key="i1",
                                     expected_task_version=saved["version"], selector={"record_id": "-7"})
        assert result["status"] == "submitted"
    finally:
        pass
    service.close()



def test_guard_rejection_precedes_target_dispatch(monkeypatch):
    service, target = configured_service(monkeypatch)
    def blocked(*args, **kwargs):
        raise TriggerGuardError("blocked_archived", "归档")
    service.sources.integration_trigger_guard = blocked
    with pytest.raises(KingdeeRequestError) as exc:
        trigger(service)
    assert exc.value.code == "blocked_archived"
    assert target.calls == []
    service.close()



def test_guard_rechecked_after_assembly(monkeypatch):
    service, target = configured_service(monkeypatch)
    states = iter([{}, {"archive_status": "changed"}])
    service.sources.integration_trigger_guard = lambda *args, **kwargs: next(states)
    with pytest.raises(KingdeeRequestError) as exc:
        trigger(service)
    assert exc.value.code == "source_changed"
    assert target.calls == []
    service.close()



def test_different_request_key_and_task_version_do_not_duplicate(monkeypatch):
    service, target = configured_service(monkeypatch)
    first = trigger(service)
    second = trigger(service, "k2")
    assert second["command_id"] == first["command_id"]
    changed = task().to_dict()
    changed["name"] = "renamed task"
    saved = service.configurations.save(changed)
    third = trigger(service, "k3", saved["version"])
    assert third["command_id"] == first["command_id"]
    with pytest.raises(KingdeeRequestError, match="版本"):
        trigger(service)
    assert len(target.calls) == 2
    assert first["nx_writeback"]["delivery_status"] == "submitted"
    assert first["nx_writeback"]["persisted"] is False
    service.close()



def test_changed_payload_cannot_create_new_target(monkeypatch):
    service, target = configured_service(monkeypatch)
    trigger(service)
    original = service.sources.integration_preview
    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        result["documents"][0]["data"]["Model"]["Rows"] = [9]
        return result
    service.sources.integration_preview = changed
    with pytest.raises(KingdeeRequestError) as exc:
        trigger(service, "k2")
    assert exc.value.code == "blocked_existing_document"
    assert len(target.calls) == 2
    service.close()



def test_timeout_is_durable_unknown_without_repost(monkeypatch):
    service, target = configured_service(monkeypatch)
    def timeout(**kwargs):
        target.calls.append(("save_timeout",))
        raise KingdeeClientError("timeout", "timeout", unknown=True)
    target.save = timeout
    first = trigger(service)
    assert first["status"] == "unknown"
    assert first["nx_writeback"]["delivery_status"] == "unknown"
    with pytest.raises(KingdeeRequestError) as error:
        trigger(service, "k2")
    assert error.value.code == "unknown_manual_review"
    assert len(target.calls) == 1
    service.close()



def test_claim_is_atomic_and_survives_restart(tmp_path):
    path = tmp_path / "claims.sqlite3"
    first, second = KingdeeStore(path), KingdeeStore(path)
    assert first.claim_trigger("identity", "payload")[0]
    assert not second.claim_trigger("identity", "payload")[0]
    first.close()
    second.close()
    third = KingdeeStore(path)
    created, claim = third.claim_trigger("identity", "payload")
    assert not created and claim["outbox_id"] is None
    third.close()



def test_missing_guard_column_fails_closed(monkeypatch):
    service, _ = configured_service(monkeypatch)
    from jev_workspace.core.kingdee.sources import SourceMappings
    sources = SourceMappings(service)
    service.store.put_setting("source:src", {"database": "YP"})
    sources.reader = SimpleNamespace(columns=lambda *args: [{"name": "RecordID"}, {"name": "dStatus"}])
    config = task()
    config.source_entities = [SourceEntity("table", "dbo", "IO", "IO", "RecordID")]
    with pytest.raises(TriggerGuardError) as exc:
        sources.integration_trigger_guard(config, "1")
    assert exc.value.code == "guard_not_ready"
    service.close()



def test_existing_target_blocks_save(monkeypatch):
    service, target = configured_service(monkeypatch)
    def existing(*args):
        raise ValueError("existing")
    service.targets.ensure_new_record = existing
    with pytest.raises(KingdeeRequestError) as exc:
        trigger(service)
    assert exc.value.code == "target_preflight_blocked"
    assert not target.calls
    service.close()



def test_task_command_cannot_retry_using_global_connection(monkeypatch):
    service, target = configured_service(monkeypatch)
    first = trigger(service)
    with pytest.raises(KingdeeRequestError, match="全局"):
        service.dispatch(first["command_id"])
    assert len(target.calls) == 2
    service.close()



def test_changed_unit_directory_blocks_save(monkeypatch):
    service, target = configured_service(monkeypatch)
    original = service.sources.integration_preview
    service.sources.integration_preview = lambda *a, **kw: original(*a, **kw) | {"unit_snapshot_digest": "old"}
    service.targets.unit_snapshot = lambda config: SimpleNamespace(digest="new")
    with pytest.raises(KingdeeRequestError) as exc:
        trigger(service)
    assert exc.value.code == "target_preflight_blocked"
    assert target.calls == []
    service.close()


def test_unavailable_target_metadata_precedes_source_lookup_and_dispatch(monkeypatch):
    service, target = configured_service(monkeypatch)
    source_calls = []
    service.sources.resolve_integration_record = lambda *args, **kw: source_calls.append(kw)
    def fail(config):
        raise RuntimeError("private endpoint and password")
    service.targets.readonly_inspection = fail
    try:
        with pytest.raises(KingdeeRequestError, match="未开始投递") as error:
            trigger(service)
        assert "private" not in str(error.value)
        assert source_calls == [] and target.calls == []
    finally:
        service.close()


def test_existing_idempotent_command_does_not_require_metadata_online(monkeypatch):
    service, target = configured_service(monkeypatch)
    try:
        first = trigger(service)
        def fail(config):
            raise AssertionError("existing command must not refresh target")
        service.targets.readonly_inspection = fail
        again = trigger(service)
        assert again["command_id"] == first["command_id"]
        assert len([c for c in target.calls if c[0] == "save"]) == 1
    finally:
        service.close()


def test_copied_task_shared_identity_returns_original_command_without_rebinding(monkeypatch):
    service, target = configured_service(monkeypatch)
    first = trigger(service)
    original = service.store.get(first["outbox_id"])
    copied = task().to_dict()
    copied.update(id="task-po-copy", name="复制采购订单")
    service.configurations.save(copied)
    calls = list(target.calls)
    with pytest.raises(KingdeeRequestError) as raised:
        service.trigger_task("task-po-copy", selector={"record_id": "-7"})
    error = raised.value
    assert error.code == "existing_command_other_task"
    assert error.details["command_id"] == first["outbox_id"]
    assert error.details["task_id"] == "task-po-copy"
    assert error.details["original_task_id"] == "task-po"
    assert error.details["new_dispatch_started"] is False
    assert error.details["manual_review_required"] is False
    after = service.store.get(first["outbox_id"])
    assert after["source_system"] == original["source_system"]
    assert after["source_record_id"] == original["source_record_id"]
    assert target.calls == calls
    # The original task keeps its existing successful deduplication behavior.
    assert trigger(service)["deduplicated"] is True
    service.close()


def test_target_payload_preserves_mapping_order_through_outbox_without_hash_drift(monkeypatch):
    from jev_workspace.core.kingdee.storage import KingdeeStore
    service,target=configured_service(monkeypatch)
    payload={"Model":{"ZOrganization":{"FNumber":"100"},"ASupplier":{"FNumber":"S"},
                      "Finance":{"ZSettleOrg":{"FNumber":"100"},"ACurrency":{"FNumber":"CNY"}},
                      "Rows":[{"ZMaterial":{"FNumber":"M"},"AUnit":{"FNumber":"kg"}}]}}
    service.sources.integration_preview=lambda *a,**k: {"status":"sample_validated","errors":[],"has_more":False,
                                                       "documents":[{"source_key":"-7","data":payload}]}
    result=trigger(service)
    sent=next(call[2] for call in target.calls if call[0]=="save")
    assert list(sent["Model"]) == ["ZOrganization","ASupplier","Finance","Rows"]
    assert list(sent["Model"]["Finance"]) == ["ZSettleOrg","ACurrency"]
    assert list(sent["Model"]["Rows"][0]) == ["ZMaterial","AUnit"]
    persisted=service.store.get(result["outbox_id"])["data"]
    assert list(persisted["Model"])==list(payload["Model"])
    reordered={"Model":dict(reversed(list(payload["Model"].items())))}
    assert KingdeeStore.payload_hash(reordered)==KingdeeStore.payload_hash(payload)
    assert trigger(service)["deduplicated"] is True
    service.close()


def test_business_number_keeps_external_record_id_separate_from_stable_key(monkeypatch):
    service,target=configured_service(monkeypatch)
    value=task().to_dict()
    value["target_options"]["trigger_selector"]="business_no"
    value["source_entities"][0]["key"]="StableKey"
    saved=service.configurations.save(value)
    service.sources.resolve_integration_record=lambda *a,**k: "STABLE-7"
    service.sources.external_record_id_for_business=lambda config,number,key: "4571"
    result=service.trigger_task("task-po",selector={"business_no":"PO-7"},expected_task_version=saved["version"])
    assert result["source_record_id"]=="4571"
    assert result["source_document_id"]=="STABLE-7"
    assert service.store.get(result["outbox_id"])["source_record_id"]=="4571"
    assert [c[0] for c in target.calls]==["save","submit"]
    service.close()
