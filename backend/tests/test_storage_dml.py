import sqlite3

import pytest

from jev_workspace.storage_dml import (
    ConflictStrategy,
    GeneratedKeyStrategy,
    SqlStatement,
    StorageDmlDialect,
    StorageDmlError,
    StorageExecutionBlocked,
    execute_sqlite_plan,
    require_repository_engine,
    runtime_route_plan,
)


@pytest.mark.parametrize(
    ("engine", "quoted", "placeholder"),
    [
        ("sqlite", '"gateway_objects"', "?"),
        ("mssql", "[JEV_GatewayObjects]", "%s"),
        ("mysql", "`gateway_objects`", "%s"),
    ],
)
def test_dialects_quote_and_bind_without_interpolation(engine, quoted, placeholder):
    dialect = StorageDmlDialect(engine)
    statement = dialect.update(
        "gateway_objects", {"payload": "not SQL ? %s"}, {"kind": "sources", "id": "x"}
    )
    assert quoted in statement.sql
    assert statement.sql.count(placeholder) == 3
    assert statement.params == ("not SQL ? %s", "sources", "x")
    assert "not SQL" not in statement.sql


def test_invalid_identifiers_and_unbounded_changes_fail_closed():
    dialect = StorageDmlDialect("sqlite")
    for value in ("", "1table", "bad-name", 'x"; DROP TABLE gateway_objects'):
        with pytest.raises(StorageDmlError, match="identifier"):
            dialect.quote(value)
    with pytest.raises(StorageDmlError, match="bounded update"):
        dialect.update("gateway_objects", {"payload": "x"}, {})
    with pytest.raises(StorageDmlError, match="bounded delete"):
        dialect.delete("gateway_objects", {})


@pytest.mark.parametrize("engine", ("sqlite", "mssql", "mysql"))
def test_plain_insert_update_delete_and_bulk_parameter_order(engine):
    dialect = StorageDmlDialect(engine)
    values = {"kind": "sources", "id": "a", "payload": "{}", "sequence": 7}
    inserted = dialect.insert("gateway_objects", values)
    updated = dialect.update("gateway_objects", {"payload": "{\"x\":1}"}, {"kind": "sources", "id": "a"})
    deleted = dialect.delete("gateway_objects", {"kind": "sources", "id": "a"})
    bulk = dialect.bulk_insert("gateway_objects", tuple(values), [tuple(values.values()), ("groups", "b", "{}", 8)])
    assert inserted.params == tuple(values.values())
    assert updated.params == ('{"x":1}', "sources", "a")
    assert deleted.params == ("sources", "a")
    assert [statement.params[-1] for statement in bulk] == [7, 8]


@pytest.mark.parametrize("engine", ("sqlite", "mssql", "mysql"))
def test_ignore_and_upsert_are_native_plans(engine):
    dialect = StorageDmlDialect(engine)
    values = {"name": "workflow", "value_json": "{}"}
    ignored = dialect.insert(
        "kingdee_settings",
        values,
        conflict=ConflictStrategy.IGNORE,
        conflict_columns=("name",),
    )
    updated = dialect.insert(
        "kingdee_settings",
        values,
        conflict=ConflictStrategy.UPDATE,
        conflict_columns=("name",),
        update_columns=("value_json",),
    )
    if engine == "sqlite":
        assert "INSERT OR IGNORE" in ignored.sql
        assert "ON CONFLICT" in updated.sql and "excluded" in updated.sql
    elif engine == "mysql":
        assert "INSERT IGNORE" in ignored.sql
        assert "ON DUPLICATE KEY UPDATE" in updated.sql
    else:
        assert ignored.sql.startswith("IF NOT EXISTS")
        assert updated.sql.startswith("UPDATE") and "IF @@ROWCOUNT = 0 INSERT" in updated.sql
        assert ignored.params == ("workflow", "workflow", "{}")
        assert updated.params == ("{}", "workflow", "workflow", "{}")


@pytest.mark.parametrize(
    ("engine", "strategy", "fragment"),
    [
        ("sqlite", GeneratedKeyStrategy.RETURNING, 'RETURNING "id"'),
        ("mssql", GeneratedKeyStrategy.OUTPUT_INSERTED, "OUTPUT INSERTED.[id]"),
        ("mysql", GeneratedKeyStrategy.CURSOR_LASTROWID, "INSERT INTO"),
    ],
)
def test_generated_key_strategy_is_explicit(engine, strategy, fragment):
    statement = StorageDmlDialect(engine).insert(
        "gateway_logs", {"created_at": "now", "endpoint": "x"}, returning="id"
    )
    assert statement.generated_key is strategy
    assert fragment in statement.sql


def test_pagination_parameter_order_matches_each_engine():
    sqlite_plan = StorageDmlDialect("sqlite").select_page(
        "gateway_logs", ("id", "status"), order_by=(("id", "desc"),), limit=20, offset=40
    )
    mysql_plan = StorageDmlDialect("mysql").select_page(
        "gateway_logs", ("id",), order_by=(("id", "desc"),), limit=20, offset=40
    )
    mssql_plan = StorageDmlDialect("mssql").select_page(
        "gateway_logs", ("id",), order_by=(("id", "desc"),), limit=20, offset=40
    )
    assert sqlite_plan.params == mysql_plan.params == (20, 40)
    assert mssql_plan.params == (40, 20)
    assert "LIMIT ? OFFSET ?" in sqlite_plan.sql
    assert "LIMIT %s OFFSET %s" in mysql_plan.sql
    assert "OFFSET %s ROWS FETCH NEXT %s ROWS ONLY" in mssql_plan.sql


def test_transaction_plans_are_rendered_for_all_engines_but_only_sqlite_executes():
    statement = SqlStatement("UPDATE x SET value=1")
    assert StorageDmlDialect("sqlite").transaction((statement,)).begin.sql == "BEGIN IMMEDIATE"
    mssql = StorageDmlDialect("mssql").transaction((statement,))
    mysql = StorageDmlDialect("mysql").transaction((statement,))
    assert mssql.begin.sql == "BEGIN TRANSACTION" and not mssql.execution_allowed
    assert mysql.begin.sql == "START TRANSACTION" and not mysql.execution_allowed

    class ForbiddenConnection:
        def cursor(self):
            raise AssertionError("external plan must not touch a connection")

    with pytest.raises(StorageExecutionBlocked):
        execute_sqlite_plan(ForbiddenConnection(), mssql)
    with pytest.raises(StorageExecutionBlocked):
        execute_sqlite_plan(ForbiddenConnection(), mysql)


def test_sqlite_execution_commits_and_rolls_back_atomically():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE values_table(id INTEGER PRIMARY KEY, value TEXT UNIQUE)")
    dialect = StorageDmlDialect("sqlite")
    first = dialect.insert("values_table", {"value": "first"}, returning="id")
    assert execute_sqlite_plan(db, dialect.transaction((first,))) == [1]
    failing = dialect.transaction((
        dialect.insert("values_table", {"value": "second"}),
        dialect.insert("values_table", {"value": "first"}),
    ))
    with pytest.raises(sqlite3.IntegrityError):
        execute_sqlite_plan(db, failing)
    assert db.execute("SELECT value FROM values_table ORDER BY id").fetchall() == [("first",)]


@pytest.mark.parametrize(
    ("engine", "error"),
    [
        ("sqlite", sqlite3.IntegrityError("UNIQUE constraint failed: t.id")),
        ("mssql", RuntimeError(2627, "duplicate key")),
        ("mysql", RuntimeError(1062, "Duplicate entry")),
    ],
)
def test_unique_conflicts_are_classified_without_driver_imports(engine, error):
    assert StorageDmlDialect(engine).is_unique_violation(error)
    assert not StorageDmlDialect(engine).is_unique_violation(RuntimeError("timeout"))


@pytest.mark.parametrize("engine", ("mssql", "mysql"))
def test_generated_value_copy_plan_reseeds_without_execution(engine):
    dialect = StorageDmlDialect(engine)
    insert = dialect.insert("gateway_logs", {"id": 41, "created_at": "now", "endpoint": "x"})
    plan = dialect.generated_value_copy("gateway_logs", "id", insert, 41)
    sql = "; ".join(statement.sql for statement in plan.statements)
    assert not plan.execution_allowed
    if engine == "mssql":
        assert "IDENTITY_INSERT [JEV_GatewayLogs] ON" in sql
        assert "DBCC CHECKIDENT" in sql
        assert plan.statements[-1].params == (41,)
    else:
        assert "ALTER TABLE `gateway_logs` AUTO_INCREMENT = %s" in sql
        assert plan.statements[-1].params == (42,)


def test_repository_routing_never_falls_back_to_sqlite():
    assert require_repository_engine("gateway", "sqlite") == "sqlite"
    for repository in ("gateway", "attendance", "kingdee"):
        for engine in ("mssql", "mysql"):
            with pytest.raises(StorageExecutionBlocked, match=repository):
                require_repository_engine(repository, engine)


def test_runtime_route_is_all_or_nothing_and_never_reports_a_fallback():
    assert runtime_route_plan("sqlite") == {
        "requested_engine": "sqlite",
        "selected_engine": "sqlite",
        "fallback_engine": None,
        "approved": True,
        "missing_repositories": [],
        "blockers": [],
    }
    partial = runtime_route_plan("mysql", {
        "kingdee": frozenset({"sqlite", "mysql"}),
        "attendance": frozenset({"sqlite", "mysql"}),
        "gateway": frozenset({"sqlite"}),
    })
    assert partial["selected_engine"] is None
    assert partial["fallback_engine"] is None
    assert partial["missing_repositories"] == ["gateway"]
    assert partial["blockers"] == ["repository-adapters", "external-switch-disabled"]
    complete_but_not_authorized = runtime_route_plan("mssql", {
        repository: frozenset({"sqlite", "mssql"})
        for repository in ("kingdee", "attendance", "gateway")
    })
    assert complete_but_not_authorized["selected_engine"] is None
    assert complete_but_not_authorized["fallback_engine"] is None
    assert complete_but_not_authorized["blockers"] == ["external-switch-disabled"]


def test_gateway_store_rejects_external_engine_before_creating_storage(tmp_path):
    from jev_workspace.gateway.storage import GatewayStore

    path = tmp_path / "must-not-exist.db"
    with pytest.raises(StorageExecutionBlocked, match="gateway"):
        GatewayStore(path, engine="mysql")
    assert not path.exists()
