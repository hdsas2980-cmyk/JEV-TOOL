"""Database sync only. Real, independent source, sink and progress files under tmp_path."""
import hashlib
import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from threading import Event

import pytest
from benchmark_collection_database import digest, fixture

from jev_workspace.collection.database_job import ProgressStore, collect_database
from jev_workspace.collection.database_source import (
    DatabaseReadError,
    checkpoint_decode,
    checkpoint_encode,
)
from jev_workspace.collection.record_store import RecordStore
from jev_workspace.collection.target_schema import TableSchema
from jev_workspace.collection_store import CollectionError
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.db_drivers import sqlite_connect


def execute(job, progress, **options):
    reader, task, sink = job
    return collect_database("sync", task, reader, sink, progress, cancel=Event(), **options)


def assert_equal(job, progress, cursor):
    reader, _, sink = job
    with reader.connect() as source, closing(sink.connect()) as target:
        assert digest(source, "Facts") == digest(target, "Mirror")
    state = progress.read("sync")
    assert checkpoint_decode(state["after"]) == cursor
    assert state["scan"] is None


@pytest.fixture
def progress(tmp_path):
    with closing(KingdeeStore(tmp_path / "sqlite.db")) as core:
        yield ProgressStore(core)


@pytest.mark.parametrize("business_key", [True, False])
def test_real_core_commit_failure_reopen_replay_with_frozen_bound(tmp_path, business_key):
    job = fixture(tmp_path, 6, 2, business_key)
    reader, _, sink = job
    path = tmp_path / "sqlite.db"
    with closing(KingdeeStore(path)) as core:
        progress = ProgressStore(core)
        with pytest.raises(DatabaseReadError, match="上限"):
            execute(job, progress, max_pages=1)
        before = progress.read("sync")
        assert checkpoint_decode(before["after"]) == [100, 2]
        assert checkpoint_decode(before["scan"]["upper"]) == [100, 6]
        with closing(sqlite_connect(path)) as db, db:
            db.execute("CREATE TRIGGER fail_cas BEFORE UPDATE ON kingdee_settings "
                       "BEGIN SELECT RAISE(ABORT,'synthetic interruption'); END")
        with pytest.raises(sqlite3.IntegrityError, match="synthetic interruption"):
            execute(job, progress)
        assert progress.read("sync") == before
        with closing(sink.connect()) as db:
            first = db.execute("SELECT * FROM Mirror ORDER BY id").fetchall()
            assert [r[0] for r in first] == [1, 2, 3, 4]
    with closing(sqlite_connect(path)) as db, db:
        db.execute("DROP TRIGGER fail_cas")
    with closing(sqlite_connect(reader.profile.file_path)) as db, db:
        db.execute("INSERT INTO Facts VALUES(7,100,'七')")
    with closing(KingdeeStore(path)) as core:
        progress = ProgressStore(core)
        assert execute(job, progress, max_pages=2) == {
            "collected": 4, "stored": 2, "updated": 0, "duplicates": 2, "pages": 2}
        with closing(sink.connect()) as db:
            assert db.execute("SELECT * FROM Mirror WHERE id<=4 ORDER BY id").fetchall() == first
            assert db.execute("SELECT count(*) FROM Mirror").fetchone()[0] == 6
        assert checkpoint_decode(progress.read("sync")["after"]) == [100, 6]
        assert execute(job, progress)["stored"] == 1
        assert_equal(job, progress, [100, 7])


def test_bulk_middle_failure_rolls_back_updates_and_inserts(tmp_path, progress):
    job = fixture(tmp_path, 2, 5)
    reader, _, sink = job
    execute(job, progress)
    with closing(sqlite_connect(reader.profile.file_path)) as db, db:
        db.executescript("UPDATE Facts SET changed=101,label='new' WHERE id=1;"
                         "INSERT INTO Facts VALUES(3,101,'三'),(4,101,'三');")
    with closing(sink.connect()) as db, db:
        old = db.execute("SELECT * FROM Mirror ORDER BY id").fetchall()
        db.execute("CREATE UNIQUE INDEX extra ON Mirror(Label)")
    with pytest.raises(CollectionError, match="事务未确认"):
        execute(job, progress)
    state = progress.read("sync")
    assert checkpoint_decode(state["after"]) == [100, 2]
    assert state["scan"]["after"] == state["after"]
    with closing(sink.connect()) as db, db:
        assert db.execute("SELECT * FROM Mirror ORDER BY id").fetchall() == old
        db.execute("DROP INDEX extra")
    assert execute(job, progress) == {"collected": 3, "stored": 2, "updated": 1, "duplicates": 0, "pages": 1}
    assert_equal(job, progress, [101, 4])


def test_ignored_insert_is_not_acknowledged(tmp_path, progress):
    job = fixture(tmp_path, 4, 2)
    with closing(job[2].connect()) as db, db:
        db.execute("CREATE TRIGGER skip BEFORE INSERT ON Mirror WHEN NEW.Id=4 BEGIN SELECT RAISE(IGNORE); END")
    with pytest.raises(CollectionError, match="影响行数"):
        execute(job, progress)
    assert checkpoint_decode(progress.read("sync")["after"]) == [100, 2]
    with closing(job[2].connect()) as db, db:
        assert db.execute("SELECT Id FROM Mirror ORDER BY id").fetchall() == [(1,), (2,)]
        db.execute("DROP TRIGGER skip")
    assert execute(job, progress)["stored"] == 2
    assert_equal(job, progress, [100, 4])


def test_interleaved_insert_and_frozen_config(tmp_path, progress, monkeypatch):
    job = fixture(tmp_path, 7, 3)
    reader, task, sink = job
    write = sink.write_rows

    def append_once(*args):
        result = write(*args)
        with closing(sqlite_connect(reader.profile.file_path)) as db, db:
            db.execute("INSERT INTO Facts VALUES(8,100,'八')")
        task.source.cursor_fields.reverse()
        monkeypatch.setattr(sink, "write_rows", write)
        return result

    monkeypatch.setattr(sink, "write_rows", append_once)
    assert execute(job, progress)["stored"] == 7
    assert checkpoint_decode(progress.read("sync")["after"]) == [100, 7]
    task.source.cursor_fields.reverse()
    task.source.batch_size = 1
    assert execute(job, progress)["stored"] == 1
    assert_equal(job, progress, [100, 8])


@pytest.mark.parametrize("change", ["source", "target", "mapping", "cursor", "zone", "source_path", "target_path"])
def test_completed_watermark_cannot_cross_contracts(tmp_path, progress, change):
    job = fixture(tmp_path, 3, 2)
    reader, task, sink = job
    execute(job, progress)
    before = progress.read("sync")
    if change == "source":
        task.source.connection_ref = "other"
    elif change == "target":
        task.sink.connection_ref = "other"
    elif change == "mapping":
        task.sink.table_schema.columns[-1].max_length = 123
    elif change == "cursor":
        task.source.cursor_fields.reverse()
    elif change == "zone":
        task.source.naive_utc_offset_minutes = -60
    elif change == "source_path":
        reader.profile.file_path = str(tmp_path / "missing.db")
    else:
        sink.path = tmp_path / "missing.db"
    with pytest.raises(DatabaseReadError, match="指纹"):
        execute(job, progress)
    assert progress.read("sync") == before
    assert str(tmp_path) not in json.dumps(before, ensure_ascii=False)
    assert "watermark_contract" not in progress.public("sync")


def test_parameter_change_and_missing_legacy_binding_are_not_silently_adopted(tmp_path, progress):
    from jev_workspace.collection.contracts import SourceQuery
    job = fixture(tmp_path, 3, 2)
    reader, task, _ = job
    task.source.table = None
    task.source.query = SourceQuery(sql="SELECT id,changed,label FROM Facts WHERE id>=:minimum",
        parameters=[{"name": "minimum", "type": "integer", "value": 1}],
        result_columns=[{"name": "id", "type": "integer"}, {"name": "changed", "type": "integer"},
                        {"name": "label", "type": "text", "max_length": 128}])
    task.source.schema_fingerprint = reader.describe_query(task.source.query)["fingerprint"]
    execute(job, progress)
    before = progress.read("sync")
    assert "minimum" not in json.dumps(before)
    task.source.query.parameters[0].value = 2
    with pytest.raises(DatabaseReadError, match="指纹"):
        execute(job, progress)
    task.source.query.parameters[0].value = 1
    legacy = progress.save("sync", before["revision"], {"after": before["after"], "scan": None})
    with pytest.raises(DatabaseReadError, match="重置"):
        execute(job, progress)
    progress.save("sync", legacy["revision"], {"after": None, "scan": None})
    assert execute(job, progress)["duplicates"] == 3
    assert_equal(job, progress, [100, 3])


def test_empty_source_and_schema_drift_after_page(tmp_path, progress, monkeypatch):
    job = fixture(tmp_path, 0, 2)
    reader, _, sink = job
    assert execute(job, progress)["empty_source"]
    assert_equal(job, progress, None)
    with closing(sqlite_connect(reader.profile.file_path)) as db, db:
        db.execute("INSERT INTO Facts VALUES(1,100,'一')")
    read = reader.read_page

    def rename(*args, **kwargs):
        rows = read(*args, **kwargs)
        with closing(sqlite_connect(reader.profile.file_path)) as db, db:
            db.execute("ALTER TABLE Facts RENAME COLUMN label TO renamed")
        return rows

    monkeypatch.setattr(reader, "read_page", rename)
    with pytest.raises(DatabaseReadError, match="字段"):
        execute(job, progress)
    assert progress.read("sync")["after"] is None
    with closing(sink.connect()) as db:
        assert db.execute("SELECT count(*) FROM Mirror").fetchone()[0] == 0


@pytest.mark.parametrize("fault", ["reversed", "outside", "duplicate", "wrong_count"])
def test_invalid_page_or_receipt_never_advances(tmp_path, progress, monkeypatch, fault):
    job = fixture(tmp_path, 3, 3)
    reader, _, sink = job
    rows = reader.read_page(job[1].source)
    if fault == "wrong_count":
        monkeypatch.setattr(sink, "write_rows", lambda *_: {"inserted": 2, "updated": 0, "duplicates": 0})
    else:
        if fault == "reversed":
            rows.reverse()
        elif fault == "outside":
            rows[-1]["id"] = 4
        else:
            rows[1] = rows[0]
        monkeypatch.setattr(reader, "read_page", lambda *_, **kw: rows)
    with pytest.raises(DatabaseReadError, match="游标|计数"):
        execute(job, progress)
    assert progress.read("sync")["after"] is None
    with closing(sink.connect()) as db:
        assert db.execute("SELECT count(*) FROM Mirror").fetchone()[0] == 0


def test_binary_composite_1000_rows_chunked_and_digest_compatible(tmp_path, monkeypatch):
    schema = {"table": "Mirror", "columns": [
        {"name": "GroupId", "source_field": "a", "type": "integer", "unique_key": True},
        {"name": "Code", "source_field": "b", "max_length": 20, "unique_key": True},
        {"name": "Label", "source_field": "v"}]}
    store = RecordStore(tmp_path, {}, schema)
    store.initialize()
    original = store.connect
    lookups = []

    def traced():
        db = original()
        db.set_trace_callback(lambda sql: lookups.append(1) if sql.startswith("WITH _jev_batch") else None)
        return db

    monkeypatch.setattr(store, "connect", traced)
    rows = [{"a": i // 2, "b": "A" if i % 2 else "a", "v": str(i)} for i in range(1000)]
    assert store.write_rows("a", rows, ["a", "b"])["inserted"] == 1000
    assert len(lookups) == 4
    rows[-1]["v"] = "改"
    assert store.write_rows("b", rows, ["a", "b"]) == {"updated": 1, "duplicates": 999, "inserted": 0}
    with closing(store.connect()) as db:
        saved = db.execute("SELECT _jev_event_key,_jev_payload_hash FROM Mirror WHERE Label='改'").fetchone()
    assert saved == (hashlib.sha256(b'["target-key-v1","Mirror",[499,"A"]]').hexdigest(),
                     hashlib.sha256((store.schema.fingerprint() + '[499,"A","改"]').encode()).hexdigest())


@pytest.mark.parametrize("collation,second", [("NOCASE", "a"), ("RTRIM", "A "), ("BINARY", "A")])
def test_conflicting_batch_keys_follow_index_and_rollback(tmp_path, collation, second):
    store = RecordStore(tmp_path, {}, {"table": "Mirror", "columns": [
        {"name": "Code", "source_field": "key", "max_length": 12, "unique_key": True},
        {"name": "Label", "source_field": "v"}]})
    with closing(store.connect()) as db, db:
        db.execute(store._ddl().replace(',UNIQUE ("Code")', ''))
        db.execute(f"CREATE UNIQUE INDEX by_key ON Mirror(Code COLLATE {collation})")
    with pytest.raises(CollectionError, match="冲突"):
        store.write_rows("a", [{"key": "A", "v": "one"}, {"key": second, "v": "two"}], ["key"])
    with closing(store.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM Mirror").fetchone()[0] == 0


def test_transform_is_code_only_and_cannot_skip_projection():
    schema = TableSchema(table="Mirror", columns=[{"name": "Cost", "source_field": "x", "type": "decimal"}])
    before = schema.fingerprint()
    assert schema.project({"x": "1"}, transform=lambda name, value: Decimal(value) + 1) == ["2.00000000"]
    with pytest.raises(ValueError, match="精度"):
        schema.project({"x": 1}, transform=lambda *_: "0.000000001")
    with pytest.raises(ValueError):
        TableSchema.model_validate(schema.model_dump() | {"transform": "untrusted"})
    assert schema.fingerprint() == before
    with pytest.raises(DatabaseReadError):
        checkpoint_encode([Decimal("NaN")])


def test_disconnect_during_second_batch_recovers_without_fallback(tmp_path, progress, monkeypatch):
    job = fixture(tmp_path, 6, 2)
    _, _, sink = job
    connect = sink.connect
    calls = 0

    def disconnected():
        nonlocal calls
        calls += 1
        db = connect()
        if calls == 3:  # ready, first commit, second transaction
            db.close()
        return db

    with monkeypatch.context() as patch:
        patch.setattr(sink, "connect", disconnected)
        with pytest.raises(CollectionError, match="未确认"):
            execute(job, progress)
    assert checkpoint_decode(progress.read("sync")["after"]) == [100, 2]
    with closing(sink.connect()) as db:
        assert db.execute("SELECT Id FROM Mirror ORDER BY id").fetchall() == [(1,), (2,)]
    assert execute(job, progress)["stored"] == 4
    assert_equal(job, progress, [100, 6])


@pytest.mark.parametrize("fault", ["upper", "after", "contract", "stale_cas"])
def test_unfinished_scan_is_validated_before_resume(tmp_path, progress, fault):
    job = fixture(tmp_path, 5, 2)
    with pytest.raises(DatabaseReadError, match="上限"):
        execute(job, progress, max_pages=1)
    state = progress.read("sync")
    if fault == "stale_cas":
        with pytest.raises(DatabaseReadError, match="进度已变化"):
            progress.save("sync", state["revision"] - 1, {"after": None, "scan": None})
    else:
        state["scan"][fault] = checkpoint_encode([100])
        state = progress.save("sync", state["revision"], state)
        with pytest.raises(DatabaseReadError, match="重置"):
            execute(job, progress)
    assert progress.read("sync") == state
    with closing(job[2].connect()) as db:
        assert db.execute("SELECT Id FROM Mirror ORDER BY id").fetchall() == [(1,), (2,)]


def test_bulk_late_chunk_failure_rolls_back_all_chunks(tmp_path, progress):
    job = fixture(tmp_path, 1000, 1000)
    reader, _, sink = job
    with closing(sqlite_connect(reader.profile.file_path)) as db, db:
        db.execute("UPDATE Facts SET label='样本-1' WHERE id=1000")
    with closing(sink.connect()) as db, db:
        db.execute("CREATE UNIQUE INDEX extra ON Mirror(Label)")
    with pytest.raises(CollectionError, match="未确认"):
        execute(job, progress)
    assert progress.read("sync")["after"] is None
    with closing(sink.connect()) as db, db:
        assert db.execute("SELECT COUNT(*) FROM Mirror").fetchone()[0] == 0
        db.execute("DROP INDEX extra")
    assert execute(job, progress, max_pages=1)["stored"] == 1000
    assert_equal(job, progress, [100, 1000])


def test_deep_same_tick_seek_and_integer_compound_ranges(tmp_path):
    from jev_workspace.collection.database_reader import page_query
    reader, task, _ = fixture(tmp_path, 20000, 500)
    page = page_query(task.source, "sqlite", after=[100, 19000], through=[100, 20000])
    assert page.parameters == (100, 19000, 20000, 500)
    with reader.connect() as db:
        calls = []
        db.set_progress_handler(lambda: calls.append(1), 100)
        assert [r[0] for r in db.execute(page.sql, page.parameters)] == list(range(19001, 19501))
        assert len(calls) < 300  # A scan of the preceding 19k ids takes >2000 callbacks.
    with closing(sqlite_connect(reader.profile.file_path)) as db, db:
        db.execute("UPDATE Facts SET changed=101 WHERE id>19998")
    rows = reader.read_page(task.source, after=[100, 19997], through=[101, 19999])
    assert [r["id"] for r in rows] == [19998, 19999]


def test_legacy_source_hash_and_identity_are_byte_compatible(tmp_path, progress):
    job = fixture(tmp_path, 2, 2, False)
    execute(job, progress)
    sink = job[2]
    with closing(sink.connect()) as db:
        pair = db.execute("SELECT _jev_event_key,_jev_payload_hash FROM Mirror WHERE Id=1").fetchone()
    raw = '{"changed":100,"id":1,"label":"样本-1"}'
    assert pair == (hashlib.sha256(b'["database:sync","database",[1]]').hexdigest(),
                    hashlib.sha256((sink.schema.fingerprint() + raw).encode()).hexdigest())
