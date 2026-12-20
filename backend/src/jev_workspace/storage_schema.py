"""Engine-neutral JEV storage schema and non-executing dialect renderers.

The current contract describes eleven business tables; the explicit legacy
profile preserves fourteen tables without opening an
external database.  Rendered SQL is planning evidence only: repository
adapters, target-schema verification, maintenance locking, copy verification,
and an explicit switch approval remain mandatory before execution.
"""
from __future__ import annotations

from .storage_names import physical

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from .storage_portability import LEGACY_ATTENDANCE_TABLES, TABLES

SCHEMA_CONTRACT_VERSION = 4
LEGACY_SCHEMA_CONTRACT_VERSION = 3
SUPPORTED_TARGETS = ("mssql", "mysql")
MSSQL_CORE_COLLATION = "Chinese_PRC_BIN2"
IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


@dataclass(frozen=True)
class ColumnSchema:
    name: str
    kind: str
    nullable: bool
    default: Any = None
    has_default: bool = False
    generated: str | None = None
    max_length: int | None = None


@dataclass(frozen=True)
class ForeignKeySchema:
    columns: tuple[str, ...]
    target_table: str
    target_columns: tuple[str, ...]


@dataclass(frozen=True)
class SecondaryIndex:
    name: str
    columns: tuple[str, ...]
    unique: bool = False


@dataclass(frozen=True)
class PortableTable:
    database: str
    columns: tuple[ColumnSchema, ...]
    primary_key: tuple[str, ...]
    indexes: tuple[SecondaryIndex, ...] = ()
    foreign_keys: tuple[ForeignKeySchema, ...] = ()


INTEGER_COLUMNS = {
    ("gateway_logs", name) for name in (
        "id", "status", "duration_ms", "row_count", "http_final",
        "execution_status", "execution_duration_ms",
    )
} | {
    ("gateway_objects", "sequence"),
    ("integration_runs", "sequence"),
    ("integration_test_evidence", "task_version"),
    ("integration_test_evidence", "sequence"),
    ("kingdee_outbox", "attempt_count"),
    ("kingdee_outbox", "sequence"),
    ("attendance_records", "id"),
}
BOOLEAN_COLUMNS = {
    ("attendance_people", "active"),
    ("gateway_logs", "http_final"),
}
REAL_COLUMNS = {("integration_preview_leases", "expires_at")}
JSON_COLUMNS = {
    ("attendance_sync_jobs", "params_json"),
    ("attendance_sync_jobs", "result_json"),
    ("gateway_objects", "payload"),
    ("integration_preparations", "snapshot_json"),
    ("integration_readonly_tasks", "payload_json"),
    ("integration_runs", "summary_json"),
    ("integration_test_evidence", "snapshot_json"),
    ("kingdee_outbox", "payload_json"),
    ("kingdee_outbox", "response_json"),
    ("kingdee_outbox", "push_options_json"),
    ("kingdee_outbox", "performance_json"),
    ("kingdee_settings", "value_json"),
    ("attendance_people", "department_ids_json"),
    ("attendance_people", "payload_json"),
    ("attendance_records", "payload_json"),
    ("attendance_records", "nx_response_json"),
}
LONG_TEXT_COLUMNS = {
    ("attendance_sync_jobs", "error_message"),
    ("integration_test_evidence", "detail"),
    ("kingdee_outbox", "error_message"),
}
DATE_COLUMNS = {("attendance_records", "work_date")}
TIMESTAMP_COLUMNS = {
    (table, column)
    for table, contract in TABLES.items()
    for column in contract.columns
    if column.endswith("_at")
} | {
    ("integration_runs", "started_at"),
    ("attendance_records", "check_time"),
}
NULLABLE_COLUMNS = {
    ("attendance_sync_jobs", name) for name in ("error_code", "error_message", "finished_at")
} | {
    ("gateway_logs", name) for name in ("execution_status", "execution_duration_ms")
} | {
    ("integration_test_evidence", name)
    for name in ("source_record_id", "command_id", "supersedes_id")
} | {
    ("integration_trigger_claims", "outbox_id"),
} | {
    ("kingdee_outbox", name) for name in (
        "source_record_id", "source_document_no", "source_version", "mapping_version",
        "next_retry_at", "kingdee_fid", "kingdee_bill_no", "kingdee_save_status",
        "kingdee_submit_status", "kingdee_audit_status", "kingdee_push_status",
        "kingdee_source_fid", "kingdee_source_entry_id", "kingdee_downstream_status",
        "kingdee_voucher_status", "error_code", "error_message", "finished_at",
        "workflow_target",
    )
} | {
    ("attendance_people", name)
    for name in ("name", "mobile", "job_number", "active", "status_source", "source_updated_at")
} | {
    ("attendance_records", name)
    for name in (
        "work_date", "check_time", "source_record_id", "source_updated_at",
        "nx_imported_at", "nx_response_json",
    )
}
DEFAULTS: dict[tuple[str, str], Any] = {
    ("attendance_sync_jobs", "params_json"): {},
    ("attendance_sync_jobs", "result_json"): {},
    ("gateway_logs", "client_ip"): "",
    ("gateway_logs", "method"): "",
    ("gateway_logs", "scope"): "legacy",
    ("gateway_logs", "http_final"): 0,
    ("integration_test_evidence", "snapshot_json"): {},
    ("kingdee_outbox", "attempt_count"): 0,
    ("kingdee_outbox", "response_json"): {},
    ("kingdee_outbox", "push_options_json"): {},
    ("kingdee_outbox", "performance_json"): {},
    ("attendance_people", "department_ids_json"): [],
    ("attendance_people", "payload_json"): {},
    ("attendance_records", "payload_json"): {},
    ("attendance_records", "nx_status"): "cached",
}
GENERATED_COLUMNS = {
    ("gateway_logs", "id"): "identity",
    ("attendance_records", "id"): "identity",
    ("gateway_objects", "sequence"): "monotonic",
    ("integration_runs", "sequence"): "monotonic",
    ("integration_test_evidence", "sequence"): "monotonic",
    ("kingdee_outbox", "sequence"): "monotonic",
}

# External engines need explicit string bounds.  SQLite accepted unbounded TEXT,
# but MySQL and SQL Server index keys have byte limits.  Keep identifiers large
# enough for existing JEV contracts while bounding frequently indexed labels.
STRING_LENGTHS: dict[str, int] = {
    "method": 16,
    "status": 64,
    "kind": 64,
    "scope": 64,
    "client_ip": 64,
    "source_system": 64,
    "document_type": 96,
    "code": 96,
    "trace_id": 128,
    "caller": 191,
    "endpoint": 191,
}
def _max_length(table: str, column: str, kind: str) -> int | None:
    if kind in {"timestamp", "date"}:
        return 40 if kind == "timestamp" else 10
    if kind != "short_text":
        return None
    if column in STRING_LENGTHS:
        return STRING_LENGTHS[column]
    # 191 utf8mb4 characters fit MySQL's 3072-byte index budget even in the
    # widest JEV composite lookup index; non-indexed labels retain 255 chars.
    return 191 if (table, column) in INDEXED_COLUMNS else 255


def _kind(table: str, column: str) -> str:
    key = (table, column)
    if key in BOOLEAN_COLUMNS:
        return "boolean"
    if key in INTEGER_COLUMNS:
        return "integer"
    if key in REAL_COLUMNS:
        return "real"
    if key in JSON_COLUMNS:
        return "json"
    if key in LONG_TEXT_COLUMNS:
        return "text"
    if key in DATE_COLUMNS:
        return "date"
    if key in TIMESTAMP_COLUMNS:
        return "timestamp"
    return "short_text"


def _columns(table: str) -> tuple[ColumnSchema, ...]:
    return tuple(
        ColumnSchema(
            name=name,
            kind=(kind := _kind(table, name)),
            nullable=(table, name) in NULLABLE_COLUMNS,
            default=DEFAULTS.get((table, name)),
            has_default=(table, name) in DEFAULTS,
            generated=GENERATED_COLUMNS.get((table, name)),
            max_length=_max_length(table, name, kind),
        )
        for name in TABLES[table].columns
    )


INDEXES: dict[str, tuple[SecondaryIndex, ...]] = {
    "attendance_sync_jobs": (
        SecondaryIndex("idx_attendance_sync_jobs_status", ("status", "updated_at")),
    ),
    "gateway_logs": tuple(
        SecondaryIndex(name, columns) for name, columns in (
            ("gateway_logs_time", ("created_at", "id")),
            ("gateway_logs_status_time", ("status", "created_at")),
            ("gateway_logs_caller_time", ("caller", "created_at")),
            ("gateway_logs_trace", ("trace_id",)),
            ("gateway_logs_scope_time", ("scope", "created_at")),
            ("gateway_logs_ip_time", ("client_ip", "created_at")),
        )
    ),
    "gateway_objects": (
        SecondaryIndex("gateway_objects_sequence", ("sequence",), True),
    ),
    "integration_preview_leases": (
        SecondaryIndex("idx_integration_preview_expiry", ("expires_at",)),
    ),
    "integration_readonly_tasks": (
        SecondaryIndex("uq_integration_readonly_request", ("request_key",), True),
        SecondaryIndex("idx_integration_readonly_config", ("config_id",)),
    ),
    "integration_runs": (
        SecondaryIndex("integration_runs_sequence", ("sequence",), True),
        SecondaryIndex("idx_integration_runs_config", ("config_id", "started_at")),
    ),
    "integration_test_evidence": (
        SecondaryIndex("integration_test_evidence_sequence", ("sequence",), True),
        SecondaryIndex("idx_integration_evidence_task", ("task_id", "created_at")),
    ),
    "integration_trigger_keys": (
        SecondaryIndex("idx_integration_trigger_outbox", ("outbox_id",)),
    ),
    "kingdee_outbox": (
        SecondaryIndex("uq_kingdee_outbox_dedupe", ("dedupe_key",), True),
        SecondaryIndex("kingdee_outbox_sequence", ("sequence",), True),
        SecondaryIndex("idx_kingdee_outbox_status", ("status", "updated_at")),
        SecondaryIndex("idx_kingdee_outbox_source", ("source_document_id", "source_version")),
        SecondaryIndex("idx_kingdee_outbox_task_created", ("source_system", "created_at", "sequence")),
        SecondaryIndex("idx_kingdee_outbox_created", ("created_at",)),
    ),
    "attendance_people": (
        SecondaryIndex("idx_attendance_people_updated", ("updated_at",)),
        SecondaryIndex("idx_attendance_people_active", ("active",)),
    ),
    "attendance_records": (
        SecondaryIndex("uq_attendance_records_key", ("record_key",), True),
        SecondaryIndex("idx_attendance_records_user_time", ("ding_userid", "check_time")),
        SecondaryIndex("idx_attendance_records_work_date", ("work_date", "id")),
    ),
}
INDEXED_COLUMNS = {
    (table, column)
    for table, indexes in INDEXES.items()
    for index in indexes
    for column in index.columns
}
FOREIGN_KEYS: dict[str, tuple[ForeignKeySchema, ...]] = {
    "integration_preview_leases": (
        ForeignKeySchema(("run_id",), "integration_runs", ("run_id",)),
    ),
    "integration_readonly_tasks": (
        ForeignKeySchema(("run_id",), "integration_runs", ("run_id",)),
    ),
}
CREATE_ORDER = (
    "attendance_sync_jobs",
    "gateway_logs",
    "gateway_objects",
    "integration_runs",
    "integration_preparations",
    "integration_preview_leases",
    "integration_readonly_tasks",
    "integration_test_evidence",
    "integration_trigger_claims",
    "kingdee_outbox",
    "integration_trigger_keys",
    "kingdee_settings",
    "attendance_people",
    "attendance_records",
)


PORTABLE_TABLES: dict[str, PortableTable] = {
    name: PortableTable(
        database=TABLES[name].database,
        columns=_columns(name),
        primary_key=TABLES[name].primary_key,
        indexes=INDEXES.get(name, ()),
        foreign_keys=FOREIGN_KEYS.get(name, ()),
    )
    for name in CREATE_ORDER
}
TARGET_AUXILIARY_TABLES: dict[str, PortableTable] = {
    "_jev_sequence_counters": PortableTable(
        database="core",
        columns=(
            ColumnSchema("name", "short_text", False, max_length=191),
            ColumnSchema("value", "integer", False),
        ),
        primary_key=("name",),
    ),
}


CURRENT_CREATE_ORDER = tuple(name for name in CREATE_ORDER if name not in LEGACY_ATTENDANCE_TABLES)


def selected_tables(*, include_legacy=False):
    """Legacy rows are preserved only by explicit compatibility operations."""
    return {name: PORTABLE_TABLES[name] for name in (CREATE_ORDER if include_legacy else CURRENT_CREATE_ORDER)}


def contract_order(names):
    """Only complete known profiles are portable; partial retirement fails closed."""
    names = set(names)
    if names == set(CREATE_ORDER):
        return CREATE_ORDER
    if names == set(CURRENT_CREATE_ORDER):
        return CURRENT_CREATE_ORDER
    raise ValueError('存储范围不是完整当前11表或旧14表合同，请先核对旧表退役状态。')


def _canonical_contract(*, include_legacy=False) -> dict[str, Any]:
    return {
        "version": LEGACY_SCHEMA_CONTRACT_VERSION if include_legacy else SCHEMA_CONTRACT_VERSION,
        "tables": {name: asdict(table) for name, table in selected_tables(include_legacy=include_legacy).items()},
    }


def contract_digest(*, include_legacy=False) -> str:
    payload = json.dumps(
        _canonical_contract(include_legacy=include_legacy), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def schema_summary(*, include_legacy=False) -> dict[str, Any]:
    tables = selected_tables(include_legacy=include_legacy)
    return {
        "version": LEGACY_SCHEMA_CONTRACT_VERSION if include_legacy else SCHEMA_CONTRACT_VERSION,
        "tables": len(tables),
        "auxiliary_tables": len(TARGET_AUXILIARY_TABLES),
        "columns": sum(len(table.columns) for table in tables.values()),
        "secondary_indexes": sum(len(table.indexes) for table in tables.values()),
        "foreign_keys": sum(len(table.foreign_keys) for table in tables.values()),
        "generated_columns": sum(
            column.generated is not None
            for table in tables.values()
            for column in table.columns
        ),
        "digest": contract_digest(include_legacy=include_legacy),
        "renderers": list(SUPPORTED_TARGETS),
        "execution_allowed": False,
        "external_write_performed": False,
    }


class StorageDialect:
    def __init__(self, engine: str):
        if engine not in SUPPORTED_TARGETS:
            raise ValueError("unsupported storage schema engine")
        self.engine = engine

    def quote(self, name: str) -> str:
        if not IDENTIFIER_RE.fullmatch(name):
            raise ValueError("invalid storage identifier")
        return f"[{physical(name)}]" if self.engine == "mssql" else f"`{name}`"

    def placeholder(self) -> str:
        return "%s"

    def pagination(self) -> str:
        if self.engine == "mssql":
            return "OFFSET %s ROWS FETCH NEXT %s ROWS ONLY"
        return "LIMIT %s OFFSET %s"

    def column_type(self, column: ColumnSchema) -> str:
        if column.generated:
            return "BIGINT"
        if column.kind == "integer":
            return "BIGINT"
        if column.kind == "boolean":
            return "BIT" if self.engine == "mssql" else "TINYINT(1)"
        if column.kind == "real":
            return "FLOAT(53)" if self.engine == "mssql" else "DOUBLE"
        if column.kind == "timestamp":
            return f"VARCHAR({column.max_length or 40})"
        if column.kind == "date":
            return f"CHAR({column.max_length or 10})"
        if column.kind in {"json", "text"}:
            return "NVARCHAR(MAX)" if self.engine == "mssql" else "LONGTEXT"
        length = column.max_length or 255
        return f"NVARCHAR({length})" if self.engine == "mssql" else f"VARCHAR({length})"

    def literal(self, value: Any) -> str:
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "1" if value else "0"
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        escaped = str(value).replace("'", "''")
        prefix = "N" if self.engine == "mssql" else ""
        return f"{prefix}'{escaped}'"

    def render_column(self, column: ColumnSchema) -> str:
        parts = [self.quote(column.name), self.column_type(column)]
        # Existing empty databases may have a case-insensitive default. Do not
        # ALTER DATABASE or let that default silently merge distinct SQLite keys.
        if self.engine == "mssql" and parts[1].startswith("NVARCHAR"):
            parts.append(f"COLLATE {MSSQL_CORE_COLLATION}")
        if column.generated == "identity" and self.engine == "mssql":
            parts.append("IDENTITY(1,1)")
        parts.append("NULL" if column.nullable else "NOT NULL")
        if column.generated == "identity" and self.engine == "mysql":
            parts.append("AUTO_INCREMENT")
        # MySQL versions differ on defaults for LONGTEXT. Repository adapters
        # must send JSON/text defaults explicitly on every write.
        if column.has_default and column.kind not in {"json", "text"}:
            parts.extend(("DEFAULT", self.literal(column.default)))
        return " ".join(parts)

    def create_table(self, name: str, table: PortableTable) -> str:
        q = self.quote
        parts = [self.render_column(column) for column in table.columns]
        parts.append(
            f"CONSTRAINT {q('pk_' + name)} PRIMARY KEY "
            f"({', '.join(q(column) for column in table.primary_key)})"
        )
        for index in table.indexes:
            if index.unique:
                parts.append(
                    f"CONSTRAINT {q(index.name)} UNIQUE "
                    f"({', '.join(q(column) for column in index.columns)})"
                )
        for number, foreign_key in enumerate(table.foreign_keys, 1):
            parts.append(
                f"CONSTRAINT {q(f'fk_{name}_{number}')} FOREIGN KEY "
                f"({', '.join(q(column) for column in foreign_key.columns)}) "
                f"REFERENCES {q(foreign_key.target_table)} "
                f"({', '.join(q(column) for column in foreign_key.target_columns)})"
            )
        statement = f"CREATE TABLE {q(name)} (\n  " + ",\n  ".join(parts) + "\n)"
        if self.engine == "mysql":
            statement += " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin"
        return statement + ";"

    def create_index(self, table_name: str, index: SecondaryIndex) -> str | None:
        if index.unique:
            return None
        return (
            f"CREATE INDEX {self.quote(index.name)} ON {self.quote(table_name)} "
            f"({', '.join(self.quote(column) for column in index.columns)});"
        )


def render_schema(engine: str, *, include_legacy=False) -> dict[str, Any]:
    tables = selected_tables(include_legacy=include_legacy)
    dialect = StorageDialect(engine)
    statements: list[str] = []
    application_defaults: list[dict[str, str]] = []
    generated: list[dict[str, str]] = []
    for name, table in TARGET_AUXILIARY_TABLES.items():
        statements.append(dialect.create_table(name, table))
    for name in tables:
        table = tables[name]
        statements.append(dialect.create_table(name, table))
        for column in table.columns:
            if column.has_default and column.kind in {"json", "text"}:
                application_defaults.append({"table": name, "column": column.name})
            if column.generated:
                generated.append({
                    "table": name,
                    "column": column.name,
                    "strategy": column.generated,
                })
        statements.extend(
            statement
            for index in table.indexes
            if (statement := dialect.create_index(name, index)) is not None
        )
    digest = hashlib.sha256("\n".join(statements).encode("utf-8")).hexdigest()
    return {
        "engine": engine,
        "contract_version": LEGACY_SCHEMA_CONTRACT_VERSION if include_legacy else SCHEMA_CONTRACT_VERSION,
        "contract_digest": contract_digest(include_legacy=include_legacy),
        "ddl_digest": digest,
        "table_count": len(tables),
        "auxiliary_table_count": len(TARGET_AUXILIARY_TABLES),
        "column_count": sum(len(table.columns) for table in tables.values()),
        "secondary_index_count": sum(len(table.indexes) for table in tables.values()),
        "foreign_key_count": sum(len(table.foreign_keys) for table in tables.values()),
        "statements": statements,
        "statement_count": len(statements),
        "copy_order": list(tables),
        "generated_columns": generated,
        "application_defaults_required": application_defaults,
        "placeholder": dialect.placeholder(),
        "pagination": dialect.pagination(),
        "execution_allowed": False,
        "external_write_performed": False,
    }


def migration_skeleton(engine: str, source_rows: dict[str, int], *, include_legacy=False) -> dict[str, Any]:
    tables = selected_tables(include_legacy=include_legacy)
    schema = render_schema(engine, include_legacy=include_legacy)
    missing_counts = sorted(set(tables) - set(source_rows))
    unexpected_counts = sorted(set(source_rows) - set(tables))
    normalized_rows: dict[str, int] = {}
    for name in sorted(set(source_rows) & set(tables)):
        count = int(source_rows[name])
        if count < 0:
            raise ValueError("source row counts must be non-negative")
        normalized_rows[name] = count
    return {
        "engine": engine,
        "contract_version": schema["contract_version"],
        "contract_digest": schema["contract_digest"],
        "ddl_digest": schema["ddl_digest"],
        "source_tables": len(normalized_rows),
        "source_row_count": sum(normalized_rows.values()),
        "source_rows": normalized_rows,
        "missing_source_counts": missing_counts,
        "unexpected_source_counts": unexpected_counts,
        "phases": [
            "exclusive-maintenance-lock",
            "empty-target-verification",
            "target-schema-create",
            "ordered-batch-copy",
            "generated-value-reseed",
            "row-count-and-content-fingerprint",
            "repository-regression",
            "atomic-runtime-switch",
            "rollback-drill",
        ],
        "ready_for_execution": False,
        "external_switch_available": False,
        "external_write_performed": False,
    }
