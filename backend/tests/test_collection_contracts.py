"""Non-database sources must never be forced through table discovery."""
import json
from copy import deepcopy

import pytest
from pydantic import ValidationError

from jev_workspace.collection.contracts import TaskDefinition
from jev_workspace.collection.repository import CollectionConflict, CollectionRepository
from jev_workspace.core.kingdee.storage import KingdeeStore


def ding():
    return {"name": "每日打卡", "source": {"kind": "dingtalk.attendance", "application_ref": "office"},
            "sink": {"connection_ref": "collection", "table": "DingDingAttendanceRecordTable"}}




def test_dingtalk_needs_no_database_source():
    item = TaskDefinition.model_validate(ding())
    assert item.source.kind == "dingtalk.attendance"
    assert "table" not in item.source.model_dump()
    assert "connection_ref" not in item.source.model_dump()


@pytest.mark.parametrize("field,value", [("table", "Users"), ("sql", "SELECT 1"), ("app_secret", "never-persist"),
                                         ("access_token", "secret"), ("broker_ref", "broker")])
def test_dingtalk_rejects_foreign_and_secret_fields(field, value):
    item = ding()
    item["source"][field] = value
    with pytest.raises(ValidationError):
        TaskDefinition.model_validate(item)


@pytest.mark.parametrize("patch", [{"people_scope": "selected"}, {"user_ids": ["u1"]},
    {"window": "fixed", "date_from": "2026-11-01", "date_to": "2026-11-09"},
    {"date_from": "2026-11-01"}, {"timezone": "NoSuch/Zone"}])
def test_invalid_source_contracts(patch):
    item = ding()
    item["source"].update(patch)
    with pytest.raises(ValidationError):
        TaskDefinition.model_validate(item)








def test_database_only_contract_and_incremental_keys():
    source = {"kind": "database.reader", "connection_ref": "readonly", "table": "Records", "columns": ["id", "modified"],
              "key_fields": ["id"], "mode": "incremental", "cursor_fields": ["modified", "id"]}
    item = {"name": "只读同步", "source": source, "sink": {"connection_ref": "sink", "table": "RecordsCopy", "write_mode": "upsert", "table_schema": {"table": "RecordsCopy", "columns": [{"name": "Id", "source_field": "id", "type": "integer"}] }}}
    assert TaskDefinition.model_validate(item).source.cursor_fields == ["modified", "id"]
    source["cursor_fields"] = ["modified"]
    with pytest.raises(ValidationError):
        TaskDefinition.model_validate(item)


def test_draft_revisions_do_not_publish(tmp_path):
    store = KingdeeStore(tmp_path / "sqlite.db")
    try:
        repo = CollectionRepository(store)
        saved = repo.save(0, ding())
        identifier = saved["item"]["id"]
        for rev in range(1, 12):
            saved = repo.save(rev, ding(), identifier)
        assert saved["item"]["draft_revision"] == 12
        assert saved["item"]["releases"] == []
        with pytest.raises(CollectionConflict):
            repo.save(0, ding(), identifier)
        before = deepcopy(repo.read())
        with pytest.raises(ValueError, match="尚未配置"):
            repo.publish(12, identifier)
        assert repo.read() == before
        assert not (tmp_path / "JEV_SC.db").exists()
        repo.archive(12, identifier)
        with pytest.raises(ValueError, match="归档"):
            repo.save(13, ding(), identifier)
    finally:
        store.close()


def test_api_admin_required(client):
    assert client.get("/v1/collection/adapters").status_code == 401
    assert client.get("/v1/collection/tasks").status_code == 401
    assert client.post("/v1/collection/source-contract", json={}).status_code == 401


def test_api_save_conflict_and_publish_gate(admin):
    caps = admin.get("/v1/collection/adapters").json()["items"]
    assert caps[0]["can_publish"]
    assert caps[1]["can_publish"]
    assert {c["id"] for c in caps} == {"dingtalk.attendance", "database.reader"}
    first = admin.post("/v1/collection/tasks", json={"expected_revision": 0, "definition": ding()})
    assert first.status_code == 201, first.text
    identifier = first.json()["item"]["id"]
    assert admin.post("/v1/collection/tasks", json={"expected_revision": 0, "definition": ding()}).status_code == 409
    assert admin.post(f"/v1/collection/tasks/publish?identifier={identifier}", json={"expected_revision": 1}).status_code == 422
    assert admin.get("/v1/collection/tasks").json()["revision"] == 1
    assert admin.put("/v1/collection/tasks/item?identifier=unknown", json={"expected_revision": 1, "definition": ding()}).status_code == 404




def test_collection_cookie_write_requires_csrf(admin):
    admin.headers.pop("X-JEV-CSRF")
    assert admin.post("/v1/collection/tasks", json={"expected_revision": 0, "definition": ding()}).status_code == 403
