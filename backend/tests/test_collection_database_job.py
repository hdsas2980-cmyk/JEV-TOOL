"""Progress is committed after target transactions, with replay not source writes."""
from contextlib import closing
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
from threading import Event

import pytest

from jev_workspace.collection.contracts import TaskDefinition
from jev_workspace.collection.database_job import ProgressStore, collect_database
from jev_workspace.collection.database_source import (
    DatabaseReadError,
    checkpoint_decode,
    checkpoint_encode,
)
from jev_workspace.collection.dingtalk import CollectionCancelled
from jev_workspace.collection.record_store import RecordStore
from jev_workspace.core.kingdee.storage import KingdeeStore


def definition(mode="incremental"):
    return TaskDefinition.model_validate({"name": "database job", "source": {"kind": "database.reader",
        "connection_ref": "source", "table": "Facts", "columns": ["id", "changed", "value"], "key_fields": ["id"],
        "mode": mode, "cursor_fields": ["changed", "id"] if mode == "incremental" else [], "batch_size": 2,
        "schema_fingerprint": "a" * 64, "acknowledge_polling_limits": True},
        "sink": {"connection_ref": "target", "table": "FactsCopy", "write_mode": "upsert", "table_schema": {
            "table": "FactsCopy", "columns": [{"name": "Id", "source_field": "id", "type": "integer"},
            {"name": "Changed", "source_field": "changed", "type": "integer"}, {"name": "Value", "source_field": "value"}]}}})


class Reader:
    def __init__(self):
        self.rows = [{"id": i, "changed": 100, "value": str(i)} for i in range(1, 6)]
        self.drift = False
    def validate(self, spec):
        if self.drift:
            raise DatabaseReadError("来源结构已变化")
        return {"columns": [{"name": name, "type": "int" if name != "value" else "varchar"} for name in spec.columns]}
    def upper_bound(self, spec):
        fields = spec.cursor_fields if spec.mode == "incremental" else spec.key_fields
        return max(([row[key] for key in fields] for row in self.rows), default=None)
    def read_page(self, spec, after=None, through=None):
        fields = spec.cursor_fields if spec.mode == "incremental" else spec.key_fields
        key = lambda row: [row[name] for name in fields]
        return deepcopy([row for row in sorted(self.rows, key=key) if (after is None or key(row) > after) and key(row) <= through][:spec.batch_size])


@pytest.fixture
def setup(tmp_path):
    core = KingdeeStore(tmp_path / "sqlite.db")
    sink = RecordStore(tmp_path, {"JEV_COLLECTION_ENGINE": "sqlite"}, definition().sink.table_schema)
    sink.initialize()
    try:
        yield Reader(), sink, ProgressStore(core)
    finally:
        core.close()


def run(setup, spec=None, **kwargs):
    reader, sink, progress = setup
    return collect_database("task", spec or definition(), reader, sink, progress, cancel=kwargs.pop("cancel", Event()), **kwargs)


def test_full_and_incremental_source_changes_upsert_without_duplicates(setup):
    assert run(setup)["stored"] == 5
    assert run(setup)["collected"] == 0
    reader, sink, progress = setup
    reader.rows[0].update(changed=101, value="updated")
    reader.rows.append({"id": 6, "changed": 101, "value": "new"})
    result = run(setup)
    assert result["updated"] == 1 and result["stored"] == 1
    with closing(sink.connect()) as db:
        assert db.execute('SELECT "Value" FROM "FactsCopy" WHERE "Id"=1').fetchone()[0] == "updated"
        assert db.execute('SELECT COUNT(*) FROM "FactsCopy"').fetchone()[0] == 6
    assert not progress.public("task")["unfinished_scan"]
    assert progress.public("task")["raw_cursor_returned"] is False


def test_target_failure_does_not_advance_watermark(setup, monkeypatch):
    _reader, sink, progress = setup
    original = sink.write_rows
    monkeypatch.setattr(sink, "write_rows", lambda *args: (_ for _ in ()).throw(ValueError("target failed")))
    with pytest.raises(ValueError):
        run(setup)
    assert progress.read("task")["after"] is None
    monkeypatch.setattr(sink, "write_rows", original)
    assert run(setup)["stored"] == 5


def test_core_checkpoint_failure_replays_committed_page_idempotently(setup, monkeypatch):
    _reader, sink, progress = setup
    original = progress.save
    def fail_after_commit(task, revision, value):
        if value.get("after"):
            raise DatabaseReadError("core unavailable")
        return original(task, revision, value)
    monkeypatch.setattr(progress, "save", fail_after_commit)
    with pytest.raises(DatabaseReadError):
        run(setup)
    with closing(sink.connect()) as db:
        assert db.execute('SELECT COUNT(*) FROM "FactsCopy"').fetchone()[0] == 2
    assert progress.read("task")["after"] is None
    monkeypatch.setattr(progress, "save", original)
    result = run(setup)
    assert result["duplicates"] == 2 and result["stored"] == 3


def test_cancellation_preserves_partial_scan_and_resume(setup, monkeypatch):
    cancel = Event()
    _reader, sink, progress = setup
    original = sink.write_rows
    def stop_after_commit(*args):
        result = original(*args)
        cancel.set()
        return result
    monkeypatch.setattr(sink, "write_rows", stop_after_commit)
    with pytest.raises(CollectionCancelled):
        run(setup, cancel=cancel)
    assert progress.public("task")["unfinished_scan"]
    monkeypatch.setattr(sink, "write_rows", original)
    assert run(setup)["stored"] == 3


def test_schema_drift_and_page_cap_are_visible_not_success(setup):
    setup[0].drift = True
    with pytest.raises(DatabaseReadError, match="结构"):
        run(setup)
    setup[0].drift = False
    with pytest.raises(DatabaseReadError, match="上限"):
        run(setup, max_pages=1)
    assert setup[2].public("task")["unfinished_scan"]
    assert run(setup)["stored"] == 3


def test_deletion_and_late_watermark_are_not_claimed_as_cdc(setup):
    run(setup)
    setup[0].rows[0]["value"] = "late update without newer watermark"
    setup[0].rows.pop()
    assert run(setup)["collected"] == 0
    result = run(setup, definition("full"))
    assert result["updated"] == 1
    with closing(setup[1].connect()) as db:
        assert db.execute('SELECT COUNT(*) FROM "FactsCopy"').fetchone()[0] == 5  # source delete not propagated


def test_typed_watermark_roundtrip_does_not_coerce_datetime_decimal_or_key():
    values = [23, "ABC", Decimal("123.000001"), date(2026, 12, 1), datetime(2026, 12, 1, 9, 10, 11, 123456)]
    assert checkpoint_decode(checkpoint_encode(values)) == values
    for bad in [[float("nan")], [True], [None], [b"binary"]]:
        with pytest.raises(DatabaseReadError):
            checkpoint_encode(bad)
