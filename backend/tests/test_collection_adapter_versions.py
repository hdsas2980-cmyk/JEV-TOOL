"""Adapter identity is immutable; legacy defaults never manufacture history."""
from copy import deepcopy
import json

import pytest
from pydantic import ValidationError

from jev_workspace.collection.catalog import adapter_identity, capability
from jev_workspace.collection.contracts import DingTalkSource, DatabaseSource
from jev_workspace.collection.repository import CollectionRepository, KEY
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.releases.data_compatibility import collection_capabilities

SOURCES = [
    (DingTalkSource, {"application_ref": "app"}),
    (DatabaseSource, {"connection_ref": "db", "table": "Records", "columns": ["id"], "key_fields": ["id"]}),
]

@pytest.mark.parametrize("model,fields", SOURCES)
@pytest.mark.parametrize("version", [0, 2, -1, True, False, 1.0, "1", None])
def test_unknown_or_coerced_versions_rejected(model, fields, version):
    with pytest.raises(ValidationError):
        model.model_validate(fields | {"adapter_version": version})

@pytest.mark.parametrize("model,fields", SOURCES)
def test_legacy_is_v1_not_catalog_latest(model, fields, monkeypatch):
    import jev_workspace.collection.catalog as module
    source = model.model_validate(fields)
    assert adapter_identity(source) == {"id": source.kind, "version": 1}
    spec = capability(source.kind)
    monkeypatch.setattr(module, "CATALOG", [spec | {"version": 2}, spec])
    assert adapter_identity(source)["version"] == 1
    monkeypatch.setattr(module, "CATALOG", [spec | {"version": 2}])
    with pytest.raises(ValueError, match="版本"):
        adapter_identity(source)


def ding():
    return {"name": "legacy", "source": {"kind": "dingtalk.attendance", "application_ref": "app"},
            "sink": {"connection_ref": "target", "table": "DingDingAttendanceRecordTable"}}


def test_legacy_default_does_not_republish_or_rewrite_history(tmp_path):
    store = KingdeeStore(tmp_path / "sqlite.db")
    try:
        definition = ding()
        state = {"schema": 1, "revision": 0, "applications": {"app": {"protected_secret": "synthetic"}},
                 "targets": {"target": {}}, "tasks": {"task": {"id": "task", "draft_revision": 1,
                 "draft": definition, "releases": [{"version": 1, "definition": deepcopy(definition)}]}}}
        state["targets"]["target"] = {"engine": "sqlite"}
        store.put_setting(KEY, state)
        repo = CollectionRepository(store)
        saved = repo.save(0, definition, "task")
        assert saved["item"]["draft"]["source"]["adapter_version"] == 1
        before = repo.read()
        with pytest.raises(ValueError, match="无需重复发布"):
            repo.publish(1, "task")
        assert repo.read() == before
        assert "adapter_version" not in before["tasks"]["task"]["releases"][0]["definition"]["source"]
        repo.save(1, definition | {"name": "changed"}, "task")
        released = repo.publish(2, "task")["item"]["releases"]
        assert released[0] == state["tasks"]["task"]["releases"][0]
        assert released[1]["definition"]["source"]["adapter_version"] == 1
        assert "collection_adapter_pinning_v1" in collection_capabilities(json.dumps(repo.read()))
    finally:
        store.close()


@pytest.mark.parametrize("version", [2, True, 1.0, "1", None])
def test_archived_unknown_version_blocks_rollback(version):
    definition = ding()
    definition["source"]["adapter_version"] = version
    state = {"schema": 1, "tasks": {"task": {"archived": True, "draft": ding(),
              "releases": [{"definition": definition}]}}}
    with pytest.raises(ValueError, match="version"):
        collection_capabilities(json.dumps(state))


@pytest.mark.parametrize("marker", [True, "1", 2, None])
def test_unknown_adapter_contract_blocks_rollback(marker):
    with pytest.raises(ValueError, match="contract"):
        collection_capabilities(json.dumps({"schema": 1, "adapter_contract": marker, "tasks": {}}))
