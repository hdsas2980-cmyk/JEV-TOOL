import pytest

from jev_workspace import db_drivers
from jev_workspace.storage_portability import TABLES
from jev_workspace.storage_schema import (
    CREATE_ORDER,
    GENERATED_COLUMNS,
    PORTABLE_TABLES,
    SCHEMA_CONTRACT_VERSION,
    StorageDialect,
    contract_digest,
    migration_skeleton,
    render_schema,
    schema_summary,
)


def test_legacy_schema_contract_remains_available_explicitly():
    summary = schema_summary(include_legacy=True)
    assert SCHEMA_CONTRACT_VERSION == 4
    assert summary["version"] == 3
    assert summary["tables"] == len(TABLES) == 14
    assert summary["auxiliary_tables"] == 1
    assert summary["columns"] == sum(len(table.columns) for table in TABLES.values()) == 128
    assert set(PORTABLE_TABLES) == set(TABLES) == set(CREATE_ORDER)
    for name, contract in TABLES.items():
        portable = PORTABLE_TABLES[name]
        assert portable.database == contract.database
        assert tuple(column.name for column in portable.columns) == contract.columns
        assert portable.primary_key == contract.primary_key
    assert summary["execution_allowed"] is False
    assert summary["external_write_performed"] is False


def test_generated_column_contract_is_explicit_and_bounded():
    assert GENERATED_COLUMNS == {
        ("gateway_logs", "id"): "identity",
        ("attendance_records", "id"): "identity",
        ("gateway_objects", "sequence"): "monotonic",
        ("integration_runs", "sequence"): "monotonic",
        ("integration_test_evidence", "sequence"): "monotonic",
        ("kingdee_outbox", "sequence"): "monotonic",
    }
    assert schema_summary(include_legacy=True)["generated_columns"] == 6


@pytest.mark.parametrize(
    ("engine", "identity", "long_text", "boolean", "pagination", "quote"),
    [
        (
            "mssql",
            "IDENTITY(1,1)",
            "NVARCHAR(MAX)",
            "BIT",
            "OFFSET %s ROWS FETCH NEXT %s ROWS ONLY",
            "[JEV_GatewayLogs]",
        ),
        (
            "mysql",
            "AUTO_INCREMENT",
            "LONGTEXT",
            "TINYINT(1)",
            "LIMIT %s OFFSET %s",
            "`gateway_logs`",
        ),
    ],
)
def test_dialect_rendering_is_complete_and_non_executing(
    engine, identity, long_text, boolean, pagination, quote
):
    rendered = render_schema(engine, include_legacy=True)
    ddl = "\n".join(rendered["statements"])
    assert rendered["table_count"] == 14
    assert rendered["column_count"] == 128
    assert rendered["auxiliary_table_count"] == 1
    assert sum(statement.startswith("CREATE TABLE") for statement in rendered["statements"]) == 15
    assert "_jev_sequence_counters" in ddl
    assert identity in ddl
    assert long_text in ddl
    assert boolean in ddl
    assert rendered["pagination"] == pagination
    assert rendered["placeholder"] == "%s"
    assert quote in ddl
    assert rendered["execution_allowed"] is False
    assert rendered["external_write_performed"] is False
    if engine == "mssql":
        assert "[id] BIGINT IDENTITY(1,1) NOT NULL" in ddl
        assert "[sequence] BIGINT NOT NULL" in ddl
        assert "[sequence] BIGINT IDENTITY" not in ddl
    else:
        assert "`id` BIGINT NOT NULL AUTO_INCREMENT" in ddl
        assert "`sequence` BIGINT NOT NULL" in ddl
        assert "`sequence` BIGINT NOT NULL AUTO_INCREMENT" not in ddl


def test_rendered_digest_is_stable_and_defaults_are_application_owned():
    first = render_schema("mysql", include_legacy=True)
    second = render_schema("mysql", include_legacy=True)
    assert first["contract_digest"] == second["contract_digest"] == contract_digest(include_legacy=True)
    assert first["ddl_digest"] == second["ddl_digest"]
    required = {(row["table"], row["column"]) for row in first["application_defaults_required"]}
    assert {
        ("attendance_sync_jobs", "params_json"),
        ("attendance_sync_jobs", "result_json"),
        ("integration_test_evidence", "snapshot_json"),
        ("kingdee_outbox", "response_json"),
        ("attendance_people", "department_ids_json"),
        ("attendance_records", "payload_json"),
    } <= required
    assert "DEFAULT '{}'" not in "\n".join(first["statements"])


def test_invalid_engine_and_identifiers_are_rejected():
    with pytest.raises(ValueError, match="unsupported"):
        render_schema("sqlite")
    dialect = StorageDialect("mssql")
    for value in ("", "1table", "bad-name", "name] DROP TABLE x"):
        with pytest.raises(ValueError, match="identifier"):
            dialect.quote(value)


def test_migration_skeleton_reports_counts_and_keeps_switch_closed():
    rows = {name: index for index, name in enumerate(CREATE_ORDER)}
    rows.pop("attendance_records")
    rows["unexpected"] = 4
    plan = migration_skeleton("mssql", rows, include_legacy=True)
    assert plan["missing_source_counts"] == ["attendance_records"]
    assert plan["unexpected_source_counts"] == ["unexpected"]
    assert plan["source_tables"] == 13
    assert plan["source_row_count"] == sum(range(13))
    assert plan["ready_for_execution"] is False
    assert plan["external_switch_available"] is False
    assert plan["external_write_performed"] is False
    assert plan["phases"][-2:] == ["atomic-runtime-switch", "rollback-drill"]
    with pytest.raises(ValueError, match="non-negative"):
        migration_skeleton("mysql", {"gateway_logs": -1})


def test_rendering_never_opens_external_database(monkeypatch):
    def forbidden(**_kwargs):
        raise AssertionError("renderer must not connect")

    monkeypatch.setattr(db_drivers, "mssql_connect", forbidden)
    monkeypatch.setattr(db_drivers, "mysql_connect", forbidden)
    assert render_schema("mssql")["external_write_performed"] is False
    assert render_schema("mysql", include_legacy=True)["external_write_performed"] is False


def test_mssql_physical_names_are_complete_unique_and_not_aliases():
    from jev_workspace.storage_names import MSSQL_TABLES, logical, physical, repository_sql
    from jev_workspace.storage_schema import PORTABLE_TABLES, TARGET_AUXILIARY_TABLES
    assert set(MSSQL_TABLES) == set(PORTABLE_TABLES) | set(TARGET_AUXILIARY_TABLES)
    assert len(set(MSSQL_TABLES.values())) == len(MSSQL_TABLES)
    for key, name in MSSQL_TABLES.items():
        assert name.startswith("JEV_") and logical(name) == key and logical(key) != key
        assert physical(name) == name
    assert repository_sql("SELECT 'kingdee_settings' FROM kingdee_settings -- gateway_logs") == (
        "SELECT 'kingdee_settings' FROM JEV_KingdeeSettings -- gateway_logs"
    )
