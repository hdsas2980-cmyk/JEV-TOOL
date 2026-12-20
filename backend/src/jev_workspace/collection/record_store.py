"""Immutable events and keyed database batches on the shared JEV_SC drivers."""
import hashlib
import json
from contextlib import closing
from datetime import UTC, datetime

from ..collection_store import CollectionError, CollectionStore
from .target_schema import INTERNAL, TableSchema


def quoted(name, engine):
    if not name or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_" for c in name):
        raise CollectionError("目标表或字段标识无效。")
    if engine == "mssql":
        return "[" + name + "]"
    mark = chr(96) if engine == "mysql" else chr(34)
    return mark + name + mark


def sql_type(column, engine):
    if column.type == "text":
        return {"sqlite": "TEXT", "mssql": f"NVARCHAR({column.max_length})", "mysql": f"VARCHAR({column.max_length})"}[engine]
    return {"integer": "BIGINT", "boolean": "BIGINT", "decimal": "TEXT" if engine == "sqlite" else "DECIMAL(28,8)",
            "timestamp": "TEXT" if engine == "sqlite" else "VARCHAR(40)"}[column.type]


class RecordStore(CollectionStore):
    def __init__(self, root, saved, schema):
        super().__init__(root, saved)
        self.schema = TableSchema.model_validate(schema).model_copy(deep=True)
        self.table = ("[dbo]." if self.engine == "mssql" else "") + quoted(self.schema.table, self.engine)

    def _ddl(self):
        definitions = [quoted(c.name, self.engine) + " " + sql_type(c, self.engine) + (" NULL" if c.nullable else " NOT NULL") for c in self.schema.columns]
        for name, size in zip(INTERNAL, (64, 64, 40), strict=True):
            definitions.append(quoted(name, self.engine) + (" TEXT" if self.engine == "sqlite" else f" VARCHAR({size})") + " NOT NULL")
        definitions.append("PRIMARY KEY (" + quoted(INTERNAL[0], self.engine) + ")")
        if self.schema.key_columns():
            definitions.append("UNIQUE (" + ",".join(quoted(c.name, self.engine) for c in self.schema.key_columns()) + ")")
        return "CREATE TABLE " + self.table + " (" + ",".join(definitions) + ")" + (" ENGINE=InnoDB DEFAULT CHARSET=utf8mb4" if self.engine == "mysql" else "")

    def preview(self):
        return {"engine": self.engine, "database": self.database, "table": self.schema.table,
                "schema_fingerprint": self.schema.fingerprint(), "table_sql": self._ddl(),
                "unique_key": [c.name for c in self.schema.key_columns()],
                "identity_mode": "target-business-key" if self.schema.key_columns() else "legacy-source-key",
                "identity_scope": "whole-target-table" if self.schema.key_columns() else "source-task",
                "effect": "仅创建不存在的表；现有结构不兼容时拒绝，不改表、不覆盖记录。"}

    def table_columns(self, db):
        with closing(db.cursor()) as cursor:
            if self.engine == "sqlite":
                cursor.execute("PRAGMA table_info(" + quoted(self.schema.table, self.engine) + ")")
                return {r[1]: (r[2].lower(), not bool(r[3]), None, bool(r[5]), None, None) for r in cursor.fetchall()}
            if self.engine == "mssql":
                cursor.execute("SELECT COLUMN_NAME,DATA_TYPE,IS_NULLABLE,CHARACTER_MAXIMUM_LENGTH,NUMERIC_PRECISION,NUMERIC_SCALE FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME=%s", (self.schema.table,))
            else:
                cursor.execute("SELECT COLUMN_NAME,DATA_TYPE,IS_NULLABLE,CHARACTER_MAXIMUM_LENGTH,NUMERIC_PRECISION,NUMERIC_SCALE FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s", (self.schema.table,))
            result = {r[0]: (r[1].lower(), r[2] == "YES", r[3], False, r[4], r[5]) for r in cursor.fetchall()}
            if self.engine == "mssql":
                cursor.execute("SELECT k.COLUMN_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS t JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE k ON t.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND t.TABLE_SCHEMA=k.TABLE_SCHEMA WHERE t.CONSTRAINT_TYPE='PRIMARY KEY' AND t.TABLE_SCHEMA='dbo' AND t.TABLE_NAME=%s ORDER BY k.ORDINAL_POSITION", (self.schema.table,))
            else:
                cursor.execute("SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND CONSTRAINT_NAME='PRIMARY' ORDER BY ORDINAL_POSITION", (self.schema.table,))
            primary = [r[0] for r in cursor.fetchall()]
            if primary == [INTERNAL[0]] and INTERNAL[0] in result:
                value = result[INTERNAL[0]]
                result[INTERNAL[0]] = value[:3] + (True,) + value[4:]
            if self.engine == "mysql" and result:
                cursor.execute("SELECT ENGINE FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s", (self.schema.table,))
                if cursor.fetchone()[0].lower() != "innodb":
                    raise CollectionError("通用采集要求InnoDB事务表，不接受非事务引擎。")
            return result

    def verify_schema(self, db):
        actual = self.table_columns(db)
        expected = {c.name: (sql_type(c, self.engine).lower(), c.nullable) for c in self.schema.columns}
        for name, size in zip(INTERNAL, (64, 64, 40), strict=True):
            expected[name] = ("text" if self.engine == "sqlite" else f"varchar({size})", False)
        if set(actual) != set(expected) or [key for key, value in actual.items() if value[3]] != [INTERNAL[0]]:
            raise CollectionError("目标表字段或唯一事件键不匹配；未改动原表。")
        for name, (kind, nullable) in expected.items():
            observed, can_null, length, _, precision, scale = actual[name]
            if observed != kind.split("(")[0] or can_null != nullable:
                raise CollectionError("目标表类型或空值约束不匹配；未改动原表。")
            if self.engine != "sqlite" and kind.startswith(("varchar(", "nvarchar(")) and length != int(kind.split("(")[1][:-1]):
                raise CollectionError("目标表字段长度与契约不匹配；未改动原表。")
            if kind.startswith("decimal") and (precision, scale) != (28, 8):
                raise CollectionError("目标表小数精度与契约不匹配；未改动原表。")
        return self.verify_business_key(db)

    def verify_business_key(self, db):
        expected = [column.name for column in self.schema.key_columns()]
        if not expected:
            return
        found = []
        sqlite_collations = set()
        with closing(db.cursor()) as cursor:
            if self.engine == "sqlite":
                cursor.execute("PRAGMA index_list(" + quoted(self.schema.table, self.engine) + ")")
                for index in cursor.fetchall():
                    if not index[2] or index[4]:
                        continue  # nonunique / partial indexes cannot enforce this contract
                    literal = "'" + index[1].replace("'", "''") + "'"
                    cursor.execute("PRAGMA index_xinfo(" + literal + ")")
                    index_columns = [row for row in cursor.fetchall() if row[5]]
                    fields = [row[2] for row in index_columns]
                    if fields and all(fields):
                        found.append(fields)
                        if fields == expected:
                            sqlite_collations.add(tuple(str(row[4]).upper() for row in index_columns))
            else:
                if self.engine == "mssql":
                    cursor.execute("SELECT i.index_id,c.name FROM sys.indexes i "
                        "JOIN sys.tables t ON i.object_id=t.object_id JOIN sys.schemas s ON t.schema_id=s.schema_id "
                        "JOIN sys.index_columns k ON k.object_id=i.object_id AND k.index_id=i.index_id "
                        "JOIN sys.columns c ON c.object_id=k.object_id AND c.column_id=k.column_id "
                        "WHERE s.name='dbo' AND t.name=%s AND i.is_unique=1 AND i.has_filter=0 "
                        "AND i.is_disabled=0 AND i.is_hypothetical=0 AND k.key_ordinal>0 "
                        "ORDER BY i.index_id,k.key_ordinal", (self.schema.table,))
                else:
                    cursor.execute("SELECT INDEX_NAME,COLUMN_NAME,SUB_PART FROM INFORMATION_SCHEMA.STATISTICS "
                        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND NON_UNIQUE=0 "
                        "ORDER BY INDEX_NAME,SEQ_IN_INDEX", (self.schema.table,))
                indexes, invalid = {}, set()
                for row in cursor.fetchall():
                    indexes.setdefault(row[0], []).append(row[1])
                    if row[1] is None or self.engine == "mysql" and row[2] is not None:
                        invalid.add(row[0])
                found = [fields for name, fields in indexes.items() if name not in invalid]
        if expected not in found:
            raise CollectionError("目标业务唯一键约束缺失或不一致；未改表或写入，请预览并初始化专用目标表。")
        if self.engine == "sqlite":
            if len(sqlite_collations) != 1 or any(c not in {"BINARY", "NOCASE", "RTRIM"} for group in sqlite_collations for c in group):
                raise CollectionError("目标唯一索引排序规则冲突或不受支持；未改表或写入。")
            return next(iter(sqlite_collations))
        return None

    def _ensure_database(self):
        if self.engine == "sqlite":
            return
        with closing(self.connect(server=True, autocommit=True)) as db, closing(db.cursor()) as cursor:
            cursor.execute("SELECT DB_ID(%s)" if self.engine == "mssql" else "SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME=%s", (self.database,))
            found = cursor.fetchone()
            if not found or found[0] is None:
                cursor.execute("CREATE DATABASE " + quoted(self.database, self.engine) + (" CHARACTER SET utf8mb4" if self.engine == "mysql" else ""))

    def initialize(self):
        # Database creation is explicit; reuse the driver connection, not DingTalk DDL.
        try:
            self._ensure_database()
            with closing(self.connect()) as db:
                if not self.table_columns(db):
                    with closing(db.cursor()) as cursor:
                        cursor.execute(self._ddl())
                    db.commit()
                self.verify_schema(db)
            return self.preview() | {"initialized": True}
        except CollectionError:
            raise
        except Exception:  # noqa: BLE001 - driver errors may contain connection secrets
            raise CollectionError("通用目标初始化失败；请核对连接、权限和现有结构，未覆盖原表。") from None

    def ready(self):
        if self.engine == "sqlite" and not self.path.is_file():
            raise CollectionError("目标采集库尚未初始化。")
        try:
            with closing(self.connect()) as db:
                self.verify_schema(db)
        except CollectionError:
            raise
        except Exception:  # noqa: BLE001 - driver errors may contain secrets
            raise CollectionError("目标采集表不可用，请核对连接和结构。") from None
        return True

    def write_events(self, namespace, topic, records, event_keys):
        return self._write_records(namespace, topic, records, event_keys, upsert=False)

    def write_rows(self, namespace, records, key_fields):
        return self._write_records(namespace, "database", records, key_fields, upsert=True)

    def _sqlite_batch(self, cursor, prepared, business_keys, insert, update):
        """Called under BEGIN IMMEDIATE for distinct, binary-comparable keys only."""
        names = [c.name for c in business_keys] or [INTERNAL[0]]
        aliases = [f"k{i}" for i in range(len(names))]
        collation = " COLLATE BINARY" if business_keys else ""
        match = " AND ".join(
            f't.{quoted(name, "sqlite")}{collation}=b.{alias}'
            for name, alias in zip(names, aliases, strict=True)
        )
        # Keep the VALUES side outermost: probe the target index, never scan a
        # large target once per input chunk. Leave room below 999 bind variables.
        width = len(names) + 1
        chunk = 990 // width
        placeholders = "(" + ",".join(["?"] * width) + ")"
        previous = {}
        for start in range(0, len(prepared), chunk):
            part = prepared[start:start + chunk]
            params = []
            for index, (event_key, _, _, keys) in enumerate(part, start):
                params.append(index)
                params.extend(keys if business_keys else (event_key,))
            values = ",".join([placeholders] * len(part))
            cursor.execute(
                f'WITH _jev_batch(n,{",".join(aliases)}) AS (VALUES {values}) '
                f'SELECT b.n,t._jev_payload_hash,t._jev_event_key FROM _jev_batch b '
                f'CROSS JOIN {self.table} t WHERE {match}', params)
            for index, digest, event_key in cursor.fetchall():
                previous[index] = (digest, event_key)

        inserts, updates = [], []
        collected_at = datetime.now(UTC).isoformat()
        for index, (event_key, digest, values, _) in enumerate(prepared):
            old = previous.get(index)
            if old is None:
                inserts.append((*values, event_key, digest, collected_at))
            elif old[0] != digest:
                updates.append((*values, digest, collected_at, old[1]))
        if updates:
            cursor.executemany(update, updates)
            if cursor.rowcount != len(updates):
                raise CollectionError("目标批量更新影响行数不符，已回滚。")
        if inserts:
            prefix, row_sql = insert.rsplit(" VALUES ", 1)
            chunk = 990 // len(inserts[0])
            for start in range(0, len(inserts), chunk):
                part = inserts[start:start + chunk]
                sql = prefix + " VALUES " + ",".join([row_sql] * len(part))
                cursor.execute(sql, tuple(value for row in part for value in row))
                if cursor.rowcount != len(part):
                    raise CollectionError("目标批量插入影响行数不符，已回滚。")
        return len(inserts), len(updates), len(prepared) - len(inserts) - len(updates)

    def _write_records(self, namespace, topic, records, event_keys, *, upsert):
        if not isinstance(namespace, str) or not namespace or len(namespace) > 160 or not isinstance(topic, str) or len(topic.encode()) > 4096:
            raise CollectionError("来源命名空间或主题无效。")
        if not isinstance(records, list) or not 1 <= len(records) <= (1000 if upsert else 100) or not isinstance(event_keys, list) or not event_keys or len(event_keys) > 8 or any(not isinstance(key, str) for key in event_keys) or len(set(event_keys)) != len(event_keys):
            raise CollectionError("事件批次或去重字段无效。")
        business_keys = self.schema.key_columns()
        if business_keys and not upsert:
            raise CollectionError("目标业务唯一键仅用于数据库按键更新，不修改旧事件去重语义。")
        fingerprint = self.schema.fingerprint()
        encode_raw = json.JSONEncoder(sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode
        encode = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode
        key_indexes = [i for i, column in enumerate(self.schema.columns) if column.unique_key]
        prepared = []
        total_bytes = 0
        try:
            for row in records:
                if not isinstance(row, dict):
                    raise TypeError()
                projected = self.schema.project(row)
                keys = ([projected[i] for i in key_indexes]
                        if business_keys else [row[key] for key in event_keys])
                if any(value is None or value == "" or isinstance(value, (bool, dict, list)) or not isinstance(value, (str, int)) for value in keys):
                    raise ValueError()
                # Preserve legacy source identity/hash exactly. New key identity is
                # post-conversion and table-scoped, while SQL equality follows the
                # target's collation and unique constraint (not a Python guess).
                raw = encode_raw(row)
                size = len(raw.encode())
                total_bytes += size
                if size > 65536 or total_bytes > 2_000_000:
                    raise ValueError()
                canonical = encode(projected) if business_keys else raw
                identity = encode(["target-key-v1", self.schema.table, keys] if business_keys else [namespace, topic, keys])
                prepared.append((hashlib.sha256(identity.encode()).hexdigest(), hashlib.sha256((fingerprint + canonical).encode()).hexdigest(), projected, keys))
        except (KeyError, ValueError, TypeError, OverflowError, RecursionError):
            raise CollectionError("事件字段或稳定键不符合目标契约，未写入本批记录。") from None
        if self.engine == "sqlite" and not self.path.is_file():
            raise CollectionError("目标采集库尚未初始化。")
        marker = "?" if self.engine == "sqlite" else "%s"
        key_column, hash_column = (quoted(k, self.engine) for k in INTERNAL[:2])
        select = "SELECT " + hash_column + ("," + key_column if business_keys else "") + " FROM " + self.table
        if self.engine == "mssql":
            select += " WITH (UPDLOCK,HOLDLOCK)"
        select += " WHERE " + (" AND ".join(quoted(c.name, self.engine) + "=" + marker for c in business_keys)
                                if business_keys else key_column + "=" + marker)
        if self.engine == "mysql":
            select += " FOR UPDATE"
        names = [c.name for c in self.schema.columns] + list(INTERNAL)
        insert = "INSERT INTO " + self.table + " (" + ",".join(quoted(n, self.engine) for n in names) + ") VALUES (" + ",".join([marker] * len(names)) + ")"
        inserted, duplicates, updated = 0, 0, 0
        update_names = [c.name for c in self.schema.columns] + list(INTERNAL[1:])
        update_sql = "UPDATE " + self.table + " SET " + ",".join(quoted(name, self.engine) + "=" + marker for name in update_names) + " WHERE " + key_column + "=" + marker
        try:
            with closing(self.connect()) as db, closing(db.cursor()) as cursor:
                try:
                    if self.engine == "sqlite":
                        cursor.execute("BEGIN IMMEDIATE")
                    collations = self.verify_schema(db)
                    if business_keys and self.engine == "sqlite":
                        # Use the unique index's equality, not a column default that
                        # may differ from CREATE UNIQUE INDEX (... COLLATE ...).
                        select = "SELECT " + hash_column + "," + key_column + " FROM " + self.table + " WHERE " + " AND ".join(
                            quoted(c.name, self.engine) + " COLLATE " + quoted(collation, self.engine) + "=" + marker
                            for c, collation in zip(business_keys, collations, strict=True))
                    # Non-binary equality, triggers and repeated input keys require
                    # ordered reads of our own writes. Preserve external driver locks.
                    bulk = (upsert and self.engine == "sqlite" and len(prepared) > 1
                            and all(c == "BINARY" for c in collations or ())
                            and len({row[0] for row in prepared}) == len(prepared))
                    if bulk:
                        cursor.execute("SELECT 1 FROM sqlite_schema WHERE type='trigger' AND tbl_name=? COLLATE NOCASE LIMIT 1",
                                       (self.schema.table,))
                        bulk = cursor.fetchone() is None
                    if bulk:
                        inserted, updated, duplicates = self._sqlite_batch(cursor, prepared, business_keys, insert, update_sql)
                    else:
                        seen = {}
                        for event_key, digest, values, keys in prepared:
                            cursor.execute(select, tuple(keys) if business_keys else (event_key,))
                            previous = cursor.fetchone()
                            if previous and business_keys:
                                event_key = previous[1]
                            if business_keys and seen.setdefault(event_key, digest) != digest:
                                raise CollectionError("本批多条记录映射到同一目标业务键且内容冲突，已回滚。")
                            if previous:
                                if previous[0] != digest and upsert:
                                    cursor.execute(update_sql, tuple(values) + (digest, datetime.now(UTC).isoformat(), event_key))
                                    if self.engine == "sqlite" and cursor.rowcount != 1:
                                        raise CollectionError("目标更新影响行数不符，已回滚。")
                                    updated += 1
                                    continue
                                if previous[0] != digest:
                                    raise CollectionError("同一事件键对应不同内容，请核对来源；本批已回滚，未覆盖历史事件。")
                                duplicates += 1
                                continue
                            cursor.execute(insert, tuple(values) + (event_key, digest, datetime.now(UTC).isoformat()))
                            if self.engine == "sqlite" and cursor.rowcount != 1:
                                raise CollectionError("目标插入影响行数不符，已回滚。")
                            inserted += 1
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
        except CollectionError:
            raise
        except Exception:  # noqa: BLE001 - never expose payload or driver credentials
            raise CollectionError("通用采集写入失败；本批事务未确认，不回退到缓存或其他库。") from None
        return {"inserted": inserted, "duplicates": duplicates} | ({"updated": updated} if upsert else {})
