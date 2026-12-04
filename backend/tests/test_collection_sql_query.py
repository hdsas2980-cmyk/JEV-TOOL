"""Actual SQLite SELECT/JOIN/CTE and durable keyset execution, not display SQL."""
import json
import sqlite3
from contextlib import closing
from threading import Event

import pytest
from pydantic import ValidationError

from jev_workspace.collection.contracts import (
    DatabaseSource,
    SourceQuery,
    TaskDefinition,
)
from jev_workspace.collection.database_job import ProgressStore, collect_database
from jev_workspace.collection.database_source import DatabaseReader, DatabaseReadError
from jev_workspace.collection.record_store import RecordStore
from jev_workspace.collection.sql_query import compile_query, page
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.releases.data_compatibility import collection_capabilities


@pytest.fixture
def reader(tmp_path):
    path = tmp_path / "sql-source.db"
    with sqlite3.connect(path) as db:
        db.executescript("CREATE TABLE Facts(id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL, changed INTEGER NOT NULL);"
                         "CREATE TABLE Groups(id INTEGER PRIMARY KEY, label VARCHAR(80) NOT NULL);"
                         "INSERT INTO Groups VALUES(1,'甲'),(2,'乙');"
                         "INSERT INTO Facts VALUES(1,1,100),(2,2,100),(3,1,101),(4,2,102);"
                         "CREATE VIEW FactView AS SELECT id,group_id,changed FROM Facts;")
    return DatabaseReader({"name": "query", "engine": "sqlite", "file_path": str(path)}, "")


def query(**changes):
    return SourceQuery.model_validate({"sql": "SELECT f.id,g.label,f.changed FROM Facts f JOIN Groups g ON f.group_id=g.id WHERE f.id>=:minimum",
        "parameters": [{"name": "minimum", "type": "integer", "value": "1"}],
        "result_columns": [{"name": "id", "type": "integer"}, {"name": "label", "type": "text", "max_length": 80}, {"name": "changed", "type": "integer"}]} | changes)


def spec(reader, value=None, **changes):
    value = value or query()
    metadata = reader.describe_query(value)
    return DatabaseSource.model_validate({"connection_ref": "source", "query": value.model_dump(),
        "columns": [c.name for c in value.result_columns], "key_fields": ["id"],
        "schema_fingerprint": metadata["fingerprint"], "batch_size": 2} | changes)


def definition(source):
    return TaskDefinition.model_validate({"name": "SQL collection", "source": source.model_dump(),
        "sink": {"connection_ref": "target", "table": "QueryRows", "write_mode": "upsert",
            "table_schema": {"table": "QueryRows", "columns": [
                {"name": "Id", "source_field": "id", "type": "integer", "unique_key": True},
                {"name": "Label", "source_field": "label", "type": "text", "max_length": 80}]}}})


def test_result_discovery_never_guesses_types_and_rejects_duplicate_output_names(reader):
    found = reader.describe_query(query(result_columns=[]))
    assert found["requires_type_confirmation"]
    assert [c["name"] for c in found["columns"]] == ["id", "label", "changed"]
    assert {c["type"] for c in found["columns"]} == {"unconfirmed"}
    assert found["unique_keys"] == [] and len(found["relations"]) == 2
    with pytest.raises(DatabaseReadError, match="名称重复"):
        reader.describe_query(query(sql="SELECT f.id,g.id FROM Facts f JOIN Groups g ON g.id=f.group_id", parameters=[], result_columns=[]))


def test_join_keyset_is_executed_with_bound_filters_and_real_rows(reader):
    source = spec(reader)
    assert reader.validate(source)["query"]
    assert reader.upper_bound(source) == [4]
    assert reader.read_page(source, through=[4]) == [{"id": 1, "label": "甲", "changed": 100}, {"id": 2, "label": "乙", "changed": 100}]
    assert [r["id"] for r in reader.read_page(source, after=[2], through=[4])] == [3, 4]
    assert reader.read_page(source, after=[4]) == []


def test_nonrecursive_cte_and_union_are_real_results(reader):
    value = query(sql="WITH picked AS (SELECT id,group_id,changed FROM Facts WHERE id>=:minimum) SELECT p.id,g.label,p.changed FROM picked p JOIN Groups g ON p.group_id=g.id")
    source = spec(reader, value)
    assert reader.validate(source)
    assert [r["id"] for r in reader.read_page(source)] == [1, 2]
    union = query(sql="SELECT id,'a' AS label,changed FROM Facts WHERE id<:minimum UNION ALL SELECT id,'b' AS label,changed FROM Facts WHERE id>=:minimum")
    source = spec(reader, union)
    assert reader.validate(source) and reader.upper_bound(source) == [4]


@pytest.mark.parametrize("sql", [
    "DELETE FROM Facts", "SELECT id FROM Facts; DELETE FROM Facts", "SELECT id INTO NewTable FROM Facts",
    "SELECT random() AS id", "SELECT CURRENT_TIMESTAMP AS id", "SELECT load_extension('x') AS id",
    "SELECT readfile('private') AS id", "SELECT id FROM other.Facts", "SELECT @variable AS id",
    "SELECT id FROM Facts ORDER BY id", "SELECT id FROM Facts LIMIT 2", "SELECT ROW_NUMBER() OVER(ORDER BY id) AS id FROM Facts",
    "WITH RECURSIVE c(id) AS (SELECT 1 UNION ALL SELECT id+1 FROM c) SELECT id FROM c",
    "SELECT id FROM Facts WHERE id=:undeclared", "SELECT id FROM Facts WHERE id=:__jev_after_0",
])
def test_sql_rejects_mutation_volatile_external_or_unbound_inputs_before_connect(reader, monkeypatch, sql):
    monkeypatch.setattr(reader, "connect", lambda: pytest.fail("Rejected SQL must not connect"))
    with pytest.raises(DatabaseReadError):
        reader.describe_query(query(sql=sql, parameters=[], result_columns=[]))


@pytest.mark.parametrize("engine,sql", [
    ("mssql", "SELECT id FROM OtherDb.dbo.Facts"), ("mssql", "SELECT dbo.custom_udf(id) AS id FROM Facts"),
    ("mssql", "SELECT TOP(10) id FROM Facts"), ("mysql", "SELECT SLEEP(1) AS id"),
    ("mysql", "SELECT GET_LOCK('a',1) AS id"), ("mysql", "SELECT LOAD_FILE('/private') AS id"),
])
def test_native_dialect_rejects_unsafe_functions_and_database_escape(engine, sql):
    with pytest.raises(DatabaseReadError):
        compile_query(query(sql=sql, parameters=[], result_columns=[]), engine, "SourceDb")


def test_parameter_values_are_never_interpolated_and_repeated_order_is_preserved(reader):
    attack = "'; DELETE FROM Facts; --"
    value = query(sql="SELECT id,:label AS label,changed FROM Facts WHERE :label=:label AND id>=:minimum",
                  parameters=[{"name": "label", "type": "string", "value": attack}, {"name": "minimum", "type": "integer", "value": "2"}])
    source = spec(reader, value)
    plan = page(reader, source, after=[1], through=[4])
    assert attack not in plan.sql and plan.parameters[:3] == (attack,) * 3
    assert plan.parameters[3:] == (2, 1, 4)
    assert reader.read_page(source)[0]["label"] == attack
    assert reader.upper_bound(spec(reader)) == [4]


def test_join_duplicate_or_null_key_rejected_across_entire_result(reader):
    value = query(sql="SELECT f.id,g.label,f.changed FROM Facts f CROSS JOIN Groups g", parameters=[])
    with pytest.raises(DatabaseReadError, match="重复或为空"):
        reader.validate(spec(reader, value))
    value = query(sql="SELECT CASE WHEN id=4 THEN NULL ELSE id END AS id,'x' AS label,changed FROM Facts", parameters=[])
    with pytest.raises(DatabaseReadError, match="重复或为空"):
        reader.validate(spec(reader, value))


def test_composite_keys_cannot_be_inherited_from_a_join(reader):
    value = query(sql="SELECT f.id,g.id AS group_id,g.label,f.changed FROM Facts f CROSS JOIN Groups g", parameters=[],
        result_columns=[{"name": "id", "type": "integer"}, {"name": "group_id", "type": "integer"}, {"name": "label", "type": "text"}, {"name": "changed", "type": "integer"}])
    source = spec(reader, value, key_fields=["id", "group_id"], batch_size=3)
    assert reader.validate(source)
    assert reader.upper_bound(source) == [4, 2]
    first = reader.read_page(source, through=[4, 2])
    second = reader.read_page(source, after=[first[-1]["id"], first[-1]["group_id"]], through=[4, 2])
    assert [(r["id"], r["group_id"]) for r in first+second] == [(1,1),(1,2),(2,1),(2,2),(3,1),(3,2)]


def test_schema_and_bound_parameter_changes_invalidate_confirmation(reader):
    source = spec(reader)
    altered = source.model_copy(update={"query": query(parameters=[{"name":"minimum","type":"integer","value":"2"}])})
    with pytest.raises(DatabaseReadError, match="已变化"):
        reader.validate(altered)
    with sqlite3.connect(reader.profile.file_path) as db:
        db.execute("ALTER TABLE Groups ADD COLUMN additional TEXT")
    with pytest.raises(DatabaseReadError, match="已变化"):
        reader.validate(source)


@pytest.mark.parametrize("column,value", [("id", "bad"), ("label", "x"*81), ("label", None)])
def test_result_type_length_nullability_rejected_without_coercion(reader, column, value):
    source = spec(reader)
    if column == "id":
        changed = query(sql="SELECT CAST(f.id AS TEXT) AS id,g.label,f.changed FROM Facts f JOIN Groups g ON f.group_id=g.id WHERE f.id>=:minimum")
        source = spec(reader, changed)
    else:
        # Keep the physical schema unchanged; SQL results violate the declared type.
        with sqlite3.connect(reader.profile.file_path) as db:
            if value is None:
                changed = query(sql="SELECT f.id,NULL AS label,f.changed FROM Facts f WHERE f.id>=:minimum")
                source = spec(reader, changed)
            else:
                db.execute("UPDATE Groups SET label=?", (value,))
    with pytest.raises(DatabaseReadError, match="实际类型"):
        reader.read_page(source)


def test_real_sink_upsert_and_incremental_progress_resume(reader, tmp_path):
    source = spec(reader, mode="incremental", cursor_fields=["changed", "id"], acknowledge_polling_limits=True)
    task = definition(source)
    sink = RecordStore(tmp_path/"target", {}, task.sink.table_schema)
    sink.initialize()
    with closing(KingdeeStore(tmp_path/"core.db")) as core:
        progress = ProgressStore(core)
        first = collect_database("sql-task", task, reader, sink, progress, cancel=Event())
        assert first["stored"] == 4 and first["pages"] == 2
        with sqlite3.connect(reader.profile.file_path) as db:
            db.execute("UPDATE Facts SET group_id=2,changed=103 WHERE id=1")
            db.execute("INSERT INTO Facts VALUES (5,1,103)")
        second = collect_database("sql-task", task, reader, sink, ProgressStore(core), cancel=Event())
        assert second["updated"] == 1 and second["stored"] == 1
        with closing(sink.connect()) as db:
            assert db.execute("SELECT Id,Label FROM QueryRows ORDER BY Id").fetchall() == [(1,"乙"),(2,"乙"),(3,"甲"),(4,"乙"),(5,"甲")]
        assert progress.public("sql-task")["has_watermark"]


def test_failed_sink_never_advances_past_uncommitted_page(reader, tmp_path, monkeypatch):
    task = definition(spec(reader, mode="incremental", cursor_fields=["changed", "id"], acknowledge_polling_limits=True))
    sink = RecordStore(tmp_path/"target", {}, task.sink.table_schema);sink.initialize()
    with closing(KingdeeStore(tmp_path/"core.db")) as core:
        progress = ProgressStore(core)
        def fail(*args):
            raise ValueError("synthetic sink failure")
        monkeypatch.setattr(sink, "write_rows", fail)
        with pytest.raises(ValueError, match="synthetic"):
            collect_database("sql-task", task, reader, sink, progress, cancel=Event())
        assert progress.read("sql-task")["after"] is None
        assert progress.read("sql-task")["scan"]["after"] is None


def test_legacy_table_serialization_stays_unchanged_and_query_has_rollback_gate(reader):
    old = DatabaseSource(connection_ref="x", table="Facts", columns=["id"], key_fields=["id"])
    assert "query" not in old.model_dump()
    with pytest.raises(ValidationError):
        DatabaseSource(connection_ref="x", columns=["id"], key_fields=["id"])
    task = definition(spec(reader)).model_dump(mode="json")
    for archived in (False, True):
        state = {"schema":1, "tasks":{"t":{"draft":task,"releases":[{"definition":task}],"archived":archived}}}
        assert "collection_sql_source_v1" in collection_capabilities(json.dumps(state))


def test_query_contract_rejects_duplicate_names_mixed_modes_and_unconfirmed_columns(reader):
    with pytest.raises(ValidationError):
        query(parameters=[{"name":"x","type":"integer","value":1},{"name":"X","type":"integer","value":2}])
    with pytest.raises(ValidationError):
        spec(reader, table="Facts")
    with pytest.raises(ValidationError):
        DatabaseSource(connection_ref="x", query=query(result_columns=[]), columns=["id"], key_fields=["id"])


def test_shared_sql_exports_are_same_objects_not_forked_implementations():
    from jev_workspace import sql_arrays, sql_support
    from jev_workspace.gateway import arrays, sql
    for name in ("GatewayError", "compile_sql", "compile_endpoint_sql", "parameter_values", "active_condition_names"):
        assert getattr(sql, name) is getattr(sql_support, name)
    assert arrays.validate_array is sql_arrays.validate_array


def test_query_discovery_web_requires_confirmation_and_current_resource_revision(admin, reader):
    current = admin.get("/v1/collection/resources").json()
    saved = admin.put("/v1/collection/databases/item?identifier=query-source", json={"expected_revision": current["revision"],
        "definition": {"name": "query-source", "engine": "sqlite", "file_path": reader.profile.file_path}})
    assert saved.status_code == 200
    current = admin.get("/v1/collection/resources").json()
    body = {"expected_revision": current["revision"], "query": query(result_columns=[]).model_dump(), "confirm": False}
    path = "/v1/collection/databases/query/describe?identifier=query-source"
    assert admin.post(path, json=body).status_code == 422
    body["confirm"] = True
    found = admin.post(path, json=body)
    assert found.status_code == 200, found.text
    assert found.json()["requires_type_confirmation"]
    assert "甲" not in found.text
    body["expected_revision"] -= 1
    assert admin.post(path, json=body).status_code == 409
    assert admin.get("/v1/gateway/status").json()["enabled"] is False


def test_sql_parameter_whitespace_and_large_integer_are_not_silently_changed():
    value = query(sql="SELECT :message AS label,:minimum AS id,1 AS changed", parameters=[
        {"name": "message", "type": "string", "value": "  keep  "},
        {"name": "minimum", "type": "integer", "value": "9223372036854775807"}])
    plan = compile_query(value, "sqlite", "main")
    assert plan.parameters["message"] == "  keep  "
    assert plan.parameters["minimum"] == 9223372036854775807


def test_cancelled_scan_never_queries_or_writes(reader, tmp_path, monkeypatch):
    from jev_workspace.collection.dingtalk import CollectionCancelled
    task=definition(spec(reader));sink=RecordStore(tmp_path/"target",{},task.sink.table_schema)
    cancel=Event();cancel.set()
    monkeypatch.setattr(reader,"validate",lambda *args: pytest.fail("Cancelled scan must not touch source"))
    with closing(KingdeeStore(tmp_path/"core.db")) as core, pytest.raises(CollectionCancelled):
        collect_database("cancelled",task,reader,sink,ProgressStore(core),cancel=cancel)
    assert not sink.path.exists()


def test_sql_checkpoint_is_inert_and_gated_for_rollback():
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from jev_workspace.collection.checkpoints import EditorCheckpoint
    from jev_workspace.collection.repository import CollectionRepository
    with TemporaryDirectory() as directory, closing(KingdeeStore(Path(directory)/"core.db")) as store:
        repository=CollectionRepository(store)
        editor={"kind":"database.reader","values":{"read_method":"sql","sql":"SELECT incomplete.","sql_parameters":"[]","sql_result_columns":"[]","name":"unfinished"}}
        saved=repository.save_checkpoint(0,editor,owner="admin")
        state=repository.read()
        assert state["tasks"]=={} and saved["item"]["editor"]["values"]["sql"]=="SELECT incomplete."
        assert "collection_sql_source_v1" in collection_capabilities(json.dumps(state))
        with pytest.raises(ValidationError):
            EditorCheckpoint.model_validate({"kind":"database.reader","values":{"sql":"SELECT 1"}})
        with pytest.raises(ValidationError):
            EditorCheckpoint.model_validate({"kind":"database.reader","values":{"read_method":"sql","source_table":"Facts","sql":"SELECT 1"}})


def test_sql_management_real_save_publish_initialize_run_and_draft_isolation(admin, reader):
    """Actual ASGI and SQLite IO: no reader, sink, scheduler or API mocks."""
    import time
    from copy import deepcopy

    def revision():
        return admin.get('/v1/collection/resources').json()['revision']

    for kind, identifier, value in (
        ('databases', 'source', reader.profile.model_dump()),
        ('targets', 'target', {'name': 'isolated target', 'engine': 'sqlite', 'database': 'SqlAcceptance'}),
    ):
        response = admin.put(f'/v1/collection/{kind}/item?identifier={identifier}', json={
            'expected_revision': revision(), 'definition': value})
        assert response.status_code == 200, response.text
    task = definition(spec(reader)).model_dump(mode='json')
    confirmed = admin.post('/v1/collection/source-contract', json={
        'expected_revision': revision(), 'source': task['source'], 'confirm': True})
    assert confirmed.status_code == 200, confirmed.text
    created = admin.post('/v1/collection/tasks', json={
        'expected_revision': revision(), 'definition': task,
        'source_confirmation': confirmed.json()['source_confirmation']})
    assert created.status_code == 201, created.text
    identifier = created.json()['item']['id']
    service = admin.app.state.collection_service
    sink = service.resources.record_store(service.root, 'target', task['sink']['table_schema'])
    assert not sink.path.exists()
    assert created.json()['item']['releases'] == []
    assert admin.get('/v1/collection/runs').json()['items'] == []
    endpoint = f'/v1/collection/tasks/item?identifier={identifier}'
    # Publication must never silently initialize the destination.
    assert admin.post(endpoint.replace('/item?', '/publish?'), json={'expected_revision': revision()}).status_code == 422
    assert not sink.path.exists()
    body = {'expected_revision': revision(), 'table_schema': task['sink']['table_schema']}
    assert admin.post('/v1/collection/targets/table/preview?identifier=target', json=body).status_code == 200
    assert not sink.path.exists()
    assert admin.post('/v1/collection/targets/table/initialize?identifier=target', json=body).status_code == 422
    initialized = admin.post('/v1/collection/targets/table/initialize?identifier=target', json=body | {'confirm': True})
    assert initialized.status_code == 200, initialized.text
    published = admin.post(endpoint.replace('/item?', '/publish?'), json={'expected_revision': revision()})
    assert published.status_code == 200, published.text
    assert published.json()['item']['releases'][-1]['version'] == 1
    assert admin.get('/v1/collection/runs').json()['items'] == []
    # Saving changed filters repeatedly changes only the draft, never version 1.
    changed = deepcopy(task)
    changed['source']['query']['parameters'][0]['value'] = '999'
    for _ in range(2):
        saved = admin.put(endpoint, json={'expected_revision': revision(), 'definition': changed})
        assert saved.status_code == 200, saved.text
        assert len(saved.json()['item']['releases']) == 1
    started = admin.post(endpoint.replace('/item?', '/run?'), json={'version': 1})
    assert started.status_code == 202, started.text
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        run = admin.get('/v1/collection/runs').json()['items'][0]
        if run['status'] not in {'queued', 'running'}:
            break
        time.sleep(0.02)
    assert run['status'] == 'completed', run
    with sqlite3.connect(sink.path) as db:
        assert db.execute('SELECT Id,Label FROM QueryRows ORDER BY Id').fetchall() == [(1, '甲'), (2, '乙'), (3, '甲'), (4, '乙')]
    current = next(t for t in admin.get('/v1/collection/tasks').json()['items'] if t['id'] == identifier)
    assert current['draft']['source']['query'] == changed['source']['query']
    assert current['releases'][0]['definition']['source']['query'] == task['source']['query']
    # Changing a published SQL source must not silently inherit its old cursor.
    republish = admin.post(endpoint.replace('/item?', '/publish?'), json={'expected_revision': revision()})
    assert republish.status_code == 422 and '重新发现' in republish.text
    changed['source'] = spec(reader, SourceQuery.model_validate(changed['source']['query'])).model_dump(mode='json')
    saved = admin.put(endpoint, json={'expected_revision': revision(), 'definition': changed})
    assert saved.status_code == 200, saved.text
    republish = admin.post(endpoint.replace('/item?', '/publish?'), json={'expected_revision': revision()})
    assert republish.status_code == 422 and '复制' in republish.text


def test_sql_same_database_target_is_refused_even_when_table_is_different(admin, reader, monkeypatch):
    from types import SimpleNamespace

    service = admin.app.state.collection_service
    task = definition(spec(reader))
    sink = SimpleNamespace(engine='sqlite', path=__import__('pathlib').Path(reader.profile.file_path),
                           ready=lambda: pytest.fail('Must refuse before destination readiness'))
    monkeypatch.setattr(service.resources, 'database_reader', lambda *a, **kw: reader)
    monkeypatch.setattr(service.resources, 'record_store', lambda *a, **kw: sink)
    with pytest.raises(ValueError, match='同一'):
        service._preflight(task)


def test_sql_preview_real_bounded_masked_and_no_target_or_progress(admin, reader):
    from jev_workspace.collection.database_preview import (
        DatabasePreviewRequest,
        preview,
    )

    resources = admin.app.state.collection_service.resources
    resources.save_resource(0, 'databases', 'source', reader.profile.model_dump())
    with sqlite3.connect(reader.profile.file_path) as db:
        db.executemany('INSERT INTO Facts VALUES (?,1,200)', [(n,) for n in range(5, 11)])
    source = spec(reader)
    result = preview(resources, DatabasePreviewRequest(expected_revision=1, source=source, confirm=True))
    assert result['record_count'] == 5 and not result['persisted'] and not result['progress_changed']
    assert '甲' not in str(result['samples']) and '乙' not in str(result['samples'])
    assert resources.read()['tasks'] == {}
    assert admin.get('/v1/collection/runs').json()['items'] == []
    with sqlite3.connect(reader.profile.file_path) as db:
        db.execute('UPDATE Groups SET label=?', ('x'*81,))
    with pytest.raises(DatabaseReadError, match='实际类型'):
        preview(resources, DatabasePreviewRequest(expected_revision=1, source=source, confirm=True))


def test_sql_fixed_parameters_reserve_capacity_for_both_pagination_bounds(reader):
    value = query(sql='SELECT id,\'fixed\' AS label,changed FROM Facts WHERE ' +
                  ' AND '.join(f'id>=:p{i}' for i in range(49)),
                  parameters=[{'name': f'p{i}', 'type': 'integer', 'value': 0} for i in range(49)])
    source = spec(reader, value)
    with pytest.raises(DatabaseReadError, match='超过50'):
        reader.validate(source)
