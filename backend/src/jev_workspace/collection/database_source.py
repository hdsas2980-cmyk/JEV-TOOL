"""Read-only database source metadata and bounded typed row reads.

Uses shared drivers. Table reads and explicit bounded SELECT query contracts;
no source DDL, source DML or configuration changes. SQL Server read_only is routing intent, not a substitute for SELECT-only
account permissions; use a least-privileged database principal.
"""
import hashlib
import json
from contextlib import closing, contextmanager, suppress
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from ipaddress import ip_address
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from jev_workspace import mssql_tls
from ..db_drivers import mssql_connect, mysql_connect, mysql_ssl_context
from .contracts import Contract, DatabaseSource, Identifier
from .database_reader import page_query, quote_identifier


class DatabaseConnection(Contract):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False, hide_input_in_errors=True)
    name: str = Field(min_length=1, max_length=100)
    engine: Literal["sqlite", "mssql", "mysql"]
    host: str = Field(default="", max_length=64)
    port: int = Field(default=0, ge=0, le=65535, strict=True)
    database: Identifier = "main"
    file_path: str = Field(default="", max_length=2048)
    username: str = Field(default="", max_length=128)
    password: str | None = Field(default=None, max_length=2048, repr=False)
    tls_ca: str = Field(default="", max_length=1024)
    tls_mode: Literal["verify", "local-encrypted"] = "verify"
    tls_server_name: str = Field(default="", max_length=253)

    @model_validator(mode="after")
    def address(self):
        if self.engine == "sqlite":
            path = Path(self.file_path)
            if not path.is_absolute() or str(path).startswith(("\\\\", "//")) or path.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
                raise ValueError("SQLite来源须指定本机已有数据库文件的绝对路径（.db/.sqlite/.sqlite3）。")
            if self.database != "main" or self.host or self.port or self.username or self.password or self.tls_ca or self.tls_server_name or self.tls_mode != "verify":
                raise ValueError("SQLite来源仅接受文件路径，不使用网络账号、TLS或其他命名空间。")
            resolved = path.resolve()
            if str(resolved).startswith(("\\\\", "//")) or any(":" in part for part in resolved.parts[1:]):
                raise ValueError("SQLite来源仅允许本机普通文件，不接受网络路径或备用数据流。")
            self.file_path = str(resolved)
            return self
        if self.file_path or not self.host or not self.username or "database" not in self.model_fields_set:
            raise ValueError("网络数据库来源需要主机和账号，不接受SQLite文件路径。")
        try:
            address = ip_address(self.host)
        except ValueError:
            raise ValueError("来源连接当前使用明确IP地址，避免解析漂移。") from None
        if address.is_unspecified or address.is_multicast or address.is_link_local or address.is_reserved and not address.is_loopback:
            raise ValueError("来源地址不允许未指定、组播、链路本地或保留IP。")
        self.host = str(address)
        from ..mssql_tls import validate_policy
        if self.engine == "mssql":
            validate_policy(self.host, self.tls_mode, self.tls_ca, self.tls_server_name)
        elif self.tls_mode != "verify" or self.tls_server_name:
            raise ValueError("MySQL来源不接受SQL Server证书策略参数。")
        if self.engine == "mysql" and not self.tls_ca:
            raise ValueError("MySQL来源必须指定TLS CA证书。")
        return self


class DatabaseReadError(ValueError):
    pass


class DatabaseReader:
    def __init__(self, profile, password):
        self.profile = DatabaseConnection.model_validate(profile)
        self.password = password
        self.engine = self.profile.engine

    @contextmanager
    def connect(self):
        p = self.profile
        db = None
        try:
            if self.engine == "sqlite":
                from .sqlite_source import open_readonly
                db = open_readonly(p.file_path)
            elif self.engine == "mssql":
                db = mssql_connect(server=p.host, port=p.port or 1433, user=p.username, password=self.password,
                    database=p.database, charset="UTF-8", login_timeout=5, timeout=10, autocommit=False,
                    **mssql_tls.encrypted_options(), read_only=True, appname="JEV collection readonly",
                    tls_ca=p.tls_ca, tls_mode=p.tls_mode, tls_server_name=p.tls_server_name)
            else:
                db = mysql_connect(host=p.host, port=p.port or 3306, user=p.username, password=self.password,
                    database=p.database, charset="utf8mb4", connect_timeout=5, read_timeout=10,
                    write_timeout=10, autocommit=False, local_infile=False,
                    ssl=mysql_ssl_context({"JEV_STORAGE_HOST": p.host, "JEV_STORAGE_TLS_CA": p.tls_ca}))
                with closing(db.cursor()) as cursor:
                    cursor.execute("SET TRANSACTION READ ONLY")
            yield db
        except DatabaseReadError:
            raise
        except Exception:  # noqa: BLE001 - all driver errors sanitized, no source data or credentials
            raise DatabaseReadError("数据库来源读取失败，请核对网络、TLS、只读账号权限和表结构；未执行来源写入。") from None
        finally:
            if db is not None:
                # Cleanup errors must not expose driver credentials or replace a
                # safe execution error. No source transaction ever commits.
                with suppress(Exception):
                    db.rollback()
                with suppress(Exception):
                    db.close()

    def test(self):
        with self.connect() as db, closing(db.cursor()) as cursor:
            cursor.execute("SELECT 1")
            assert cursor.fetchone()[0] == 1
        return {"connected": True, "message": "来源连接成功；仅SELECT测试，未修改来源。请使用仅SELECT权限的专用账号。"}

    def tables(self):
        if self.engine == "sqlite":
            from .sqlite_source import tables
            with self.connect() as db:
                return tables(db)
        with self.connect() as db, closing(db.cursor()) as cursor:
            if self.engine == "mssql":
                cursor.execute("SELECT TOP (301) TABLE_SCHEMA,TABLE_NAME,TABLE_TYPE FROM INFORMATION_SCHEMA.TABLES ORDER BY TABLE_SCHEMA,TABLE_NAME")
            else:
                cursor.execute("SELECT TABLE_SCHEMA,TABLE_NAME,TABLE_TYPE FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_SCHEMA,TABLE_NAME LIMIT 301")
            rows = cursor.fetchall()
        return {"items": [{"namespace": r[0], "table": r[1], "kind": r[2]} for r in rows[:300]], "truncated": len(rows) > 300}

    def describe(self, namespace, table):
        if self.engine == "sqlite":
            from .sqlite_source import describe
            with self.connect() as db:
                return describe(db, namespace, table)
        namespace = namespace or ("dbo" if self.engine == "mssql" else self.profile.database)
        quote_identifier(namespace, self.engine)
        quote_identifier(table, self.engine)
        with self.connect() as db, closing(db.cursor()) as cursor:
            if self.engine == "mysql":
                cursor.execute("SELECT DATABASE()")
                selected_database = cursor.fetchone()[0]
                if namespace not in {self.profile.database, selected_database}:
                    raise DatabaseReadError("来源库与配置不一致，不允许跨库读取。")
                namespace = selected_database
            cursor.execute("SELECT COLUMN_NAME,DATA_TYPE,IS_NULLABLE,CHARACTER_MAXIMUM_LENGTH,NUMERIC_PRECISION,NUMERIC_SCALE,COLLATION_NAME,DATETIME_PRECISION FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION", (namespace, table))
            columns = [{"name": r[0], "type": r[1].lower(), "nullable": r[2] == "YES", "length": r[3],
                        "precision": r[4], "scale": r[5], "collation": r[6], "datetime_precision": r[7]} for r in cursor.fetchall()]
            if not columns or len(columns) > 512:
                raise DatabaseReadError("来源表不存在、权限不足或字段过多。")
            if self.engine == "mssql":
                cursor.execute("SELECT i.name,c.name,ic.key_ordinal FROM sys.indexes i JOIN sys.tables t ON i.object_id=t.object_id JOIN sys.schemas s ON t.schema_id=s.schema_id JOIN sys.index_columns ic ON i.object_id=ic.object_id AND i.index_id=ic.index_id JOIN sys.columns c ON ic.object_id=c.object_id AND ic.column_id=c.column_id WHERE s.name=%s AND t.name=%s AND i.is_unique=1 AND i.is_disabled=0 AND i.has_filter=0 AND ic.key_ordinal>0 ORDER BY i.name,ic.key_ordinal", (namespace, table))
            else:
                cursor.execute("SELECT INDEX_NAME,COLUMN_NAME,SEQ_IN_INDEX,SUB_PART FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s AND NON_UNIQUE=0 ORDER BY INDEX_NAME,SEQ_IN_INDEX", (namespace, table))
            indexes = {}
            excluded = set()
            for entry in cursor.fetchall():
                index, column = entry[:2]
                if column is None or self.engine == "mysql" and entry[3] is not None:
                    excluded.add(index)
                indexes.setdefault(index, []).append(column)
            indexes = {name: fields for name, fields in indexes.items() if name not in excluded}
        result = {"namespace": namespace, "table": table, "columns": columns, "unique_keys": list(indexes.values())}
        result["fingerprint"] = hashlib.sha256(json.dumps(result, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        return result

    def describe_query(self, query):
        from .sql_query import discover
        return discover(self, query)

    def validate(self, spec: DatabaseSource):
        if spec.query is not None:
            from .sql_query import validate
            return validate(self, spec)
        metadata = self.describe(spec.namespace, spec.table)
        columns = {c["name"]: c for c in metadata["columns"]}
        if not set(spec.columns) <= columns.keys() or spec.key_fields not in metadata["unique_keys"]:
            raise DatabaseReadError("来源字段或唯一键与真实元数据不一致；视图/无唯一索引来源暂不支持可靠分页。")
        # Exact identity must not disagree with case/accent/PAD SPACE collation.
        # Until a source-native identity codec is implemented, reject text keys
        # rather than insert a second target row after a case-only key update.
        identity_types = {"int", "bigint", "smallint", "tinyint", "decimal", "numeric", "date"}
        if self.engine == "sqlite":
            identity_types = {"int"}
        for name in spec.key_fields:
            if columns[name]["type"] not in identity_types:
                raise DatabaseReadError("当前稳定唯一键仅支持整数、精确小数或日期；字符串排序规则与时间精度身份尚未开放，请选择数值唯一键。")
        for name in spec.columns:
            column = columns[name]
            if column["type"] in {"binary", "varbinary", "image", "blob", "tinyblob", "mediumblob", "longblob", "geometry", "geography"} or self.engine == "mssql" and column["type"] in {"timestamp", "rowversion"}:
                raise DatabaseReadError("所选字段包含未支持的二进制或空间类型，请调整字段范围。")
            if (column.get("datetime_precision") or 0) > 6:
                raise DatabaseReadError("所选时间字段精度超过微秒，当前驱动契约不能无损读取；请使用经确认的兼容来源表。")
        order = spec.cursor_fields if spec.mode == "incremental" else spec.key_fields
        safe_cursor_types = {"int", "bigint", "smallint", "tinyint", "decimal", "numeric", "date", "datetime", "datetime2", "timestamp", "char", "varchar", "nchar", "nvarchar", "uniqueidentifier"}
        if self.engine == "sqlite":
            safe_cursor_types = {"int"}
        # Comparisons execute in the source collation; its metadata is fingerprinted.
        for name in order:
            column = columns[name]
            if column["nullable"] or column["type"] not in safe_cursor_types:
                raise DatabaseReadError("排序/水位字段须为非空可稳定排序的整数、精确小数、字符串或日期时间。")
            if self.engine == "mssql" and column["type"] == "timestamp":
                raise DatabaseReadError("SQL Server timestamp为rowversion二进制，不是日期时间；当前未开放该游标。")
        if spec.mode == "incremental" and not spec.acknowledge_polling_limits:
            raise DatabaseReadError("增量轮询需明确确认：水位必须随更新单调推进，不能自动识别删除或回填旧水位。")
        if spec.schema_fingerprint != metadata["fingerprint"]:
            raise DatabaseReadError("来源结构已变化或尚未确认，请重新发现字段、核对映射并保存草稿。")
        return metadata

    def read_page(self, spec, after=None, through=None):
        if spec.query is not None:
            from .sql_query import page
            query = page(self, spec, after=after, through=through)
        else:
            query = page_query(spec, self.engine, after=after, through=through)
        with self.connect() as db, closing(db.cursor()) as cursor:
            cursor.execute(query.sql, query.parameters)
            if self.engine == "sqlite" or spec.query is not None:
                from .sqlite_source import bounded_rows
                rows = bounded_rows(cursor, spec.batch_size)
            else:
                rows = cursor.fetchmany(spec.batch_size + 1)
            if len(rows) > spec.batch_size:
                raise DatabaseReadError("来源返回超过分页上限。")
            result = [dict(zip(spec.columns, row, strict=True)) for row in rows]
            if spec.query is not None:
                from .sql_query import validate_row
                for row in result:
                    validate_row(spec.query, row, self.engine)
            if self.engine == "sqlite":
                from .sqlite_source import validate_values
                for row in result:
                    validate_values(spec, row)
            return result

    def upper_bound(self, spec):
        if spec.query is not None:
            from .sql_query import page, validate_row
            query = page(self, spec, upper=True)
            with self.connect() as db, closing(db.cursor()) as cursor:
                cursor.execute(query.sql, query.parameters)
                row = cursor.fetchone()
            if row:
                validate_row(spec.query, dict(zip(query.ordered_fields, row, strict=True)), self.engine)
            return list(row) if row is not None else None
        fields = spec.cursor_fields if spec.mode == "incremental" else spec.key_fields
        table = quote_identifier(spec.table, self.engine)
        namespace = spec.namespace or ("dbo" if self.engine == "mssql" else self.profile.database)
        table = quote_identifier(namespace, self.engine) + "." + table
        quoted = [quote_identifier(name, self.engine) for name in fields]
        sql = "SELECT " + ("TOP (1) " if self.engine == "mssql" else "") + ",".join(quoted) + " FROM " + table + " ORDER BY " + ",".join(name + " DESC" for name in quoted) + (" LIMIT 1" if self.engine != "mssql" else "")
        with self.connect() as db, closing(db.cursor()) as cursor:
            cursor.execute(sql)
            row = cursor.fetchone()
        if row and self.engine == "sqlite":
            from .sqlite_source import validate_values
            validate_values(spec, dict(zip(fields, row, strict=True)))
        return list(row) if row else None


def checkpoint_encode(values):
    if values is None:
        return None
    result = []
    for value in values:
        if isinstance(value, datetime):
            result.append({"type": "datetime", "value": value.isoformat()})
        elif isinstance(value, date):
            result.append({"type": "date", "value": value.isoformat()})
        elif isinstance(value, Decimal) and value.is_finite():
            result.append({"type": "decimal", "value": str(value)})
        elif type(value) is int:
            result.append({"type": "integer", "value": value})
        elif isinstance(value, str) and len(value) <= 2048:
            result.append({"type": "text", "value": value})
        else:
            raise DatabaseReadError("来源水位类型不可持久化，未推进进度。")
    return result


def checkpoint_decode(values):
    if values is None:
        return None
    result = []
    for item in values:
        kind, value = item["type"], item["value"]
        if kind == "integer" and type(value) is int or kind == "text" and isinstance(value, str) and len(value) <= 2048:
            result.append(value)
        elif kind == "datetime":
            result.append(datetime.fromisoformat(value))
        elif kind == "date":
            result.append(date.fromisoformat(value))
        elif kind == "decimal":
            number = Decimal(value)
            if not number.is_finite():
                raise DatabaseReadError("持久水位小数格式无效。")
            result.append(number)
        else:
            raise DatabaseReadError("持久水位格式无效，未开始读取。")
    return result


def row_normalizer(metadata, utc_offset_minutes):
    """Bind metadata once per scan rather than rebuilding it per row."""
    zone = timezone(timedelta(minutes=utc_offset_minutes))
    kinds = {c["name"]: c["type"] for c in metadata["columns"]}
    return lambda row: _normalize(row, kinds, zone)


def normalize_row(row, metadata, utc_offset_minutes):
    return row_normalizer(metadata, utc_offset_minutes)(row)


def _normalize(row, kinds, zone):
    result = {}
    for key, value in row.items():
        kind = kinds[key]
        if isinstance(value, Decimal):
            if not value.is_finite():
                raise DatabaseReadError("来源小数必须是有限值。")
            # Canonical fixed-point identity: 1.0 and 1.00 denote the same key.
            value = format(value, "f")
            if "." in value:
                value = value.rstrip("0").rstrip(".")
            if Decimal(value) == 0:
                value = "0"
        elif isinstance(value, datetime):
            value = (value.replace(tzinfo=zone) if value.tzinfo is None else value).isoformat()
        elif isinstance(value, date):
            value = value.isoformat()
        elif kind == "bit" and value is not None:
            if isinstance(value, bytes):
                value = int.from_bytes(value, "big")
            if value not in (0, 1):
                raise DatabaseReadError("多位BIT字段不能自动映射为布尔，请明确解码策略。")
            value = bool(value)
        elif isinstance(value, bytes):
            raise DatabaseReadError("二进制来源字段需要明确解码策略，当前不自动转换。")
        result[key] = value
    return result
