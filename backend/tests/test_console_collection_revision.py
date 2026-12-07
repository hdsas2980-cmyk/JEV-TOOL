"""Synthetic regressions for desktop ownership, fixed routes and people discovery."""
import json

import pytest
from fastapi import HTTPException

from jev_workspace.collection import dingtalk_people as people
from jev_workspace.collection.api import router
from jev_workspace.collection.resources import Resources
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.desktop_control import dispatch
from jev_workspace.module_settings import migrate_modules, module_view


def test_local_runtime_parameters_same_record_and_revision(tmp_path):
    env = tmp_path / "jev.env"
    env.write_text("JEV_PORT=8766\n", encoding="utf-8")
    store = KingdeeStore(tmp_path / "sqlite.db")
    try:
        migrate_modules(store, env)
        before = env.read_bytes()
        first = dispatch(tmp_path, "module-settings")
        assert first["revision"] == module_view(store)["revision"]
        assert {row["key"] for row in first["items"]} == {"JEV_OCR_WARMUP", "JEV_OCR_THREADS", "JEV_GATEWAY_ENABLED", "JEV_GATEWAY_ALLOW_WRITES", "JEV_UI_NOTIFICATION_POSITION"}
        saved = dispatch(tmp_path, "save-module-settings", {"expected_revision": first["revision"], "values": {"JEV_OCR_WARMUP": "true"}})
        assert saved["restart_required"] and saved["revision"] != first["revision"]
        assert module_view(store)["revision"] == saved["revision"]
        assert env.read_bytes() == before
        with pytest.raises(HTTPException) as error:
            dispatch(tmp_path, "save-module-settings", {"expected_revision": first["revision"], "values": {"JEV_OCR_WARMUP": "false"}})
        assert error.value.status_code == 409
        with pytest.raises(HTTPException):
            dispatch(tmp_path, "save-module-settings", {"expected_revision": saved["revision"], "values": {"JEV_HOST": "0.0.0.0"}})
    finally:
        store.close()


def test_missing_core_is_not_replaced_with_empty_database(tmp_path):
    (tmp_path / "jev.env").write_text("")
    with pytest.raises(ValueError):
        dispatch(tmp_path, "module-settings")
    assert not (tmp_path / "sqlite.db").exists()


def test_collection_routes_have_no_path_parameters():
    assert all("{" not in route.path for route in router.routes)
    from jev_workspace.gateway.actions import CATALOG
    assert all("{" not in item["path"] for item in CATALOG if item["module"] == "collection")


def test_duplicate_selectors_rejected_before_execution(admin):
    response = admin.post("/v1/collection/tasks/run?identifier=a&identifier=b", json={"version": 1})
    assert response.status_code == 422
    assert admin.get("/v1/collection/targets/a/ddl").status_code == 404


@pytest.fixture
def directory(tmp_path, monkeypatch):
    store = KingdeeStore(tmp_path / "sqlite.db")
    resources = Resources(store)
    resources.save_resource(0, "applications", "office", {"name": "test", "app_key": "synthetic-key", "app_secret": "synthetic-secret"})
    calls = []
    responses = {"/gettoken": {"access_token": "synthetic-token", "expires_in": 7200},
        "/topapi/v2/department/listsub": {"errcode": 0, "result": [{"dept_id": 2, "name": "测试部门"}]},
        "/topapi/v2/user/list": {"errcode": 0, "result": {"list": [{"userid": "p1", "name": "测试人员", "mobile": "private-phone", "payload": "private-content"}], "has_more": True, "next_cursor": 50}}}
    def transport(method, path, body, timeout):
        calls.append((path, body))
        response = responses[path]
        if isinstance(response, Exception):
            raise response
        return response
    monkeypatch.setattr(people, "PeopleTransport", lambda: transport)
    yield resources, calls, responses
    store.close()


def discover(directory, **values):
    return people.discover(directory[0], people.PeopleRequest(**({"expected_revision": 1, "application_ref": "office", "confirm": True} | values)))


def test_personnel_minimal_fields_paging_and_no_persistence(directory):
    before = directory[0].read()
    result = discover(directory)
    assert result["items"] == [{"id": "p1", "name": "测试人员"}]
    assert result["next_cursor"] == 50 and result["persisted"] is False
    assert "private" not in json.dumps(result)
    directory[2]["/topapi/v2/user/list"]["result"].update(has_more=False)
    directory[1].clear()
    result = discover(directory, department_id="2", cursor=50)
    assert result["next_cursor"] is None
    assert not any(path.endswith("listsub") for path, _ in directory[1])
    assert directory[0].read() == before


@pytest.mark.parametrize("change", [{"confirm": False}, {"expected_revision": 0}])
def test_people_requires_current_revision_and_explicit_confirmation(directory, change):
    with pytest.raises(ValueError):
        discover(directory, **change)
    assert directory[1] == []


@pytest.mark.parametrize("page", [{}, {"list": [], "has_more": True, "next_cursor": 50}, {"list": [{}]}, {"list": [], "has_more": "false"}])
def test_bad_people_page_has_safe_error(directory, page):
    directory[2]["/topapi/v2/user/list"] = {"result": page}
    with pytest.raises(ValueError, match="通讯录权限") as error:
        discover(directory)
    assert "synthetic" not in str(error.value)


def test_empty_directory_is_not_permission_confirmation(directory):
    directory[2]["/topapi/v2/user/list"] = {"result": {"list": [], "has_more": False}}
    result = discover(directory)
    assert result["items"] == [] and "不代表" in result["message"]


def test_people_api_is_admin_or_object_authorized(admin, client, monkeypatch):
    from jev_workspace.collection import api
    calls = []
    monkeypatch.setattr(api, "discover", lambda resources, body: calls.append(body.application_ref) or {"items": []})
    body = {"expected_revision": 0, "application_ref": "office", "confirm": True}
    assert admin.post("/v1/collection/people/dingtalk", json=body).status_code == 200
    assert calls == ["office"]
    from fastapi.testclient import TestClient
    anonymous = TestClient(admin.app)
    try:
        assert anonymous.post("/v1/collection/people/dingtalk", json=body).status_code == 401
    finally:
        anonymous.close()
    assert calls == ["office"]


def test_desktop_read_does_not_initialize_schema(tmp_path):
    from jev_workspace.db_drivers import sqlite_connect
    (tmp_path / "jev.env").write_text("")
    database = tmp_path / "sqlite.db"
    with sqlite_connect(database) as connection:
        connection.execute("CREATE TABLE unrelated(id INTEGER)")
    with pytest.raises(Exception):
        dispatch(tmp_path, "module-settings")
    with sqlite_connect(database) as connection:
        assert connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [("unrelated",)]


@pytest.mark.parametrize("engine", ["mssql", "mysql"])
def test_desktop_external_failure_never_falls_back(tmp_path, monkeypatch, engine):
    from jev_workspace.core.kingdee import storage
    (tmp_path / "jev.env").write_text("JEV_STORAGE_ENGINE=" + engine)
    calls = []
    def unavailable(config):
        calls.append(config["JEV_STORAGE_TARGET"])
        raise RuntimeError("isolated connection failure")
    monkeypatch.setattr(storage, "external_repository_connection", unavailable)
    with pytest.raises(RuntimeError):
        dispatch(tmp_path, "module-settings")
    assert calls == [engine] and not (tmp_path / "sqlite.db").exists()
