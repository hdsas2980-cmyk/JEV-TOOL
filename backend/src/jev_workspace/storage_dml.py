"""Portable business-storage DML planning with execution kept SQLite-only.

The module renders parameterized statements for the three planned storage
engines.  It deliberately separates planning from execution: MSSQL/MySQL
plans are evidence for adapter work and cannot be executed through this
module until the external migration gate is explicitly replaced.
"""
from __future__ import annotations

from .storage_names import physical

import re
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
SUPPORTED_ENGINES = ("sqlite", "mssql", "mysql")
BUSINESS_REPOSITORIES = frozenset({"kingdee", "attendance", "gateway"})
APPROVED_REPOSITORY_ENGINES = {
    "kingdee": frozenset(SUPPORTED_ENGINES),
    "attendance": frozenset(SUPPORTED_ENGINES),
    "gateway": frozenset(SUPPORTED_ENGINES),
}


class StorageDmlError(ValueError):
    """A storage plan or routing contract is invalid."""


class StorageExecutionBlocked(RuntimeError):
    """The requested engine is not permitted to execute business DML."""


class ConflictStrategy(StrEnum):
    ERROR = "error"
    IGNORE = "ignore"
    UPDATE = "update"


class GeneratedKeyStrategy(StrEnum):
    NONE = "none"
    RETURNING = "returning"
    OUTPUT_INSERTED = "output-inserted"
    CURSOR_LASTROWID = "cursor-lastrowid"


@dataclass(frozen=True)
class SqlStatement:
    sql: str
    params: tuple[Any, ...] = ()
    generated_key: GeneratedKeyStrategy = GeneratedKeyStrategy.NONE


@dataclass(frozen=True)
class TransactionPlan:
    engine: str
    begin: SqlStatement
    statements: tuple[SqlStatement, ...]
    commit_action: str = "commit"
    rollback_action: str = "rollback"
    execution_allowed: bool = False


def _tuple(values: Iterable[Any]) -> tuple[Any, ...]:
    return tuple(values)


class StorageDmlDialect:
    """Build bounded DB-API statements without opening a database."""

    def __init__(self, engine: str):
        if engine not in SUPPORTED_ENGINES:
            raise StorageDmlError("unsupported storage DML engine")
        self.engine = engine

    def quote(self, name: str) -> str:
        if not IDENTIFIER_RE.fullmatch(name):
            raise StorageDmlError("invalid storage identifier")
        if self.engine == "mssql":
            return f"[{physical(name)}]"
        if self.engine == "mysql":
            return f"`{name}`"
        return f'"{name}"'

    @property
    def placeholder(self) -> str:
        return "?" if self.engine == "sqlite" else "%s"

    def placeholders(self, count: int) -> str:
        if count < 1:
            raise StorageDmlError("at least one placeholder is required")
        return ", ".join(self.placeholder for _ in range(count))

    def insert(
        self,
        table: str,
        values: Mapping[str, Any],
        *,
        conflict: ConflictStrategy = ConflictStrategy.ERROR,
        conflict_columns: Sequence[str] = (),
        update_columns: Sequence[str] = (),
        returning: str | None = None,
    ) -> SqlStatement:
        if not values:
            raise StorageDmlError("insert values cannot be empty")
        q = self.quote
        columns = tuple(values)
        for column in columns:
            q(column)
        if returning is not None:
            q(returning)
        if conflict is not ConflictStrategy.ERROR and not conflict_columns:
            raise StorageDmlError("conflict columns are required")
        if conflict is ConflictStrategy.UPDATE and not update_columns:
            raise StorageDmlError("update columns are required")
        if not set(conflict_columns) <= set(columns) or not set(update_columns) <= set(columns):
            raise StorageDmlError("conflict and update columns must be inserted")

        prefix = "INSERT"
        if conflict is ConflictStrategy.IGNORE:
            if self.engine == "sqlite":
                prefix = "INSERT OR IGNORE"
            elif self.engine == "mysql":
                prefix = "INSERT IGNORE"

        column_sql = ", ".join(q(column) for column in columns)
        output = ""
        generated = GeneratedKeyStrategy.NONE
        if returning is not None and self.engine == "mssql":
            output = f" OUTPUT INSERTED.{q(returning)}"
            generated = GeneratedKeyStrategy.OUTPUT_INSERTED
        sql = (
            f"{prefix} INTO {q(table)} ({column_sql}){output} "
            f"VALUES ({self.placeholders(len(columns))})"
        )
        params = _tuple(values[column] for column in columns)

        if conflict is ConflictStrategy.IGNORE and self.engine == "mssql":
            predicate = " AND ".join(
                f"{q(column)} = {self.placeholder}" for column in conflict_columns
            )
            sql = f"IF NOT EXISTS (SELECT 1 FROM {q(table)} WHERE {predicate}) {sql}"
            params = _tuple(values[column] for column in conflict_columns) + params
        elif conflict is ConflictStrategy.UPDATE:
            if self.engine == "sqlite":
                sql += " ON CONFLICT (" + ", ".join(q(column) for column in conflict_columns) + ") DO UPDATE SET "
                sql += ", ".join(f"{q(column)} = excluded.{q(column)}" for column in update_columns)
            elif self.engine == "mysql":
                sql += " ON DUPLICATE KEY UPDATE "
                sql += ", ".join(f"{q(column)} = VALUES({q(column)})" for column in update_columns)
            else:
                assignments = ", ".join(
                    f"{q(column)} = {self.placeholder}" for column in update_columns
                )
                predicate = " AND ".join(
                    f"{q(column)} = {self.placeholder}" for column in conflict_columns
                )
                insert_sql = sql
                sql = f"UPDATE {q(table)} SET {assignments} WHERE {predicate}; IF @@ROWCOUNT = 0 {insert_sql}"
                params = (
                    _tuple(values[column] for column in update_columns)
                    + _tuple(values[column] for column in conflict_columns)
                    + params
                )

        if returning is not None:
            if self.engine == "sqlite":
                sql += f" RETURNING {q(returning)}"
                generated = GeneratedKeyStrategy.RETURNING
            elif self.engine == "mysql":
                generated = GeneratedKeyStrategy.CURSOR_LASTROWID
        return SqlStatement(sql, params, generated)

    def bulk_insert(self, table: str, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> tuple[SqlStatement, ...]:
        if not columns or not rows:
            raise StorageDmlError("bulk insert requires columns and rows")
        if any(len(row) != len(columns) for row in rows):
            raise StorageDmlError("bulk insert row width mismatch")
        return tuple(self.insert(table, dict(zip(columns, row, strict=True))) for row in rows)

    def update(
        self,
        table: str,
        values: Mapping[str, Any],
        where: Mapping[str, Any],
    ) -> SqlStatement:
        if not values or not where:
            raise StorageDmlError("bounded update requires values and predicates")
        q = self.quote
        assignments = ", ".join(f"{q(column)} = {self.placeholder}" for column in values)
        predicate = " AND ".join(f"{q(column)} = {self.placeholder}" for column in where)
        return SqlStatement(
            f"UPDATE {q(table)} SET {assignments} WHERE {predicate}",
            _tuple(values.values()) + _tuple(where.values()),
        )

    def delete(self, table: str, where: Mapping[str, Any]) -> SqlStatement:
        if not where:
            raise StorageDmlError("bounded delete requires predicates")
        q = self.quote
        predicate = " AND ".join(f"{q(column)} = {self.placeholder}" for column in where)
        return SqlStatement(f"DELETE FROM {q(table)} WHERE {predicate}", _tuple(where.values()))

    def update_in(
        self,
        table: str,
        values: Mapping[str, Any],
        *,
        in_column: str,
        in_values: Sequence[Any],
        coalesce_columns: Sequence[str] = (),
    ) -> SqlStatement:
        if not values or not in_values:
            raise StorageDmlError("bounded IN update requires values and members")
        if not set(coalesce_columns) <= set(values):
            raise StorageDmlError("coalesce columns must be updated")
        q = self.quote
        assignments = []
        for column in values:
            if column in coalesce_columns:
                assignments.append(
                    f"{q(column)} = COALESCE({self.placeholder}, {q(column)})"
                )
            else:
                assignments.append(f"{q(column)} = {self.placeholder}")
        sql = (
            f"UPDATE {q(table)} SET {', '.join(assignments)} "
            f"WHERE {q(in_column)} IN ({self.placeholders(len(in_values))})"
        )
        return SqlStatement(sql, _tuple(values.values()) + _tuple(in_values))

    def select_page(
        self,
        table: str,
        columns: Sequence[str],
        *,
        order_by: Sequence[tuple[str, str]],
        limit: int,
        offset: int = 0,
        where: Mapping[str, Any] | None = None,
    ) -> SqlStatement:
        if not columns or not order_by or limit < 1 or offset < 0:
            raise StorageDmlError("invalid pagination contract")
        q = self.quote
        directions = []
        for column, direction in order_by:
            direction = direction.upper()
            if direction not in {"ASC", "DESC"}:
                raise StorageDmlError("invalid sort direction")
            directions.append(f"{q(column)} {direction}")
        predicates = where or {}
        sql = f"SELECT {', '.join(q(column) for column in columns)} FROM {q(table)}"
        params = _tuple(predicates.values())
        if predicates:
            sql += " WHERE " + " AND ".join(
                f"{q(column)} = {self.placeholder}" for column in predicates
            )
        sql += " ORDER BY " + ", ".join(directions)
        if self.engine == "mssql":
            sql += f" OFFSET {self.placeholder} ROWS FETCH NEXT {self.placeholder} ROWS ONLY"
            params += (offset, limit)
        else:
            sql += f" LIMIT {self.placeholder} OFFSET {self.placeholder}"
            params += (limit, offset)
        return SqlStatement(sql, params)

    def transaction(self, statements: Sequence[SqlStatement], *, write: bool = True) -> TransactionPlan:
        if not statements:
            raise StorageDmlError("transaction requires statements")
        if self.engine == "sqlite":
            begin = "BEGIN IMMEDIATE" if write else "BEGIN"
        elif self.engine == "mssql":
            begin = "BEGIN TRANSACTION"
        else:
            begin = "START TRANSACTION"
        return TransactionPlan(
            engine=self.engine,
            begin=SqlStatement(begin),
            statements=tuple(statements),
            execution_allowed=self.engine == "sqlite",
        )

    def generated_value_copy(
        self,
        table: str,
        identity_column: str,
        statement: SqlStatement,
        high_water: int,
    ) -> TransactionPlan:
        if high_water < 0:
            raise StorageDmlError("generated high-water mark must be non-negative")
        q = self.quote
        if self.engine == "mssql":
            statements = (
                SqlStatement(f"SET IDENTITY_INSERT {q(table)} ON"),
                statement,
                SqlStatement(f"SET IDENTITY_INSERT {q(table)} OFF"),
                SqlStatement(f"DBCC CHECKIDENT ({q(table)}, RESEED, {self.placeholder})", (high_water,)),
            )
        elif self.engine == "mysql":
            statements = (statement, SqlStatement(
                f"ALTER TABLE {q(table)} AUTO_INCREMENT = {self.placeholder}",
                (high_water + 1,),
            ))
        else:
            statements = (statement, SqlStatement(
                "INSERT INTO sqlite_sequence(name, seq) VALUES(?, ?) "
                "ON CONFLICT(name) DO UPDATE SET seq=MAX(seq, excluded.seq)",
                (table, high_water),
            ))
        self.quote(identity_column)
        return self.transaction(statements)

    def is_unique_violation(self, error: BaseException) -> bool:
        if self.engine == "sqlite":
            return isinstance(error, sqlite3.IntegrityError) and any(
                token in str(error).casefold() for token in ("unique", "primary key")
            )
        tokens = " ".join(str(value) for value in getattr(error, "args", (error,))).casefold()
        if self.engine == "mssql":
            return any(code in tokens for code in ("2601", "2627"))
        return "1062" in tokens or "duplicate entry" in tokens


def execute_plan(
    connection: Any,
    plan: TransactionPlan,
    *,
    approved_external_engine: str | None = None,
) -> list[Any]:
    """Execute one approved plan and guarantee rollback on every failure.

    External execution is deliberately explicit: callers must name the exact
    approved engine after schema and repository acceptance.  This prevents a
    connection object alone from bypassing the all-repository runtime gate.
    """
    allowed = plan.engine == "sqlite" and plan.execution_allowed
    if plan.engine in {"mssql", "mysql"}:
        allowed = approved_external_engine == plan.engine
    if not allowed:
        raise StorageExecutionBlocked("business DML execution is not approved for this engine")
    cursor = connection.cursor()
    results: list[Any] = []
    try:
        # pymssql with autocommit=False already opens a transaction before the
        # first statement.  Sending an additional BEGIN increments @@TRANCOUNT;
        # one commit would then leave the outer transaction uncommitted and a
        # later close would roll it back.  SQLite/MySQL still need explicit begin.
        if plan.engine != "mssql":
            cursor.execute(plan.begin.sql, plan.begin.params)
        for statement in plan.statements:
            cursor.execute(statement.sql, statement.params)
            if statement.generated_key in {
                GeneratedKeyStrategy.RETURNING,
                GeneratedKeyStrategy.OUTPUT_INSERTED,
            }:
                row = cursor.fetchone()
                results.append(None if row is None else row[0])
            elif statement.generated_key is GeneratedKeyStrategy.CURSOR_LASTROWID:
                results.append(cursor.lastrowid)
            else:
                results.append(None)
        connection.commit()
        return results
    except BaseException:
        connection.rollback()
        raise
    finally:
        cursor.close()


def execute_sqlite_plan(connection: Any, plan: TransactionPlan) -> list[Any]:
    """Backward-compatible SQLite-only execution entrypoint."""
    return execute_plan(connection, plan)


def require_repository_engine(repository: str, engine: str) -> str:
    """Fail closed instead of silently routing an unsupported repository to SQLite."""
    if repository not in BUSINESS_REPOSITORIES:
        raise StorageDmlError("unknown business repository")
    if engine not in SUPPORTED_ENGINES:
        raise StorageDmlError("unsupported business storage engine")
    if engine != "sqlite":
        raise StorageExecutionBlocked(
            f"{repository} repository has no approved {engine} runtime adapter"
        )
    return engine


def runtime_route_plan(
    requested_engine: str,
    repository_engines: Mapping[str, frozenset[str]] | None = None,
    *,
    external_switch_enabled: bool = False,
) -> dict[str, Any]:
    """Describe one all-or-nothing runtime route without selecting a fallback."""
    if requested_engine not in SUPPORTED_ENGINES:
        raise StorageDmlError("unsupported business storage engine")
    support = repository_engines or APPROVED_REPOSITORY_ENGINES
    missing_repositories = sorted(
        repository
        for repository in BUSINESS_REPOSITORIES
        if requested_engine not in support.get(repository, frozenset())
    )
    blockers = []
    if missing_repositories:
        blockers.append("repository-adapters")
    if requested_engine != "sqlite" and not external_switch_enabled:
        blockers.append("external-switch-disabled")
    approved = not blockers
    return {
        "requested_engine": requested_engine,
        "selected_engine": requested_engine if approved else None,
        "fallback_engine": None,
        "approved": approved,
        "missing_repositories": missing_repositories,
        "blockers": blockers,
    }
