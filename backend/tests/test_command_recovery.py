from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_delivery_trigger_regression import configured_service

from jev_workspace.core.integrations.command_recovery import (
    release_command,
    review_command,
)
from jev_workspace.core.integrations.targets import TargetProfiles, reference_binding
from jev_workspace.core.services.kingdee import KingdeeRequestError


@pytest.fixture
def delivered(monkeypatch):
    service, target = configured_service(monkeypatch)
    result = service.trigger_task("task-po", selector={"record_id": "-7"})
    try:
        yield service, target, result["command_id"]
    finally:
        service.close()


def absent(service):
    service.targets.command_document_status = lambda *args: {
        "kingdee_query_status": "not_found", "kingdee_document_exists": False,
        "kingdee_status_verified": False,
    }


def unknown(service):
    def fail(*args):
        raise RuntimeError("secret target details")
    service.targets.command_document_status = fail


def request(review, mode="verified_absent"):
    return {"review_token": review["review_token"], "mode": mode,
            "reason": "已在原账套删除旧对象，重新按发布映射处理。",
            "confirmation_command_id": review["command_id"], "confirmed_absent": True}


def test_confirmed_absence_releases_only_one_command_and_preserves_history(delivered):
    service, target, command = delivered
    other = deepcopy(service.store.get(command))
    service.store.claim_trigger("other-identity", "other-payload")
    service.store.bind_trigger_claim("other-identity", "different-command")
    service.store.put_trigger_key("other-request", "hash", "different-command")
    config = service.configurations.get("task-po")
    before = service.store.get(command)
    absent(service)
    review = review_command(service, "task-po", command)
    assert review["can_release_verified"] and not review["can_release_manual"]
    assert review["claim_count"] == 2 and review["request_key_count"] == 1
    assert "data" not in review and "payload_json" not in review
    receipt = release_command(service, "task-po", command, **request(review))
    assert receipt["released"] and not receipt["new_dispatch_started"]
    assert len(target.calls) == 2
    after = service.store.get(command)
    assert {k: v for k, v in before.items() if k != "dedupe_key"} == {k: v for k, v in after.items() if k != "dedupe_key"}
    assert service.store.get_trigger_key("other-request")["outbox_id"] == "different-command"
    assert service.configurations.get("task-po") == config
    state = service.store.command_recovery_state(command)
    assert state["claim_count"] == state["request_key_count"] == 0
    audit = service.store.integration_test_evidence("task-po")
    assert len(audit) == 1 and audit[0]["command_id"] == command
    assert audit[0]["snapshot"]["mode"] == "verified_absent"
    repeat = release_command(service, "task-po", command, **request(review))
    assert repeat["already_released"] and len(service.store.integration_test_evidence("task-po")) == 1
    assert review_command(service, "task-po", command)["released"]
    with pytest.raises(KingdeeRequestError, match="退役"):
        service.dispatch(command, client=target)
    new = service.trigger_task("task-po", selector={"record_id": "-7"})
    assert new["command_id"] != command and service.store.stats()["total"] == 2
    assert service.store.get(command)["data"] == other["data"]


def test_manual_release_requires_unknown_and_explicit_confirmation(delivered):
    service, _, command = delivered
    unknown(service)
    review = review_command(service, "task-po", command)
    assert review["can_release_manual"] and not review["can_release_verified"]
    assert review["query_error_code"] == "target_status_query_failed"
    assert "secret" not in str(review)
    with pytest.raises(KingdeeRequestError, match="未能证明"):
        release_command(service, "task-po", command, **request(review))
    for override in ({"confirmed_absent": False}, {"confirmation_command_id": "wrong"}, {"reason": "   "}):
        with pytest.raises(KingdeeRequestError):
            release_command(service, "task-po", command, **{**request(review, "manual"), **override})
    released = release_command(service, "task-po", command, **request(review, "manual"))
    assert released["mode"] == "manual"
    assert service.store.integration_test_evidence("task-po")[0]["status"] == "open"


def test_pending_identity_and_missing_binding_can_be_manually_reconciled(delivered):
    service, _, command = delivered
    service.store.update(command, kingdee_fid=None, status="unknown")
    review = review_command(service, "task-po", command)
    assert review["query_status"] == "pending_identity" and review["can_release_manual"]
    assert release_command(service, "task-po", command, **request(review, "manual"))["released"]


@pytest.mark.parametrize("status", ["pending", "queued", "sending"])
def test_inflight_or_queued_command_never_released(delivered, status):
    service, _, command = delivered
    service.store.update(command, status=status)
    absent(service)
    review = review_command(service, "task-po", command)
    assert not review["can_release_manual"] and not review["can_release_verified"]
    for mode in ("manual", "verified_absent"):
        with pytest.raises(KingdeeRequestError, match="排队或执行"):
            release_command(service, "task-po", command, **request(review, mode))
    assert service.store.command_recovery_state(command)["claim_count"] == 2


def test_live_target_presence_cannot_be_overridden(delivered):
    service, _, command = delivered
    review = review_command(service, "task-po", command)
    assert not review["can_release_manual"] and not review["can_release_verified"]
    for mode in ("manual", "verified_absent"):
        with pytest.raises(KingdeeRequestError) as error:
            release_command(service, "task-po", command, **request(review, mode))
        assert error.value.code == "blocked_existing_document"


def test_release_rechecks_live_target_even_if_previous_review_said_absent(delivered):
    service, _, command = delivered
    original = service.targets.command_document_status
    absent(service)
    review = review_command(service, "task-po", command)
    service.targets.command_document_status = original
    with pytest.raises(KingdeeRequestError, match="仍存在"):
        release_command(service, "task-po", command, **request(review))
    assert not service.store.command_recovery_state(command)["release"]


def test_stale_review_and_cross_task_ids_fail_closed(delivered):
    service, _, command = delivered
    absent(service)
    review = review_command(service, "task-po", command)
    service.store.update(command, attempt_count=10)
    with pytest.raises(KingdeeRequestError, match="过期"):
        release_command(service, "task-po", command, **request(review))
    for operation in (lambda: review_command(service, "other-task", command),
                      lambda: release_command(service, "other-task", command, **request(review))):
        with pytest.raises(KingdeeRequestError) as error:
            operation()
        assert error.value.code == "integration_command_not_found"


def test_audit_failure_rolls_back_key_release(delivered, monkeypatch):
    service, _, command = delivered
    absent(service)
    review = review_command(service, "task-po", command)
    original = service.store.dml.insert_evidence
    monkeypatch.setattr(service.store.dml, "insert_evidence", lambda *args: (_ for _ in ()).throw(RuntimeError("audit failed")))
    with pytest.raises(RuntimeError, match="audit failed"):
        release_command(service, "task-po", command, **request(review))
    assert service.store.command_recovery_state(command)["claim_count"] == 2
    assert not service.store.get(command)["dedupe_key"].startswith("retired:")
    assert not service.store.integration_test_evidence("task-po")
    monkeypatch.setattr(service.store.dml, "insert_evidence", original)
    assert release_command(service, "task-po", command, **request(review))["released"]


def test_parallel_release_is_idempotent_and_does_not_dispatch(delivered):
    service, target, command = delivered
    absent(service)
    review = review_command(service, "task-po", command)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: release_command(service, "task-po", command, **request(review)), range(4)))
    assert sum(not r["already_released"] for r in results) == 1
    assert len(service.store.integration_test_evidence("task-po")) == 1
    assert len(target.calls) == 2


def test_manual_release_does_not_bypass_normal_preflight(delivered):
    service, target, command = delivered
    unknown(service)
    review = review_command(service, "task-po", command)
    release_command(service, "task-po", command, **request(review, "manual"))
    service.targets.ensure_new_record = lambda *args: (_ for _ in ()).throw(ValueError("目标编码已存在"))
    with pytest.raises(KingdeeRequestError) as error:
        service.trigger_task("task-po", selector={"record_id": "-7"})
    assert error.value.code == "target_preflight_blocked" and len(target.calls) == 2


def test_unknown_trigger_error_contains_command_and_action(delivered):
    service, _, command = delivered
    unknown(service)
    with pytest.raises(KingdeeRequestError) as error:
        service.trigger_task("task-po", selector={"record_id": "-7"})
    assert error.value.code == "unknown_manual_review"
    assert error.value.details["command_id"] == command
    assert error.value.details["source_record_id"] == "-7"
    assert error.value.details["recovery_path"].endswith(command + "/review")


def test_automatic_reconciliation_audits_and_releases_all_old_keys(delivered):
    service, _, command = delivered
    service.store.put_trigger_key("additional-key", "hash", command)
    service.store.claim_trigger("additional-claim", "hash")
    service.store.bind_trigger_claim("additional-claim", command)
    absent(service)
    result = service.trigger_task("task-po", selector={"record_id": "-7"})
    assert result["command_id"] != command
    assert service.store.get_trigger_key("additional-key") is None
    state = service.store.command_recovery_state(command)
    assert state["claim_count"] == state["request_key_count"] == 0
    assert state["release"]["mode"] == "automatic_verified_absent"


@pytest.mark.parametrize("rows, exists", [([], False), ([{"FID": 9001, "FNUMBER": "G01"}], True),
                                          ([{"FID": 9002, "FNUMBER": "G01"}], False)])
def test_group_history_queries_directory_not_material_document(delivered, monkeypatch, rows, exists):
    service, _, _ = delivered
    profile = {"id": "target", "system": "kingdee", "base_url": "http://test.invalid/K3Cloud", "account_id": "acct"}
    profiles = TargetProfiles(service.store)
    monkeypatch.setattr(profiles, "_get", lambda _: profile)
    inspection = SimpleNamespace(group_records=lambda form, field: rows,
        document_status=lambda *args: (_ for _ in ()).throw(AssertionError("must not query material document")))
    monkeypatch.setattr(profiles, "readonly_inspection", lambda _: (inspection, {}))
    result = profiles.command_document_status(reference_binding(profile), "BD_MATERIAL", "9001", "material_group", {"GroupFieldKey": "FCustomGrouping"})
    assert result["kingdee_document_exists"] is exists
    assert result["kingdee_status_verified"] is False
    assert "target_data_json" not in result
    with pytest.raises(ValueError, match="改变"):
        profiles.command_document_status({**reference_binding(profile), "account_id": "other"}, "BD_MATERIAL", "9001", "material_group", {"GroupFieldKey": "FCustomGrouping"})


def test_group_catalog_failure_remains_unknown(delivered, monkeypatch):
    service, _, command = delivered
    profile = {"id": "target", "system": "kingdee", "base_url": "http://test.invalid/K3Cloud", "account_id": "acct"}
    profiles = TargetProfiles(service.store)
    monkeypatch.setattr(profiles, "_get", lambda _: profile)
    monkeypatch.setattr(profiles, "readonly_inspection", lambda _: (SimpleNamespace(group_records=lambda form, field: [{"FID": 9001}]), {}))
    service.store._connection.execute("UPDATE kingdee_outbox SET document_type='material_group', form_id='BD_MATERIAL' WHERE outbox_id=?", (command,))
    service.store._connection.commit()
    service.targets = profiles
    review = review_command(service, "task-po", command)
    assert review["kingdee_document_exists"] is None and review["can_release_manual"]


def test_review_and_release_api_are_admin_csrf_protected_and_exact_command(admin, client, delivered, monkeypatch):
    service, _, command = delivered
    monkeypatch.setattr(admin.app.state, "kingdee_service", service)
    absent(service)
    base = f"/v1/integration/execution/tasks/task-po/commands/{command}"
    reviewed = admin.get(base + "/review")
    assert reviewed.status_code == 200 and reviewed.headers["cache-control"] == "no-store"
    payload = request(reviewed.json())
    assert admin.post(base + "/release", json={**payload, "ignore_lock": True}).status_code == 422
    assert admin.post(base + "/release", json=payload, headers={"X-JEV-CSRF": "invalid"}).status_code == 403
    result = admin.post(base + "/release", json=payload)
    assert result.status_code == 200 and result.json()["released"]
    assert admin.get(base.replace("task-po", "other-task") + "/review").status_code == 404
    admin.cookies.clear()
    assert client.get(base + "/review").status_code == 401
    assert client.post(base + "/release", json=payload).status_code == 401


def test_legacy_partial_retirement_is_recoverable(delivered):
    service, _, command = delivered
    service.store.retire_reconciled_dedupe(command)
    assert not service.store.integration_execution_records("task-po")[0]["dedupe_retired"]
    absent(service)
    review = review_command(service, "task-po", command)
    assert not review["released"] and review["can_release_verified"]
    result = release_command(service, "task-po", command, **request(review))
    assert result["released_claim_count"] == 2 and result["released_request_key_count"] == 1
    assert review_command(service, "task-po", command)["released"]


def test_recovery_waits_for_inflight_execution_gate(delivered):
    import threading

    service, _, command = delivered
    absent(service)
    review = review_command(service, "task-po", command)
    held, finish, started = threading.Event(), threading.Event(), threading.Event()
    def active_dispatch():
        with service._dispatch_lock.reader():
            held.set()
            assert finish.wait(5)
    def release():
        started.set()
        return release_command(service, "task-po", command, **request(review))
    with ThreadPoolExecutor(2) as pool:
        active = pool.submit(active_dispatch)
        assert held.wait(5)
        pending = pool.submit(release)
        assert started.wait(5) and not pending.done()
        assert service.store.command_recovery_state(command)["claim_count"] == 2
        finish.set()
        active.result(timeout=5)
        assert pending.result(timeout=5)["released"]


def test_real_group_status_adapter_allows_deleted_group_retrigger(monkeypatch):
    service, target = configured_service(monkeypatch)
    try:
        saved = service.configurations.get("task-po")
        saved.update(target_type="material_group", target_actions=["Save"], mappings=[
            {"target":path,"target_type":"text","scope":"header","required":True,
             "expression":{"kind":"constant","value":value}}
            for path,value in [("GroupFieldKey","FMaterialGroup"),("FNumber","G1"),("FName","group")]
        ])
        service.configurations.save(saved)
        service.targets.readonly_inspection = lambda config: (SimpleNamespace(business_info=lambda form: {
            "Id": form, "Entrys": [{"Key": "Head", "EntityType": "HeadEntity", "Fields": [{"Key": "FMaterialGroup", "GroupFieldTableName": "T_GROUP"}]}]
        }), "isolated-group-target")
        service.sources.integration_preview = lambda config, **kw: {
            "status": "sample_validated", "errors": [], "has_more": False,
            "documents": [{"data": {"GroupFieldKey": "FMaterialGroup", "FNumber": "G1", "FName": "group"}}]}
        target.group_save = target.save
        first = service.trigger_task("task-po", selector={"record_id": "-7"})
        profile = {"id": "target", "system": "kingdee", "base_url": "http://test.invalid/K3Cloud", "account_id": "acct"}
        profiles = TargetProfiles(service.store)
        monkeypatch.setattr(profiles, "_get", lambda _: profile)
        monkeypatch.setattr(profiles, "readonly_inspection", lambda _: (SimpleNamespace(group_records=lambda form, field: []), {}))
        service.targets.command_document_status = profiles.command_document_status
        second = service.trigger_task("task-po", selector={"record_id": "-7"})
        assert second["command_id"] != first["command_id"]
        assert len(target.calls) == 2
        assert service.store.command_recovery_state(first["command_id"])["release"]["mode"] == "automatic_verified_absent"
    finally:
        service.close()
