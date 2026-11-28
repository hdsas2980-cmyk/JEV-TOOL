"""Gateway metadata and audit-log DML plans."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from jev_workspace.storage_dml import SqlStatement, StorageDmlDialect


class GatewayDmlPlan:
    def __init__(self, engine: str):
        self.dialect = StorageDmlDialect(engine)

    @property
    def engine(self) -> str:
        return self.dialect.engine

    def update_object(self, kind: str, key: str, payload: str) -> SqlStatement:
        return self.dialect.update(
            "gateway_objects", {"payload": payload}, {"kind": kind, "id": key}
        )

    def insert_object(
        self, kind: str, key: str, payload: str, sequence: int
    ) -> SqlStatement:
        return self.dialect.insert("gateway_objects", {
            "kind": kind,
            "id": key,
            "payload": payload,
            "sequence": sequence,
        })

    def delete_object(self, kind: str, key: str) -> SqlStatement:
        return self.dialect.delete("gateway_objects", {"kind": kind, "id": key})

    def insert_log(self, values: Mapping[str, Any]) -> SqlStatement:
        return self.dialect.insert("gateway_logs", values)

    def update_log(self, log_id: int, values: Mapping[str, Any]) -> SqlStatement:
        return self.dialect.update("gateway_logs", values, {"id": log_id})

    def retention(self, limit: int = 2000) -> SqlStatement:
        if limit < 1:
            raise ValueError("gateway retention must be positive")
        q = self.dialect.quote
        mark = self.dialect.placeholder
        if self.engine == "mssql":
            sql = (
                f"DELETE FROM {q('gateway_logs')} WHERE {q('id')} NOT IN "
                f"(SELECT TOP ({mark}) {q('id')} FROM {q('gateway_logs')} "
                f"ORDER BY {q('id')} DESC)"
            )
        elif self.engine == "mysql":
            # MySQL rejects LIMIT directly inside an IN subquery that reads the
            # deletion target.  A derived table materializes the retained IDs.
            sql = (
                f"DELETE FROM {q('gateway_logs')} WHERE {q('id')} NOT IN "
                f"(SELECT {q('id')} FROM (SELECT {q('id')} FROM {q('gateway_logs')} "
                f"ORDER BY {q('id')} DESC LIMIT {mark}) AS retained)"
            )
        else:
            sql = (
                f"DELETE FROM {q('gateway_logs')} WHERE {q('id')} NOT IN "
                f"(SELECT {q('id')} FROM {q('gateway_logs')} "
                f"ORDER BY {q('id')} DESC LIMIT {mark})"
            )
        return SqlStatement(sql, (limit,))

    def log_transaction(
        self, statement: SqlStatement, *, retention: int = 2000
    ):
        return self.dialect.transaction((statement, self.retention(retention)))
