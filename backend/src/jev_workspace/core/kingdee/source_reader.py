"""Bounded SQL Server reads. No user-provided SQL or source writes are accepted."""

from __future__ import annotations
from jev_workspace import mssql_tls
from jev_workspace.db_drivers import mssql_connect

import base64
import ctypes
import logging
import os
import re
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from typing import Any

from jev_workspace.core.integrations.execution_scope import measured


class SourceRecordLookupError(ValueError):
    """A safe, structured failure while resolving one source record."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        lookup_field: str,
        canonical_key: str,
        match_count: int,
    ) -> None:
        super().__init__(message)
        self.code = code
        # ``configured_key`` is retained as a response compatibility alias for
        # the field used by the incoming selector.  The canonical source key is
        # reported separately so callers can distinguish lookup from identity.
        self.lookup_field = lookup_field
        self.configured_key = lookup_field
        self.canonical_key = canonical_key
        self.match_count = match_count


def identifier(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[\w\u4e00-\u9fff][\w\u4e00-\u9fff $-]{0,127}", value):
        raise ValueError("库、表或字段名无效；只支持独立标识符，不接受 SQL。")
    return f"[{value}]"


def protect_secret(value: str, *, decrypt: bool = False) -> str:
    """Windows current-user DPAPI; never silently fall back to plaintext."""
    if not value:
        return ""
    if os.name != "nt":
        raise ValueError("来源密码加密存储需要 Windows DPAPI。")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_char))]

    raw = base64.b64decode(value, validate=True) if decrypt else value.encode("utf-8")
    buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = Blob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    operation.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Blob)]
    operation.restype = ctypes.c_int
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ValueError("来源密码加解密失败，请使用原 Windows 账户或重新输入密码。")
    try:
        output = ctypes.string_at(result.data, result.size)
        return output.decode("utf-8") if decrypt else base64.b64encode(output).decode("ascii")
    finally:
        kernel32.LocalFree(result.data)


_read_scope = ContextVar("sql_read_scope", default=None)


class SqlServerReader:
    """Request-scoped transport reuse; separate reads never share a transaction."""

    def __init__(self, store=None):
        self.store = store

    @contextmanager
    def execution_scope(self):
        with ExitStack() as stack:
            token = _read_scope.set((stack, {}))
            try:
                yield
            finally:
                _read_scope.reset(token)

    @contextmanager
    def connection(self, source: dict):
        scope = _read_scope.get()
        if scope is None:
            with self._open_connection(source) as connection:
                yield connection
            return
        from jev_workspace.core.kingdee.mapping import fingerprint
        stack, connections = scope
        key = (id(self), fingerprint(source))
        if key not in connections:
            connections[key] = stack.enter_context(self._open_connection(source))
        connection = connections[key]
        try:
            yield connection
        finally:
            # Reuse transport, NOT a transaction snapshot or source locks.
            connection.rollback()

    @contextmanager
    def _open_connection(self, source: dict):
        try:
            import pymssql
        except ImportError:
            raise ValueError("未安装 SQL Server 连接组件，请运行项目安装脚本更新依赖。") from None
        from jev_workspace.integration_credentials import credential
        password = credential(self.store, 'source', source.get('password_encrypted', ''), decrypt=True)
        connection = None
        try:
            connection = mssql_connect(
                server=source["server"], port=int(source["port"]),
                user=source["username"], password=password, database=source["database"],
                login_timeout=5, timeout=10, charset="UTF-8", as_dict=True,
                # FreeTDS 7.4 cannot negotiate with the SQL Server 2012 source
                # used by the current read-only deployment.  Keep the protocol
                # explicit/configurable, but use the broadly compatible 7.0
                # default for sources created before a protocol was recorded.
                **mssql_tls.source_options(source.get("tds_version")), read_only=True,
                appname="Jev read-only source", autocommit=False,
            )
            yield connection
        except pymssql.Error:
            # Driver diagnostics may contain server/login/connection secrets.
            raise ValueError("来源读取失败，请检查网络、只读账号、TDS 版本及表字段配置。") from None
        finally:
            if connection is not None:
                try:
                    connection.close()  # rollback only; never commit source transactions
                except pymssql.Error:
                    # Cleanup after a successful target Save must not turn it into
                    # an apparent delivery failure. Do not log driver diagnostics.
                    logging.getLogger(__name__).warning("source connection cleanup failed")

    def databases(self, source: dict) -> list[str]:
        """Discover accessible online user databases, without accepting SQL input."""
        with self.connection(source) as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT TOP (1000) name FROM sys.databases "
                "WHERE state = 0 AND database_id > 4 AND HAS_DBACCESS(name) = 1 ORDER BY name"
            )
            return [row["name"] for row in cursor.fetchall()]

    def tables(self, source: dict) -> list[dict]:
        with self.connection(source) as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT TOP (1000) TABLE_SCHEMA AS [schema], TABLE_NAME AS [table], "
                "CASE WHEN TABLE_TYPE='VIEW' THEN 'view' ELSE 'table' END AS [kind] "
                "FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE IN ('BASE TABLE', 'VIEW') "
                "ORDER BY TABLE_SCHEMA, TABLE_NAME"
            )
            return cursor.fetchall()

    def columns(self, source: dict, schema: str, table: str) -> list[dict]:
        identifier(schema)
        identifier(table)
        with self.connection(source) as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT COLUMN_NAME AS [name], DATA_TYPE AS [type], IS_NULLABLE AS [nullable] "
                "FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
                "ORDER BY ORDINAL_POSITION", (schema, table),
            )
            return cursor.fetchall()

    def key_candidates(self, source: dict, schema: str, table: str) -> list[dict]:
        """Read primary/unique index candidates without reading business rows."""
        identifier(schema)
        identifier(table)
        with self.connection(source) as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT i.name AS [index_name], i.is_primary_key AS [is_primary_key],
                       i.is_unique AS [is_unique],
                       STUFF((
                           SELECT ',' + c2.name
                           FROM sys.index_columns ic2
                           JOIN sys.columns c2 ON c2.object_id=ic2.object_id
                                               AND c2.column_id=ic2.column_id
                           WHERE ic2.object_id=i.object_id AND ic2.index_id=i.index_id
                             AND ic2.key_ordinal > 0
                           ORDER BY ic2.key_ordinal
                           FOR XML PATH(''), TYPE
                       ).value('.', 'nvarchar(max)'), 1, 1, '') AS [columns]
                FROM sys.tables t
                JOIN sys.schemas s ON s.schema_id=t.schema_id
                JOIN sys.indexes i ON i.object_id=t.object_id
                WHERE s.name=%s AND t.name=%s AND i.index_id > 0
                  AND (i.is_primary_key=1 OR i.is_unique=1)
                ORDER BY i.is_primary_key DESC, i.is_unique DESC, i.name
                """, (schema, table),
            )
            return cursor.fetchall()

    def find_key(self, source: dict, *, schema: str, table: str, key: str,
                 record_id: str | None = None, business_field: str | None = None,
                 business_no: str | None = None) -> str:
        """Resolve the configured stable key from an explicit trigger field.

        ``record_id`` always addresses the source table's ``RecordID`` column.
        It must not silently switch to the configured stable key: a table may
        legitimately use another primary key (for example ``uGroupID``) while
        still exposing ``RecordID`` as the external trigger handle.
        """
        identifier(schema); identifier(table); identifier(key)
        if business_field:
            identifier(business_field)
        if record_id is None and business_no is None:
            raise ValueError("至少提供来源 RecordID 或业务单号。")
        clauses = []
        params = []
        lookup_fields = []
        if record_id is not None:
            clauses.append(f"{identifier('RecordID')}=%s")
            params.append(str(record_id))
            lookup_fields.append("RecordID")
        if business_no is not None:
            if not business_field:
                raise ValueError("当前任务未配置受控业务单号字段。")
            clauses.append(f"{identifier(business_field)}=%s")
            params.append(str(business_no))
            lookup_fields.append(business_field)
        lookup_field = " + ".join(lookup_fields)
        with self.connection(source) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT TOP (2) {identifier(key)} AS [record_key] FROM "
                f"{identifier(schema)}.{identifier(table)} WHERE " + " AND ".join(clauses),
                tuple(params),
            )
            rows = cursor.fetchall()
        if not rows:
            raise SourceRecordLookupError(
                "source_record_not_found",
                f"来源记录不存在；触发字段为 {lookup_field}，稳定唯一键为 {key}。",
                lookup_field=lookup_field,
                canonical_key=key,
                match_count=0,
            )
        if len(rows) > 1:
            raise SourceRecordLookupError(
                "source_record_not_unique",
                f"来源记录不唯一；触发字段 {lookup_field} 命中多条，稳定唯一键为 {key}。",
                lookup_field=lookup_field,
                canonical_key=key,
                match_count=len(rows),
            )
        value = rows[0].get("record_key")
        if value is None:
            raise ValueError("来源主键为空，禁止触发。")
        return str(value)

    @staticmethod
    def _rows(cursor: Any, spec: dict, fields: list[str], *, key=None, limit=51) -> list[dict]:
        columns = ", ".join(identifier(field) for field in sorted(set(fields)))
        sql = (f"SELECT TOP ({int(limit)}) {columns} FROM "
               f"{identifier(spec['schema'])}.{identifier(spec['table'])}")
        params = ()
        if key is not None:
            sql += f" WHERE {identifier(spec['key'])}=%s"
            params = (key,)
        sql += " ORDER BY " + identifier(spec.get("order") or spec["key"])
        cursor.execute(sql, params)
        return cursor.fetchall()

    def sample(self, source: dict, spec: dict, fields: list[str]) -> list[dict]:
        with self.connection(source) as connection, connection.cursor() as cursor:
            return self._rows(cursor, spec, fields, limit=50)

    @measured("source_query")
    def integration_sample(self, source: dict, plan) -> list[dict]:
        """Only accept plans produced by the metadata-validated integration planner."""
        from jev_workspace.core.integrations.preview import ReadPlan

        if not isinstance(plan, ReadPlan):
            raise ValueError("预览必须使用受控只读计划。")  # noqa: TRY004 - user-facing configuration error
        with self.connection(source) as connection, connection.cursor() as cursor:
            cursor.execute(plan.sql, plan.params)
            rows = cursor.fetchmany(plan.limit + 1)
            return [{field: row[f"c{index}"] for index, field in enumerate(plan.fields)} for row in rows]

    def record(self, source: dict, mapping: dict, record_id: str, fields: dict) -> tuple:
        with self.connection(source) as connection, connection.cursor() as cursor:
            # Prevent a header and its detail from changing between the two SELECTs.
            # Locks last only for this bounded read; close rolls back immediately.
            cursor.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
            header = self._rows(cursor, mapping["header"], fields["header"], key=record_id, limit=2)
            if len(header) != 1:
                raise ValueError("来源主键必须唯一且存在，本次未获取唯一记录。")
            details = []
            if mapping.get("detail"):
                details = self._rows(
                    cursor, mapping["detail"], fields["detail"], key=record_id, limit=501,
                )
                if not details or len(details) > 500:
                    raise ValueError("来源明细为空或超过 500 行，已阻止部分单据投递。")
            return header[0], details
