from types import SimpleNamespace

import pytest
from test_delivery_trigger_regression import configured_service

from jev_workspace.core.integrations.command_recovery import review_command
from jev_workspace.core.integrations.targets import TargetProfiles, reference_binding


@pytest.fixture
def delivered(monkeypatch):
    service, target = configured_service(monkeypatch)
    result = service.trigger_task("task-po", selector={"record_id": "-7"})
    yield service, target, result["command_id"]
    service.close()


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
    assert review["kingdee_document_exists"] is None and review["query_status"] == "query_failed"


def test_record_review_is_read_only_exact_and_preserved_after_task_deleted(admin, client, delivered, monkeypatch):
    service, target, command = delivered
    monkeypatch.setattr(admin.app.state, "kingdee_service", service)
    base = f"/v1/integration/tasks/task-po/commands/{command}"
    reviewed = admin.get(base + "/review")
    assert reviewed.status_code == 200 and reviewed.headers["cache-control"] == "no-store"
    assert reviewed.json()["command_id"] == command
    assert reviewed.json()["kingdee_document_exists"] is True
    assert reviewed.json()["new_dispatch_started"] is False
    assert not any(key.startswith("can_release") for key in reviewed.json())
    assert admin.post(base + "/release", json={}).status_code == 404
    assert admin.get(base.replace("task-po", "other-task") + "/review").status_code == 404
    records = "/v1/integration/tasks/task-po/records"
    current = service.configurations.get_draft("task-po")
    assert admin.delete("/v1/integration/tasks/task-po", params={
        "expected_version": current["version"], "expected_revision": current["revision"],
    }).status_code == 200
    item, = admin.get(records).json()["items"]
    assert item["command_id"] == command and "payload_json" not in item
    assert admin.get(base + "/review").status_code == 200
    assert [c[0] for c in target.calls] == ["save", "submit"]
    admin.cookies.clear()
    assert client.get(records).status_code == 401
    assert client.get(base + "/review").status_code == 401
