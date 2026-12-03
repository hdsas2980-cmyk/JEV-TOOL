"""Database preview boundaries; no real source credentials in this unit suite."""
import copy
import json
from datetime import datetime
from decimal import Decimal

import pytest

from jev_workspace.collection import database_preview as module
from jev_workspace.collection.activity import activity
from jev_workspace.collection.database_source import DatabaseReadError
from jev_workspace.collection.resources import Resources

SOURCE = {"kind": "database.reader", "connection_ref": "input", "namespace": "dbo", "table": "Facts", "columns": ["id", "label", "amount", "time"], "key_fields": ["id"], "schema_fingerprint": "a" * 64, "batch_size": 500}
BODY = {"expected_revision": 0, "source": SOURCE, "confirm": True}
SCHEMA = {"table": "SampleFacts", "columns": [{"name": "ID", "source_field": "id", "type": "integer"}, {"name": "Label", "source_field": "label", "max_length": 80}]}


class Reader:
    def __init__(self):
        self.meta = {"fingerprint": "a" * 64, "columns": [{"name": "id", "type": "bigint"}, {"name": "label", "type": "varchar", "length": 80}, {"name": "amount", "type": "decimal"}, {"name": "time", "type": "datetime2"}]}
        self.rows = [{"id": i, "label": "private-label", "amount": Decimal("123.456"), "time": datetime(2026, 12, 1, 8)} for i in range(5)]
        self.calls = []
    def validate(self, spec):
        self.calls.append("validate")
        if spec.schema_fingerprint != self.meta["fingerprint"]:
            raise DatabaseReadError("来源结构已变化。")
        return copy.deepcopy(self.meta)
    def read_page(self, spec):
        assert spec.batch_size == 5
        assert spec.mode == "full"
        self.calls.append("read")
        return self.rows


class SourceResources:
    def __init__(self):
        self.reader = Reader()
        self.revision = 0
    def read(self):
        return {"revision": self.revision}
    def database_reader(self, identifier, *, state):
        assert identifier == "input" and state["revision"] == self.revision
        return self.reader


def preview(resources, **values):
    return module.preview(resources, module.DatabasePreviewRequest(**(BODY | values)))


def test_first_five_typed_and_masked_no_target_or_progress_access():
    resources = SourceResources()
    result = preview(resources, table_schema=SCHEMA)
    assert result["record_count"] == 5
    assert not result["persisted"] and not result["target_verified"] and not result["progress_changed"]
    assert result["mapping_checked"]
    assert resources.reader.calls == ["validate", "read", "validate"]
    text = json.dumps(result)
    assert "private-label" not in text and "123.456" not in text and "2026-12-01" not in text
    assert result["samples"][0]["source"]["amount"] == "<已脱敏:decimal>"
    assert result["samples"][0]["parsed"]["amount"] == "<已脱敏:text>"


def test_source_only_and_empty_result_do_not_assert_complete_scan():
    resources = SourceResources()
    assert preview(resources)["samples"][0]["target"] is None
    resources.reader.rows = []
    result = preview(resources)
    assert result["samples"] == [] and "空结果不证明" in result["message"]


@pytest.mark.parametrize("kind,length", [("varchar", -1), ("nvarchar", 2049), ("text", None), ("json", None), ("blob", None)])
def test_unbounded_fields_rejected_before_select(kind, length):
    resources = SourceResources()
    resources.reader.meta["columns"][1].update(type=kind, length=length)
    with pytest.raises(ValueError, match="大字段"):
        preview(resources)
    assert resources.reader.calls == ["validate"]


def test_confirmation_revision_and_activity_gates():
    resources = SourceResources()
    with pytest.raises(ValueError):
        preview(resources, confirm=False)
    with pytest.raises(ValueError):
        preview(resources, expected_revision=1)
    with activity.maintenance(), pytest.raises(ValueError):
        preview(resources)
    with module._preview_lock, pytest.raises(ValueError):
        preview(resources)
    assert resources.reader.calls == []


def test_schema_drift_after_read_and_changed_resource_discard(monkeypatch):
    resources = SourceResources()
    def read(spec):
        resources.reader.meta["fingerprint"] = "b" * 64
        return resources.reader.rows
    monkeypatch.setattr(resources.reader, "read_page", read)
    with pytest.raises(ValueError, match="结构"):
        preview(resources)
    resources.reader.meta["fingerprint"] = "a" * 64
    def changed(spec):
        resources.revision += 1
        return resources.reader.rows
    monkeypatch.setattr(resources.reader, "read_page", changed)
    with pytest.raises(ValueError, match="丢弃"):
        preview(resources)


def test_driver_failure_redacted_and_mapping_mismatch(monkeypatch):
    resources = SourceResources()
    with pytest.raises(ValueError, match="目标字段"):
        preview(resources, table_schema={"table": "SampleFacts", "columns": [{"name": "Label", "source_field": "label", "type": "integer"}]})
    def broken(spec):
        raise RuntimeError("credential-private-value")
    monkeypatch.setattr(resources.reader, "read_page", broken)
    with pytest.raises(ValueError) as error:
        preview(resources)
    assert "credential-private-value" not in str(error.value)


def test_invalid_counts_columns_and_task_cursor_rejected():
    resources = SourceResources()
    resources.reader.rows *= 2
    with pytest.raises(ValueError, match="数量"):
        preview(resources)
    with pytest.raises(ValueError, match="增量水位"):
        preview(resources, source=SOURCE | {"mode": "incremental", "cursor_fields": ["id"]})
    with pytest.raises(ValueError):
        module.DatabasePreviewRequest(**(BODY | {"confirm": "true"}))


def test_api_auth_csrf_and_no_saved_state(admin, monkeypatch):
    monkeypatch.setattr(Resources, "database_reader", lambda *a, **k: Reader())
    before = admin.get("/v1/collection/resources").json()
    result = admin.post("/v1/collection/preview/database", json=BODY)
    assert result.status_code == 200, result.text
    assert admin.get("/v1/collection/resources").json() == before
    assert admin.get("/v1/collection/tasks").json()["items"] == []
    assert admin.get("/v1/collection/runs").json()["items"] == []
    del admin.headers["X-JEV-CSRF"]
    assert admin.post("/v1/collection/preview/database", json=BODY).status_code == 403


def test_anonymous_cannot_preview(client):
    assert client.post("/v1/collection/preview/database", json=BODY).status_code == 401
