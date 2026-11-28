"""Gateway-owned SQLite metadata, never an integration/attendance database."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from jev_workspace.core.kingdee.storage_dml import KingdeeDmlPlan
from jev_workspace.db_drivers import sqlite_connect
from jev_workspace.storage_connection import external_repository_connection
from jev_workspace.storage_dml import GeneratedKeyStrategy, require_repository_engine
from jev_workspace.storage_external import verify_target_schema

from .sql import GatewayError
from .storage_dml import GatewayDmlPlan


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class GatewayStore:
    def __init__(
        self,
        path: Path,
        *,
        engine: str = "sqlite",
        external_config: dict[str, str] | None = None,
    ):
        if engine == "sqlite":
            self.engine = require_repository_engine("gateway", engine)
        elif external_config and external_config.get("JEV_STORAGE_TARGET") == engine:
            self.engine = engine
        else:
            self.engine = require_repository_engine("gateway", engine)
        self.dml = GatewayDmlPlan(self.engine)
        self.sequence_dml = KingdeeDmlPlan(self.engine)
        self.external_config = external_config
        self.path = path
        self.lock = threading.RLock()
        if self.engine != "sqlite":
            with self.connection() as db:
                report = verify_target_schema(db.raw, self.engine)
                if not report["contract_ok"]:
                    raise RuntimeError("外部网关仓储结构不完整。")
                if not db.execute("SELECT 1 FROM gateway_objects WHERE kind=?", ("groups",)).fetchone():
                    self._put(db, "groups", "default", {"id": "default", "name": "默认分组", "version": 1, "updated_at": now()})
                    db.commit()
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS gateway_objects(
                kind TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(kind,id));
            CREATE TABLE IF NOT EXISTS gateway_logs(
                id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
                endpoint TEXT NOT NULL, caller TEXT NOT NULL, status INTEGER NOT NULL,
                duration_ms INTEGER NOT NULL, row_count INTEGER NOT NULL,
                trace_id TEXT NOT NULL, code TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS gateway_logs_time ON gateway_logs(created_at,id);
            CREATE INDEX IF NOT EXISTS gateway_logs_status_time ON gateway_logs(status,created_at);
            CREATE INDEX IF NOT EXISTS gateway_logs_caller_time ON gateway_logs(caller,created_at);
            CREATE TABLE IF NOT EXISTS _jev_sequence_counters(
                name TEXT PRIMARY KEY, value INTEGER NOT NULL);
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(gateway_logs)")}
            # Additive migration: old executable readers/writers still work with defaults.
            for name, ddl in {"client_ip": "TEXT NOT NULL DEFAULT ''", "method": "TEXT NOT NULL DEFAULT ''",
                              "scope": "TEXT NOT NULL DEFAULT 'legacy'", "http_final": "INTEGER NOT NULL DEFAULT 0",
                              "execution_status": "INTEGER", "execution_duration_ms": "INTEGER"}.items():
                if name not in columns:
                    db.execute("ALTER TABLE gateway_logs ADD COLUMN " + name + " " + ddl)
            db.execute("CREATE INDEX IF NOT EXISTS gateway_logs_trace ON gateway_logs(trace_id)")
            db.execute("CREATE INDEX IF NOT EXISTS gateway_logs_scope_time ON gateway_logs(scope,created_at)")
            db.execute("CREATE INDEX IF NOT EXISTS gateway_logs_ip_time ON gateway_logs(client_ip,created_at)")
            object_columns = {row[1] for row in db.execute("PRAGMA table_info(gateway_objects)")}
            if "sequence" not in object_columns:
                db.execute("ALTER TABLE gateway_objects ADD COLUMN sequence INTEGER")
            db.execute("UPDATE gateway_objects SET sequence=rowid WHERE sequence IS NULL")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS gateway_objects_sequence ON gateway_objects(sequence)")
            high_water = db.execute(
                "SELECT COALESCE(MAX(sequence),0) FROM gateway_objects"
            ).fetchone()[0]
            db.execute(
                "INSERT INTO _jev_sequence_counters(name,value) VALUES ('gateway_objects',?) "
                "ON CONFLICT(name) DO UPDATE SET value=MAX(value,excluded.value)",
                (high_water,),
            )
            db.commit()
            if not db.execute("SELECT 1 FROM gateway_objects WHERE kind='groups'").fetchone():
                self._put(db, "groups", "default", {"id": "default", "name": "默认分组", "version": 1, "updated_at": now()})
                db.commit()

    @contextmanager
    def connection(self):
        if self.engine != "sqlite":
            db = external_repository_connection(self.external_config or {})
            try:
                yield db
            finally:
                db.close()
            return
        db = sqlite_connect(self.path, timeout=0.3)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    def list(self, kind):
        with self.lock, self.connection() as db:
            return [json.loads(row[0]) for row in db.execute(
                "SELECT payload FROM gateway_objects WHERE kind=? ORDER BY sequence DESC", (kind,))]

    def get(self, kind, key):
        with self.lock, self.connection() as db:
            row = db.execute("SELECT payload FROM gateway_objects WHERE kind=? AND id=?", (kind, key)).fetchone()
            if not row:
                raise GatewayError("对象不存在或已被删除。", 404, "not_found")
            return json.loads(row[0])

    def _put(self, db, kind, key, value):
        payload = json.dumps(value, ensure_ascii=False)
        statement = self.dml.update_object(kind, key, payload)
        updated = db.execute(statement.sql, statement.params)
        if updated.rowcount:
            return
        if self.engine == "sqlite":
            sequence = db.execute(
                "UPDATE _jev_sequence_counters SET value=value+1 "
                "WHERE name='gateway_objects' RETURNING value"
            ).fetchone()[0]
        else:
            allocation = self.sequence_dml.allocate_sequence("gateway_objects")
            results = []
            for item in allocation.transaction.statements:
                cursor = db.execute(item.sql, item.params)
                if item.generated_key in {
                    GeneratedKeyStrategy.RETURNING,
                    GeneratedKeyStrategy.OUTPUT_INSERTED,
                }:
                    row = cursor.fetchone()
                    results.append(None if row is None else row[0])
                else:
                    results.append(None)
            sequence = results[allocation.result_statement]
            if sequence is None:
                raise RuntimeError("gateway sequence counter is missing")
        statement = self.dml.insert_object(kind, key, payload, sequence)
        db.execute(statement.sql, statement.params)

    def save(self, kind, value, key=None, expected_version=None):
        with self.lock, self.connection() as db:
            old = None
            if key:
                row = db.execute("SELECT payload FROM gateway_objects WHERE kind=? AND id=?", (kind, key)).fetchone()
                if not row:
                    raise GatewayError("对象不存在。", 404, "not_found")
                old = json.loads(row[0])
                if expected_version != old.get("version", 1):
                    raise GatewayError("配置已被修改，请刷新后重试。", 409, "version_conflict")
            key = key or uuid.uuid4().hex[:16]
            if kind == "endpoints":
                for row in db.execute("SELECT id,payload FROM gateway_objects WHERE kind='endpoints' AND id<>?", (key,)):
                    if json.loads(row[1])["path"] == value["path"]:
                        raise GatewayError("接口路径已存在。", 409, "path_conflict")
            saved = value | {"id": key, "version": (old or {}).get("version", 0) + 1, "updated_at": now()}
            self._put(db, kind, key, saved)
            if kind == "sources" and old:
                # Source edits invalidate publication atomically, including UI state.
                for row in db.execute("SELECT id,payload FROM gateway_objects WHERE kind='endpoints'").fetchall():
                    endpoint = json.loads(row[1])
                    if endpoint.get("source_id") == key and endpoint.get("enabled"):
                        endpoint.update(enabled=False, version=endpoint["version"] + 1, updated_at=now())
                        self._put(db, "endpoints", row[0], endpoint)
            db.commit()
            return saved

    def save_named(self, kind, key, value, expected_version=None):
        """Create or version-update one fixed-name singleton object."""
        with self.lock, self.connection() as db:
            row = db.execute(
                "SELECT payload FROM gateway_objects WHERE kind=? AND id=?",
                (kind, key),
            ).fetchone()
            old = json.loads(row[0]) if row else None
            if old is None:
                if expected_version not in (None, 0):
                    raise GatewayError("配置已被修改，请刷新后重试。", 409, "version_conflict")
            elif expected_version != old.get("version", 1):
                raise GatewayError("配置已被修改，请刷新后重试。", 409, "version_conflict")
            saved = value | {
                "id": key,
                "version": (old or {}).get("version", 0) + 1,
                "updated_at": now(),
            }
            self._put(db, kind, key, saved)
            db.commit()
            return saved

    def delete(self, kind, key, version):
        with self.lock:
            current = self.get(kind, key)
            if current.get("version", 1) != version:
                raise GatewayError("配置已变化，请刷新后删除。", 409, "version_conflict")
            if kind in {"sources", "groups"}:
                field = "source_id" if kind == "sources" else "group_id"
                if any(x.get(field) == key for x in self.list("endpoints")):
                    raise GatewayError("仍有接口引用此配置，请先调整接口。", 409)
                if kind == "groups" and (key == "default" or any(key in a.get("groups", []) for a in self.list("apps"))):
                    raise GatewayError("默认分组或已授权分组不能删除。", 409)
            with self.connection() as db:
                statement = self.dml.delete_object(kind, key)
                db.execute(statement.sql, statement.params)
                db.commit()

    def record_alert(self, endpoint, status, code, consecutive_failures):
        """Persist one sanitized bounded alert; no plugin or outbound callback."""
        key = uuid.uuid4().hex[:16]
        value = {
            "id": key,
            "version": 1,
            "endpoint": str(endpoint)[:160],
            "status": int(status),
            "code": str(code)[:60],
            "consecutive_failures": int(consecutive_failures),
            "acknowledged": False,
            "created_at": now(),
            "updated_at": now(),
        }
        with self.lock, self.connection() as db:
            self._put(db, "alerts", key, value)
            rows = db.execute(
                "SELECT id FROM gateway_objects WHERE kind='alerts' ORDER BY sequence DESC"
            ).fetchall()
            for row in rows[100:]:
                statement = self.dml.delete_object("alerts", row[0])
                db.execute(statement.sql, statement.params)
            db.commit()
        return value

    def acknowledge_alert(self, key, version):
        current = self.get("alerts", key)
        return self.save(
            "alerts",
            {k: value for k, value in current.items() if k not in {"id", "version", "updated_at"}}
            | {"acknowledged": True},
            key,
            version,
        )

    def log(self, endpoint, caller, status, duration_ms, row_count, trace_id, code, *,
            client_ip="", method="", scope="legacy", http_final=False, execution_status=None,
            execution_duration_ms=None, merge_trace=False):
        with self.lock, self.connection() as db:
            existing = db.execute("SELECT * FROM gateway_logs WHERE trace_id=? ORDER BY id DESC LIMIT 1", (trace_id,)).fetchone() if merge_trace else None
            values = {
                "endpoint": endpoint[:160], "caller": caller[:80], "status": status,
                "duration_ms": duration_ms, "row_count": row_count, "trace_id": trace_id,
                "code": code[:60], "client_ip": client_ip[:64], "method": method[:12],
                "scope": scope, "http_final": int(http_final),
                "execution_status": execution_status,
                "execution_duration_ms": execution_duration_ms,
            }
            if existing:
                if existing["http_final"] and not http_final:
                    # A worker finishing AFTER an HTTP timeout must not rewrite 504 to 200.
                    statement = self.dml.update_log(existing["id"], {
                        "execution_status": execution_status,
                        "execution_duration_ms": execution_duration_ms,
                        "row_count": row_count,
                        "caller": caller[:80],
                    })
                    db.execute(statement.sql, statement.params)
                else:
                    for key in ("execution_status", "execution_duration_ms"):
                        if values[key] is None:
                            values[key] = existing[key]
                    if existing["execution_status"] is not None:
                        values["row_count"] = existing["row_count"]
                    statement = self.dml.update_log(existing["id"], values)
                    db.execute(statement.sql, statement.params)
            else:
                values = {"created_at": now(), **values}
                statement = self.dml.insert_log(values)
                db.execute(statement.sql, statement.params)
            retention = self.dml.retention()
            db.execute(retention.sql, retention.params)
            db.commit()

    def log_http(self, entry):
        self.log(entry["endpoint"], entry["caller"], entry["status"], entry["duration_ms"], entry.get("row_count", 0),
                 entry["trace_id"], entry["code"], client_ip=entry["client_ip"], method=entry["method"],
                 scope="http", http_final=True, execution_status=entry.get("execution_status"), merge_trace=True)

    def logs(self):
        with self.lock, self.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM gateway_logs ORDER BY id DESC LIMIT 200")]


    def query_logs(self, *, query="", status="", caller="", start=None, end=None, page=1, size=20, scope="", client_ip=""):
        clauses, args = [], []
        if query:
            query = query.removeprefix("/g/")
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("(endpoint LIKE ? ESCAPE '\\' OR trace_id LIKE ? ESCAPE '\\' OR code LIKE ? ESCAPE '\\')")
            args.extend(["%" + escaped + "%"] * 3)
        if status:
            low, high = {"success": (200, 299), "client": (400, 499), "server": (500, 599)}[status]
            clauses.append("status BETWEEN ? AND ?")
            args.extend([low, high])
        if caller:
            clauses.append("caller=?")
            args.append(caller)
        if scope:
            clauses.append("scope=?")
            args.append(scope)
        if client_ip:
            clauses.append("client_ip=?")
            args.append(client_ip)
        for value, op in ((start, ">="), (end, "<=")):
            if value:
                clauses.append("created_at " + op + " ?")
                args.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.lock, self.connection() as db:
            db.execute("BEGIN")
            count_expr = lambda low, high: (
                f"CASE WHEN status BETWEEN {low} AND {high} THEN 1 ELSE 0 END"
                if self.engine == "mssql" else f"status BETWEEN {low} AND {high}"
            )
            summary = dict(db.execute("SELECT COUNT(*) AS total, "
                f"COALESCE(SUM({count_expr(200, 299)}),0) AS success, "
                f"COALESCE(SUM({count_expr(400, 499)}),0) AS client, "
                f"COALESCE(SUM({count_expr(500, 599)}),0) AS server, "
                "ROUND(AVG(duration_ms),2) AS avg_duration_ms FROM gateway_logs" + where, args).fetchone())
            pages = max(1, (summary["total"] + size - 1) // size)
            page = min(page, pages)
            items = [dict(row) for row in db.execute("SELECT * FROM gateway_logs" + where + " ORDER BY id DESC LIMIT ? OFFSET ?", [*args, size, (page-1)*size])]
            if self.engine == "mssql":
                hour = "LEFT(created_at,13) + ':00:00Z'"
                success = "SUM(CASE WHEN status BETWEEN 200 AND 299 THEN 1 ELSE 0 END)"
                errors = "SUM(CASE WHEN status >= 400 THEN 1 ELSE 0 END)"
            elif self.engine == "mysql":
                hour = "CONCAT(SUBSTRING(created_at,1,13), ':00:00Z')"
                success = "SUM(status BETWEEN 200 AND 299)"
                errors = "SUM(status >= 400)"
            else:
                hour = "substr(created_at,1,13) || ':00:00Z'"
                success = "SUM(status BETWEEN 200 AND 299)"
                errors = "SUM(status >= 400)"
            hour_group = hour if self.engine == "mssql" else "hour"
            buckets = [dict(row) for row in db.execute(f"SELECT {hour} AS hour, COUNT(*) AS total, "
                f"{success} AS success, {errors} AS errors "
                "FROM gateway_logs" + where + f" GROUP BY {hour_group} ORDER BY hour", args)]
            rankings = {}
            ranking_alias = {"mssql": "[key]", "mysql": "`key`"}.get(self.engine, "key")
            # Every leaderboard uses the identical bound filter set and read transaction.
            for name, column, metric in (("apps", "caller", "COUNT(*)"), ("apis", "endpoint", "COUNT(*)"),
                                         ("duration", "endpoint", "AVG(duration_ms)"), ("ips", "client_ip", "COUNT(*)")):
                extra, extra_args = [], []
                if name == "apps":
                    extra.append("caller NOT IN (?,?,?)"); extra_args = ["admin-preview", "anonymous", "unverified"]
                if name == "ips":
                    extra.append("client_ip<>?"); extra_args = [""]
                ranked_where = " WHERE " + " AND ".join(clauses + extra) if clauses or extra else ""
                rankings[name] = [dict(row) for row in db.execute(
                    "SELECT " + column + " AS " + ranking_alias + ", COUNT(*) AS total, ROUND(AVG(duration_ms),2) AS avg_duration_ms "
                    "FROM gateway_logs" + ranked_where + " GROUP BY " + column + " ORDER BY " + metric + " DESC, " + column + " ASC LIMIT 5",
                    [*args, *extra_args])]
            unknown_ips = db.execute("SELECT COUNT(*) FROM gateway_logs" + (where + " AND " if where else " WHERE ") + "client_ip=''", args).fetchone()[0]
            retained = dict(db.execute("SELECT COUNT(*) AS count, MIN(created_at) AS oldest, MAX(created_at) AS newest FROM gateway_logs").fetchone())
            callers = [r[0] for r in db.execute("SELECT DISTINCT caller FROM gateway_logs ORDER BY caller")]
            return {"items": items, "total": summary["total"], "page": page, "pages": pages, "page_size": size,
                    "summary": summary, "buckets": buckets, "callers": callers, "rankings": rankings, "unknown_ip_records": unknown_ips,
                    "retention": {"limit": 2000, **retained}, "timezone": "UTC"}
