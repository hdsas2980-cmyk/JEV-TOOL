import json
from types import SimpleNamespace

import pytest

from jev_workspace.core.api.integration_trigger import _external_writeback_payload
from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    FieldMapping,
    IntegrationConfig,
    SourceEntity,
)
from jev_workspace.core.integrations.kingdee.client import KingdeeOperationResult
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.persistence import utc_now
from jev_workspace.core.services.kingdee import KingdeeRequestError, KingdeeService


def outbox_values(**changes):
    now = utc_now()
    values = {
        "outbox_id": "kdx-record-identity",
        "dedupe_key": "sha256:test-record-identity",
        "request_id": "nxreq-test",
        "source_system": "nx-task:unit-group",
        "document_type": "unit_group",
        "form_id": "BD_UNITGROUP",
        "source_document_id": "UG001",
        "source_record_id": "4571",
        "source_document_no": "UG001",
        "source_version": "source-v1",
        "mapping_version": "15",
        "payload_json": json.dumps({"Model": {"FNumber": "UG001"}}),
        "payload_sha256": "payload-hash",
        "status": "audited",
        "workflow_target": "audit",
        "attempt_count": 1,
        "next_retry_at": None,
        "kingdee_fid": "1066645",
        "kingdee_bill_no": "UG001",
        "kingdee_save_status": "success",
        "kingdee_submit_status": "success",
        "kingdee_audit_status": "success",
        "kingdee_push_status": None,
        "kingdee_source_fid": None,
        "kingdee_source_entry_id": None,
        "kingdee_downstream_status": "not_queried",
        "kingdee_voucher_status": "manual_kingdee",
        "response_json": "{}",
        "error_code": None,
        "error_message": None,
        "created_at": now,
        "updated_at": now,
        "finished_at": now,
    }
    values.update(changes)
    return values


def test_task_record_history_uses_original_nx_record_id_not_stable_source_key():
    store = KingdeeStore(":memory:")
    try:
        store.create(outbox_values())
        assert (
            store.task_record_history("unit-group", "4571")[0]["source_document_id"]
            == "UG001"
        )
        assert store.task_record_history("unit-group", "UG001") == []
    finally:
        store.close()


def test_legacy_history_falls_back_to_source_document_id_until_backfilled():
    store = KingdeeStore(":memory:")
    try:
        store.create(outbox_values(source_record_id=None))
        assert store.task_record_history("unit-group", "UG001")
        bound = store.bind_source_record_id(
            "kdx-record-identity", "nx-task:unit-group", "4571"
        )
        assert bound["source_record_id"] == "4571"
        assert store.task_record_history("unit-group", "4571")
        assert store.task_record_history("unit-group", "UG001") == []
    finally:
        store.close()


def test_only_stale_request_without_document_claim_can_be_reclaimed():
    store = KingdeeStore(":memory:")
    try:
        store.claim_trigger("request:stale", "request-hash")
        store._connection.execute(
            "UPDATE integration_trigger_claims SET created_at=? WHERE identity_key=?",
            ("2026-01-01T00:00:00+00:00", "request:stale"),
        )
        store._connection.commit()
        assert store.reclaim_abandoned_request_claim(
            "request:stale",
            "request-hash",
            "document:missing",
            created_before="2026-01-01T00:01:00+00:00",
        )

        store.claim_trigger("request:protected", "request-hash")
        store.claim_trigger("document:reserved", "payload-hash")
        store._connection.execute(
            "UPDATE integration_trigger_claims SET created_at=? WHERE identity_key=?",
            ("2026-01-01T00:00:00+00:00", "request:protected"),
        )
        store._connection.commit()
        assert not store.reclaim_abandoned_request_claim(
            "request:protected",
            "request-hash",
            "document:reserved",
            created_before="2026-01-01T00:01:00+00:00",
        )

        store.claim_trigger("document:bound", "payload-hash")
        store.bind_trigger_claim("document:bound", "outbox-1")
        store.claim_trigger("request:bound", "request-hash")
        store._connection.execute(
            "UPDATE integration_trigger_claims SET created_at=? WHERE identity_key=?",
            ("2026-01-01T00:00:00+00:00", "request:bound"),
        )
        store._connection.commit()
        assert store.reclaim_abandoned_request_claim(
            "request:bound",
            "request-hash",
            "document:bound",
            created_before="2026-01-01T00:01:00+00:00",
        )
    finally:
        store.close()


def test_external_writeback_is_compact_and_preserves_nx_keys():
    payload = _external_writeback_payload({
        **outbox_values(), "command_id": "kdx-record-identity",
        "trigger_task_id": "unit-group", "kingdee_query_status": "not_queried",
        "kingdee_status_verified": False,
    })
    assert payload["contract_version"] == 2
    assert payload["record_id"] == "4571"
    assert payload["command_id"] == "kdx-record-identity"
    assert payload["target_type"] == "unit_group"
    assert payload["target_form_id"] == "BD_UNITGROUP"
    assert payload["delivery_status"] == "audited"
    assert payload["kingdee_fid"] == "1066645"
    assert "kingdee_document_status" not in payload
    assert payload["kingdee_status_verified"] is False
    assert "source_record_id" not in payload and "source_document_id" not in payload
    assert "responseJson" not in payload
    assert "kingdee_save_status" not in payload


def test_trigger_persists_original_record_id_when_stable_key_differs(monkeypatch):
    service = KingdeeService.in_memory()
    config = IntegrationConfig(
        id="task-stable-key",
        name="稳定键与RecordID分离",
        target_system="kingdee",
        target_type="purchase_order",
        source_id="source",
        source_database="YP",
        target_account="account",
        target_profile_id="target",
        source_entities=[
            SourceEntity("table", "dbo", "HEADER", "HEADER", "BusinessKey")
        ],
        mappings=[
            FieldMapping(
                "Model.FBillNo",
                ExpressionNode("constant", "PO-UG001"),
                "text",
                True,
                "header",
            )
        ],
        target_actions=["Save", "Submit"],
        enabled=True,
        status="enabled",
        target_options={
            "route_review": {"form_id": "PUR_PurchaseOrder"},
            "trigger_selector": "record_id",
        },
    )
    service.configurations.save(config.to_dict())

    class Source:
        @staticmethod
        def resolve_integration_record(_config, *, record_id=None, business_no=None):
            assert record_id == "4571" and business_no is None
            return "UG001"

        @staticmethod
        def integration_trigger_guard(_config, record_key, **kwargs):
            assert record_key == "UG001"
            return {}

        @staticmethod
        def integration_trigger_identity(_config):
            return {"database": "YP", "table": "HEADER"}

        @staticmethod
        def integration_preview(_config, **kwargs):
            assert kwargs["record_key"] == "UG001"
            return {
                "status": "sample_validated",
                "errors": [],
                "has_more": False,
                "documents": [{"data": {"Model": {"FBillNo": "PO-UG001"}}}],
            }

    class Client:
        configured = True

        @staticmethod
        def save(*, form_id, data):
            return KingdeeOperationResult(
                "save", True, "9001", "PO-UG001", {"ok": True}
            )

        @staticmethod
        def submit(*, form_id, fid, bill_no=None):
            return KingdeeOperationResult("submit", True, fid, bill_no, {"ok": True})

    service.sources = Source()
    service.targets = SimpleNamespace(
        readonly_inspection=lambda config: (SimpleNamespace(business_info=lambda form: {
            "Id": form, "Entrys": [{"Key": "Head", "EntityType": "HeadEntity", "Fields": [{"Key": "FBillNo"}, {"Key": "FNumber"}]}]
        }), "isolated-target"),
        dispatch_client=lambda _config: Client(),
        ensure_new_record=lambda *_args: None,
        command_binding=lambda _config: {
            "profile_id": "target",
            "system": "kingdee",
            "base_url": "http://test.invalid/K3Cloud",
            "account_id": "account",
        },
    )
    try:
        result = service.trigger_task(
            config.id,
            request_id="request-4571",
            idempotency_key="idempotency-4571",
            expected_task_version=1,
            selector={"record_id": "4571"},
        )
        stored = service.store.get(result["outbox_id"])
        assert result["source_record_id"] == "4571"
        assert result["source_document_id"] == "UG001"
        assert stored["source_record_id"] == "4571"
        assert stored["source_document_id"] == "UG001"
        assert service.query_command_by_task_record(config.id, "4571") is not None
        assert service.query_command_by_task_record(config.id, "UG001") is None
    finally:
        service.close()


def test_preflight_rejection_releases_unbound_claims_for_retry(monkeypatch):
    service = KingdeeService.in_memory()
    config = IntegrationConfig(
        id="task-retry-before-write",
        name="写入前失败可重试",
        target_system="kingdee",
        target_type="unit_group",
        source_id="source",
        source_database="YP",
        target_account="account",
        target_profile_id="target",
        source_entities=[
            SourceEntity("table", "dbo", "UNITGROUP", "UNITGROUP", "uGroupID")
        ],
        mappings=[
            FieldMapping(
                "Model.FNumber",
                ExpressionNode("constant", "UG-RETRY"),
                "text",
                True,
                "header",
            )
        ],
        target_actions=["Save"],
        enabled=True,
        status="enabled",
        target_options={
            "route_review": {"form_id": "BD_UNITGROUP"},
            "trigger_selector": "record_id",
        },
    )
    service.configurations.save(config.to_dict())

    class Source:
        @staticmethod
        def resolve_integration_record(_config, *, record_id=None, business_no=None):
            assert record_id == "5145" and business_no is None
            return "UG-RETRY"

        @staticmethod
        def integration_trigger_guard(_config, record_key, **kwargs):
            assert record_key == "UG-RETRY"
            return {}

        @staticmethod
        def integration_trigger_identity(_config):
            return {"database": "YP", "table": "UNITGROUP"}

        @staticmethod
        def integration_preview(_config, **kwargs):
            return {
                "status": "sample_validated",
                "errors": [],
                "has_more": False,
                "documents": [{"data": {"Model": {"FNumber": "UG-RETRY"}}}],
            }

    class Targets:
        readonly_inspection = staticmethod(lambda config: (SimpleNamespace(business_info=lambda form: {
            "Id": form, "Entrys": [{"Key": "Head", "EntityType": "HeadEntity", "Fields": [{"Key": "FBillNo"}, {"Key": "FNumber"}]}]
        }), "isolated-target"))

        @staticmethod
        def dispatch_client(_config):
            return SimpleNamespace(configured=True)

        @staticmethod
        def command_binding(_config):
            return {
                "profile_id": "target",
                "system": "kingdee",
                "base_url": "http://test.invalid/K3Cloud",
                "account_id": "account",
            }

        @staticmethod
        def ensure_new_record(*_args):
            raise ValueError("target lookup failed before write")

    service.sources = Source()
    service.targets = Targets()
    try:
        for _attempt in range(2):
            with pytest.raises(KingdeeRequestError) as error:
                service.trigger_task(config.id, selector={"record_id": "5145"})
            assert error.value.code == "target_preflight_blocked"
        assert (
            service.store._connection.execute(
                "SELECT COUNT(*) FROM integration_trigger_claims"
            ).fetchone()[0]
            == 0
        )
        assert (
            service.store._connection.execute(
                "SELECT COUNT(*) FROM kingdee_outbox"
            ).fetchone()[0]
            == 0
        )
    finally:
        service.close()


def test_deleted_target_allows_same_source_identity_to_be_recreated(monkeypatch):
    service = KingdeeService.in_memory()
    config = IntegrationConfig(
        id="task-recreate-after-target-delete",
        name="目标删除后允许重建",
        target_system="kingdee",
        target_type="unit_group",
        source_id="source",
        source_database="YP",
        target_account="account",
        target_profile_id="target",
        source_entities=[
            SourceEntity("table", "dbo", "UNITGROUP", "UNITGROUP", "uGroupID")
        ],
        mappings=[
            FieldMapping(
                "Model.FNumber",
                ExpressionNode("constant", "UG-RECREATE"),
                "text",
                True,
                "header",
            )
        ],
        target_actions=["Save"],
        enabled=True,
        status="enabled",
        target_options={
            "route_review": {"form_id": "BD_UNITGROUP"},
            "trigger_selector": "record_id",
        },
    )
    service.configurations.save(config.to_dict())

    class Source:
        revision = 0

        @staticmethod
        def resolve_integration_record(_config, *, record_id=None, business_no=None):
            assert record_id == "5145" and business_no is None
            return "UG-RECREATE"

        @staticmethod
        def integration_trigger_guard(_config, record_key, **kwargs):
            assert record_key == "UG-RECREATE"
            return {"revision": Source.revision}

        @staticmethod
        def integration_trigger_identity(_config):
            return {"database": "YP", "table": "UNITGROUP"}

        @staticmethod
        def integration_preview(_config, **kwargs):
            return {
                "status": "sample_validated",
                "errors": [],
                "has_more": False,
                "documents": [
                    {
                        "data": {
                            "Model": {
                                "FNumber": "UG-RECREATE",
                                "FDescription": f"revision-{Source.revision}",
                            }
                        }
                    }
                ],
            }

    class Client:
        configured = True
        count = 0

        @staticmethod
        def save(*, form_id, data):
            Client.count += 1
            return KingdeeOperationResult(
                "save", True, str(9000 + Client.count), "UG-RECREATE", {"ok": True}
            )

    class Targets:
        readonly_inspection = staticmethod(lambda config: (SimpleNamespace(business_info=lambda form: {
            "Id": form, "Entrys": [{"Key": "Head", "EntityType": "HeadEntity", "Fields": [{"Key": "FBillNo"}, {"Key": "FNumber"}]}]
        }), "isolated-target"))

        @staticmethod
        def dispatch_client(_config):
            return Client()

        @staticmethod
        def command_binding(_config):
            return {
                "profile_id": "target",
                "system": "kingdee",
                "base_url": "http://test.invalid/K3Cloud",
                "account_id": "account",
            }

        @staticmethod
        def command_document_status(binding, form_id, fid, document_type, original_data=None):
            return {
                "kingdee_query_status": "not_found",
                "kingdee_status_verified": False,
                "kingdee_document_exists": False,
            }

        @staticmethod
        def ensure_new_record(*_args):
            return None

    service.sources = Source()
    service.targets = Targets()
    try:
        first = service.trigger_task(config.id, selector={"record_id": "5145"})
        Source.revision = 1
        second = service.trigger_task(config.id, selector={"record_id": "5145"})
        assert first["outbox_id"] != second["outbox_id"]
        assert Client.count == 2
        assert service.store.stats()["total"] == 2
    finally:
        service.close()


def test_apifox_writeback_schema_inlines_entry_identity_for_response_validation():
    from pathlib import Path

    spec_path = Path(__file__).parents[2] / "docs" / "integration-nx-apifox.openapi.json"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    result = spec["components"]["schemas"]["IntegrationExecutionResult"]
    item = result["properties"]["kingdee_entry_ids"]["items"]

    assert "$ref" not in item
    assert item["type"] == "object"
    assert item["required"] == ["entry_id", "index"]
    assert item["properties"]["entry_id"]["type"] == "string"
    assert item["properties"]["index"]["minimum"] == 0


def test_external_writeback_returns_target_business_rejection():
    payload = _external_writeback_payload(outbox_values(
        status="failed", kingdee_save_status="failed",
        error_code="kingdee_save_failed", error_message="采购单位不能为空"))
    assert payload["failed_operation"] == "save"
    assert payload["error_message"] == "采购单位不能为空"
    private = _external_writeback_payload(outbox_values(
        status="failed", kingdee_save_status="failed", error_code="kingdee_auth_failed",
        error_message="credential detail"))
    assert "credential detail" not in private["error_message"]
