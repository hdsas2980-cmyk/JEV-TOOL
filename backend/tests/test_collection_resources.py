"""Web collection resources must not leak secrets or mutate legacy deployment."""
import pytest

from jev_workspace.collection.resources import Resources
from jev_workspace.core.kingdee.storage import KingdeeStore


@pytest.fixture
def repository(tmp_path):
    store = KingdeeStore(tmp_path / "sqlite.db")
    try:
        yield Resources(store)
    finally:
        store.close()


def test_secrets_protected_and_never_returned(repository):
    app = {"name": "办公应用", "app_key": "app-1", "app_secret": "Secret-123!"}
    result = repository.save_resource(0, "applications", "office", app)
    assert result["item"]["secret_configured"]
    assert "Secret-123!" not in str(repository.read())
    assert "protected_secret" not in str(repository.list())
    assert "app_secret" not in result["item"]
    repository.save_resource(1, "applications", "office", {"name": "重命名", "app_key": "app-1"})
    assert repository.list()["applications"][0]["secret_configured"]
    with pytest.raises(ValueError, match="身份"):
        repository.save_resource(2, "applications", "office", {"name": "另一应用", "app_key": "app-2"})


def test_password_spaces_are_not_silently_trimmed(repository):
    from jev_workspace.core.kingdee.source_reader import protect_secret
    repository.save_resource(0, "applications", "app", {"name": "应用", "app_key": "key", "app_secret": " secret "})
    assert protect_secret(repository.read()["applications"]["app"]["protected_secret"], decrypt=True) == " secret "


def test_sqlite_save_test_preview_do_not_create_or_switch_target(repository, tmp_path):
    repository.save_resource(0, "targets", "local", {"name": "本地采集库", "engine": "sqlite"})
    sink = repository.target_store(tmp_path, "local")
    assert sink.test()["connected"]
    preview = repository.ddl_preview(tmp_path, "local")
    assert "DingDingAttendanceRecordTable" in preview["table_sql"]
    assert not (tmp_path / "JEV_SC.db").exists()
    assert not (tmp_path / "jev.env").exists()
    assert not preview["initialized"]


def test_referenced_target_cannot_be_deleted(repository):
    repository.save_resource(0, "targets", "local", {"name": "本地", "engine": "sqlite"})
    repository.save(1, {"name": "采集", "source": {"kind": "dingtalk.attendance", "application_ref": "app"},
                       "sink": {"connection_ref": "local", "table": "DingDingAttendanceRecordTable"}})
    with pytest.raises(ValueError, match="引用"):
        repository.delete_resource(2, "targets", "local")
    assert repository.read()["revision"] == 2


def test_resources_api_and_initialization_gate(admin):
    body = {"expected_revision": 0, "definition": {"name": "本地库", "engine": "sqlite"}}
    result = admin.put("/v1/collection/targets/item?identifier=local", json=body)
    assert result.status_code == 200, result.text
    assert admin.get("/v1/collection/resources").json()["revision"] == 1
    assert admin.get("/v1/collection/targets/ddl?identifier=local").status_code == 200
    assert admin.post("/v1/collection/targets/test?identifier=local").json()["connected"]
    assert admin.post("/v1/collection/targets/initialize?identifier=local", json={"expected_revision": 1}).status_code == 422
    assert admin.post("/v1/collection/targets/initialize?identifier=local", json={"expected_revision": 1, "confirm": True}).status_code == 200
    assert admin.request("DELETE", "/v1/collection/resources/item?kind=targets&identifier=local", json={"expected_revision": 1}).status_code == 200


def test_resource_validation_does_not_echo_secret(admin):
    response = admin.put("/v1/collection/applications/item?identifier=app", json={"expected_revision": 0,
        "definition": {"name": "x", "app_key": "key", "app_secret": "SENSITIVE", "base_url": "http://invalid"}})
    assert response.status_code == 422
    assert "SENSITIVE" not in response.text


def test_unpublished_external_profile_can_be_changed_to_sqlite_without_retaining_password(repository):
    repository.save_resource(0, "targets", "target", {"name": "external", "engine": "mysql", "host": "db.invalid", "username": "test", "password": "synthetic"})
    result = repository.save_resource(1, "targets", "target", {"name": "local", "engine": "sqlite"})
    assert result["item"]["secret_configured"] is False
    assert repository.read()["targets"]["target"]["protected_secret"] == ""
