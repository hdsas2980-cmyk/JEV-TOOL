"""Installation-scoped data migration, backups and external storage switching."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from .db_drivers import driver_status, sqlite_connect
from .settings_api import read_config
from .storage_portability import (
    inspect_source,
    legacy_tables_present,
    mark_current_profile,
    migration_preflight,
    portability_summary,
)
from .storage_schema import (
    CREATE_ORDER,
    CURRENT_CREATE_ORDER,
    GENERATED_COLUMNS,
    PORTABLE_TABLES,
    contract_order,
)


class DataError(ValueError):
    """Safe local UI message; contains no input values or driver diagnostics."""


FILES = ("sqlite.db", "cache.db", "JEV_SC.db", "attendance.sqlite3", "gateway/gateway.sqlite3")
CACHE_TABLES = {"attendance_people", "attendance_records"}
LEGACY_TABLES = {"attendance.sqlite3": CACHE_TABLES | {"attendance_sync_jobs"},
                 "gateway/gateway.sqlite3": {"gateway_objects", "gateway_logs"}}
LEGACY_AUXILIARY_TABLES = {"_jev_sequence_counters"}


def safe_path(root, relative):
    root = Path(root).resolve()
    path = root / relative
    if path.resolve() != path.absolute() or not path.resolve().is_relative_to(root):
        raise DataError("数据目录包含链接或越界路径。")
    for part in [path, *path.parents]:
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise DataError("数据目录不允许链接。")
        if part == root:
            break
    return path


@contextmanager
def data_lock(root):
    from .runtime import DeploymentGuard
    name = "JevWorkspace.Data." + hashlib.sha256(str(root.resolve()).casefold().encode()).hexdigest()[:20]
    guard = DeploymentGuard(name=name, lock_path=safe_path(root, ".jev-data.lock"))
    guard.name = name
    if not guard.acquire():
        raise DataError("数据维护或备份进行中，请稍后重试。")
    try:
        yield
    finally:
        guard.release()


def open_read(path):
    return sqlite_connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)


def unified(root):
    path = safe_path(root, "sqlite.db")
    if not path.exists():
        return False
    with closing(open_read(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='_jev_storage_layout'").fetchone():
            return False
        return db.execute("SELECT version FROM _jev_storage_layout WHERE id=1").fetchone() == (1,)


def legacy(root):
    return not unified(root) and any(safe_path(root, name).exists() for name in LEGACY_TABLES)


def paths(root):
    old = legacy(root)
    return {"core": safe_path(root, "sqlite.db"),
            "cache": safe_path(root, "attendance.sqlite3" if old else "cache.db"),
            "gateway": safe_path(root, "gateway/gateway.sqlite3" if old else "sqlite.db")}


def snapshot(source, target):
    deadline = time.monotonic() + 60
    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError("备份超时，原数据库未改变。")
    with closing(open_read(source)) as reader, closing(sqlite_connect(target)) as writer:
        reader.backup(writer, pages=256, progress=progress, sleep=.02)
        if writer.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise DataError("数据库完整性检查失败。")
        writer.commit()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _backup(root, include_cache=True, reason="manual", *, only_files=None, collection_database=None):
    if collection_database is not None:
        from .collection_store import database_name
        collection_database = database_name(collection_database)
        if tuple(only_files or ()) != (collection_database + ".db",):
            raise DataError("采集备份范围不匹配。")
    root = root.resolve()
    base = safe_path(root, "backups"); base.mkdir(exist_ok=True)
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:8]
    pending = safe_path(root, "backups/.pending-" + name); pending.mkdir()
    try:
        manifest = {"format": "jev-backup-v1", "created_at": datetime.now(UTC).isoformat(),
                    "reason": reason, "consistency": "per-database-online-snapshot", "includes_env_credentials": False, "contains_business_data": True,
                    "restore_scope": "same-installation-and-DPAPI-account", "files": []}
        if collection_database is not None:
            manifest["collection_target"] = {"database": collection_database}
        candidates = only_files if only_files is not None else (("sqlite.db", "cache.db", "JEV_SC.db") if unified(root) else FILES)
        for relative in candidates:
            if not include_cache and relative == "cache.db":
                continue
            source = safe_path(root, relative)
            if not source.exists():
                continue
            target = pending / relative; target.parent.mkdir(exist_ok=True)
            snapshot(source, target)
            manifest["files"].append({"path": relative, "bytes": target.stat().st_size, "sha256": digest(target)})
        if not manifest["files"]:
            raise DataError("当前安装尚未生成数据库，未创建空备份。")
        (pending / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(pending, base / name)
        return {"id": name, "path": str(base / name), "files": len(manifest["files"]), "consistency": manifest["consistency"]}
    except BaseException:
        checked = safe_path(root, "backups/.pending-" + name)
        if checked == pending and checked.exists():
            shutil.rmtree(checked)
        raise


def _external_backup(root: Path, saved: dict[str, str], reason: str) -> dict:
    from .storage_external import connect_external

    engine = saved.get("JEV_STORAGE_ENGINE", "sqlite")
    if engine not in {"mssql", "mysql"} or saved.get("JEV_STORAGE_TARGET") != engine:
        raise DataError("外部运行数据库配置不一致，未创建备份。")
    root = root.resolve()
    base = safe_path(root, "backups")
    base.mkdir(exist_ok=True)
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:8]
    pending = safe_path(root, "backups/.pending-" + name)
    pending.mkdir()
    database = saved.get("JEV_STORAGE_DATABASE", "")
    try:
        relative = "database.bak" if engine == "mssql" else "database.sql"
        target = pending / relative
        native_verification = ""
        if engine == "mssql":
            db = connect_external(saved, autocommit=True)
            cursor = db.cursor()
            server_file = None
            try:
                quoted_database = "[" + database.replace("]", "]]" ) + "]"
                cursor.execute("SELECT CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS nvarchar(4000))")
                row = cursor.fetchone()
                if not row or not row[0]:
                    raise DataError("MSSQL未提供默认备份目录。")
                server_file = Path(str(row[0])) / ("JEV-" + uuid.uuid4().hex + ".bak")
                quoted_path = str(server_file).replace("'", "''")
                cursor.execute(
                    f"BACKUP DATABASE {quoted_database} TO DISK=N'{quoted_path}' "
                    "WITH COPY_ONLY, INIT, CHECKSUM, STATS=10"
                )
                if not server_file.is_file():
                    raise DataError("MSSQL备份文件位于远程服务器，当前单机工具无法收集。")
                shutil.move(str(server_file), target)
                native_verification = "sqlserver-copy-only-checksum"
            except Exception:  # noqa: BLE001 - driver diagnostics may expose local details
                raise DataError("MSSQL原生备份或VERIFYONLY核验失败。") from None
            finally:
                cursor.close()
                db.close()
                if server_file is not None:
                    server_file.unlink(missing_ok=True)
        else:
            tool_value = saved.get("JEV_STORAGE_BACKUP_TOOL", "").strip()
            tool = Path(tool_value).expanduser().resolve() if tool_value else None
            if not tool or not tool.is_file() or tool.name.casefold() != "mysqldump.exe":
                discovered = shutil.which("mysqldump")
                tool = Path(discovered).resolve() if discovered else None
            if not tool or not tool.is_file():
                raise DataError("MySQL运行库需要配置mysqldump.exe路径后才能备份。")
            env = os.environ.copy()
            env["MYSQL_PWD"] = saved.get("JEV_STORAGE_PASSWORD", "")
            command = [
                str(tool),
                "--protocol=TCP",
                "--host", saved["JEV_STORAGE_HOST"],
                "--port", saved.get("JEV_STORAGE_PORT", "3306") or "3306",
                "--user", saved["JEV_STORAGE_USERNAME"],
                "--single-transaction",
                "--routines",
                "--events",
                "--triggers",
                "--hex-blob",
                "--set-gtid-purged=OFF",
                "--default-character-set=utf8mb4",
                "--ssl-mode=VERIFY_IDENTITY",
                "--ssl-ca=" + saved.get("JEV_STORAGE_TLS_CA", ""),
                database,
            ]
            try:
                with target.open("wb") as stream:
                    result = subprocess.run(
                        command,
                        stdout=stream,
                        stderr=subprocess.PIPE,
                        env=env,
                        timeout=600,
                        check=False,
                    )
            finally:
                env.pop("MYSQL_PWD", None)
            if result.returncode or not target.is_file() or target.stat().st_size < 256:
                raise DataError("MySQL原生一致性导出失败。")
            header = target.read_bytes()[:4096]
            if b"MySQL dump" not in header or database.encode("utf-8") not in header:
                raise DataError("MySQL备份文件头核验失败。")
            native_verification = "mysqldump-header-and-checksum"
        manifest = {
            "format": "jev-backup-v2-external",
            "created_at": datetime.now(UTC).isoformat(),
            "reason": reason,
            "engine": engine,
            "database": database,
            "consistency": "native-copy-only" if engine == "mssql" else "single-transaction-logical-dump",
            "native_verification": native_verification,
            "includes_env_credentials": False,
            "contains_business_data": True,
            "files": [{"path": relative, "bytes": target.stat().st_size, "sha256": digest(target)}],
        }
        (pending / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(pending, base / name)
        return {
            "id": name,
            "path": str(base / name),
            "files": 1,
            "engine": engine,
            "consistency": manifest["consistency"],
            "native_verification": native_verification,
        }
    except BaseException:
        if pending.exists():
            shutil.rmtree(pending)
        raise


def backup(root, include_cache=True, reason="manual"):
    with data_lock(root):
        _, saved = read_config(root / "jev.env")
        external_core = saved.get("JEV_STORAGE_ENGINE", "sqlite") in {"mssql", "mysql"}
        result = _external_backup(root, saved, reason) if external_core else _backup(root, include_cache, reason)
        from .collection_store import configuration
        target = configuration(saved)
        try:
            collection = None
            if target["JEV_STORAGE_TARGET"] != "sqlite":
                target["JEV_STORAGE_ENGINE"] = target["JEV_STORAGE_TARGET"]
                target["JEV_STORAGE_BACKUP_TOOL"] = saved.get("JEV_STORAGE_BACKUP_TOOL", "")
                collection = _external_backup(root, target, reason + "-collection")
            elif external_core and (root / "JEV_SC.db").exists():
                collection = _backup(root, False, reason + "-collection", only_files=("JEV_SC.db",))
            if collection:
                result["collection_backup"] = collection
            return result
        except Exception:
            raise DataError("核心库备份已保存，但独立采集库备份失败。请查看备份列表并核对采集连接、权限及MySQL备份工具；本次不算完整成功。") from None


def backup_history(root):
    base = safe_path(root, "backups")
    if not base.exists():
        return []
    rows = []
    for path in sorted(base.iterdir(), reverse=True):
        if not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{8}", path.name):
            continue
        safe_path(root, "backups/" + path.name)
        manifest_path = safe_path(root, "backups/" + path.name + "/manifest.json")
        try:
            value = json.loads(manifest_path.read_text("utf-8"))
            rows.append({"id": path.name, "created_at": value["created_at"], "reason": value["reason"],
                         "files": len(value["files"]), "bytes": sum(x["bytes"] for x in value["files"])})
        except (OSError, ValueError, KeyError, TypeError):
            rows.append({"id": path.name, "reason": "清单不可读", "files": 0, "bytes": 0})
    return rows[:30]


def verify_backup(root, backup_id):
    if not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{8}", backup_id):
        raise DataError("备份标识无效。")
    base = safe_path(root, "backups/" + backup_id)
    manifest = json.loads(safe_path(root, "backups/" + backup_id + "/manifest.json").read_text("utf-8"))
    format_name = manifest.get("format")
    if format_name not in {"jev-backup-v1", "jev-backup-v2-external"} or not manifest.get("files"):
        raise DataError("备份清单无效。")
    names = set()
    for row in manifest["files"]:
        name = row["path"]
        allowed = set(FILES) if format_name == "jev-backup-v1" else {"database.bak", "database.sql"}
        if "collection_target" in manifest:
            from .collection_store import database_name
            scope = manifest["collection_target"]
            if format_name != "jev-backup-v1" or not isinstance(scope, dict) or set(scope) != {"database"}:
                raise DataError("采集备份范围无效。")
            allowed = {database_name(scope["database"]) + ".db"}
            if len(manifest["files"]) != 1:
                raise DataError("采集备份仅包含所选数据库。")

        if name not in allowed or name in names:
            raise DataError("备份清单路径无效。")
        names.add(name)
        path = safe_path(root, "backups/" + backup_id + "/" + name)
        if path.stat().st_size != row["bytes"] or digest(path) != row["sha256"]:
            raise DataError("备份文件指纹不符。")
        if format_name == "jev-backup-v1":
            with closing(open_read(path)) as db:
                if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise DataError("备份数据库完整性检查失败。")
        elif name == "database.sql":
            header = path.read_bytes()[:4096]
            if b"MySQL dump" not in header:
                raise DataError("MySQL备份文件头无效。")
    return {"id": backup_id, "verified": True, "files": len(names), "path": str(base),
            "engine": manifest.get("engine", "sqlite"),
            "native_verification": manifest.get("native_verification", "sqlite-integrity-check")}


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def copy_table(source, target, table):
    schema = source.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if not schema:
        return 0
    exists = target.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    cols = [r[1] for r in source.execute("PRAGMA table_info(" + quote(table) + ")")]
    query = "SELECT rowid," + ','.join(map(quote, cols)) + " FROM " + quote(table) + " ORDER BY rowid"
    if exists:
        if [r[1] for r in target.execute("PRAGMA table_info(" + quote(table) + ")")] != cols:
            raise DataError("目标表结构冲突，未切换存储。")
        a, b = source.execute(query), target.execute(query)
        while True:
            aa, bb = a.fetchmany(1000), b.fetchmany(1000)
            if aa != bb:
                raise DataError("目标表已有不同数据，未覆盖或切换存储。")
            if not aa:
                break
    else:
        target.execute(schema[0])
        cursor = source.execute(query)
        while rows := cursor.fetchmany(1000):
            target.executemany("INSERT INTO " + quote(table) + "(rowid," + ','.join(map(quote, cols)) + ") VALUES(" + ','.join('?' for _ in range(len(cols)+1)) + ")", rows)
        for row in source.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (table,)):
            target.execute(row[0])
        # Compare complete values and rowids after copy, not only counts.
        copy_table(source, target, table)
    # AUTOINCREMENT high-water marks survive deletion; preserve them to avoid ID reuse.
    if source.execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'").fetchone():
        sequence = source.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
        if sequence:
            current = target.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
            if current:
                target.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (max(sequence[0], current[0]), table))
            else:
                target.execute("INSERT INTO sqlite_sequence(name,seq) VALUES(?,?)", (table, sequence[0]))
    return source.execute("SELECT count(*) FROM " + quote(table)).fetchone()[0]


def _upgrade_unified_sqlite(root: Path) -> bool:
    """Apply repository-owned SQLite schema upgrades before portability checks."""
    initial = inspect_source(root, "unified")
    if not initial['profile_marker_ok']:
        raise DataError('当前存储合同标记与实际对象不一致，拒绝整理。')
    if initial['contract_ok']:
        return mark_current_profile(safe_path(root, 'sqlite.db')) if not initial['include_legacy'] else False
    core = safe_path(root, "sqlite.db")
    cache = safe_path(root, "cache.db")
    before = {
        "core": digest(core) if core.exists() else "",
        "cache": digest(cache) if cache.exists() else "",
    }
    from .core.attendance.storage import AttendanceStore
    from .core.kingdee.storage import KingdeeStore
    from .gateway.storage import GatewayStore

    GatewayStore(core)
    kingdee = KingdeeStore(core)
    if legacy_tables_present(root):
        AttendanceStore(cache, job_path=core).close()
    else:
        # An empty cache is intentional; retired attendance tables must not reappear.
        with closing(sqlite_connect(cache)) as db:
            db.execute('PRAGMA user_version=1')
    kingdee.close()
    for path in (core, cache):
        with closing(sqlite_connect(path, timeout=2)) as database:
            busy, _, _ = database.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if busy or database.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
                raise DataError("统一SQLite升级后无法取得独占维护权限。")
    report = inspect_source(root, "unified")
    if not report["contract_ok"]:
        raise DataError("统一SQLite升级后仍未通过存储合同核对，未继续迁移。")
    if not report["include_legacy"]:
        mark_current_profile(core)
    after = {"core": digest(core), "cache": digest(cache)}
    return before != after


def migrate(root, *, held_service_guard=False):
    from .runtime import service_guard
    guard = None
    if not held_service_guard:
        guard = service_guard(root)
        if not guard.acquire():
            raise DataError("请先停止当前安装的JEV服务，再整理数据。")
    try:
        with data_lock(root):
            if unified(root):
                upgraded = _upgrade_unified_sqlite(root)
                return {"layout": "unified", "changed": upgraded,
                        "schema_upgraded": upgraded}
            old_backup = _backup(root, True, "before-migration") if any(safe_path(root, n).exists() for n in FILES) else None
            staging = safe_path(root, ".jev-migration-" + uuid.uuid4().hex); staging.mkdir()
            for name in ("sqlite.db", "cache.db"):
                source = safe_path(root, name)
                if source.exists():
                    snapshot(source, staging / name)
            counts = {}
            with closing(sqlite_connect(staging / "sqlite.db")) as core, closing(sqlite_connect(staging / "cache.db")) as cache:
                for name, allowed in LEGACY_TABLES.items():
                    source_path = safe_path(root, name)
                    if not source_path.exists():
                        continue
                    with closing(open_read(source_path)) as source:
                        tables = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
                        if tables - allowed - LEGACY_AUXILIARY_TABLES:
                            raise DataError("遗留库含未知业务表，请先审核迁移映射。")
                        for table in sorted(tables - LEGACY_AUXILIARY_TABLES):
                            counts[table] = copy_table(source, cache if table in CACHE_TABLES else core, table)
                core.execute("CREATE TABLE _jev_storage_layout(id INTEGER PRIMARY KEY,version INTEGER NOT NULL)")
                core.execute("INSERT INTO _jev_storage_layout VALUES(1,1)")
                for db in (cache, core):
                    db.commit()
                    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                        raise DataError("整理后完整性检查失败，未切换。")
                    db.execute("PRAGMA journal_mode=DELETE")
            schema_upgraded = _upgrade_unified_sqlite(staging)
            # Service guard excludes all managed writers. Flush old WAL before replacement.
            for name in ("cache.db", "sqlite.db"):
                target = safe_path(root, name)
                if target.exists():
                    with closing(sqlite_connect(target, timeout=2)) as db:
                        busy, _, _ = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                        if busy:
                            raise DataError("数据库仍被占用，未切换。")
                        if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
                            raise DataError("数据库无法取得独占维护权限。")
            # Core marker is the last commit point. Until then startup stays legacy;
            # a retry verifies an already copied cache rather than overwriting conflict data.
            os.replace(staging / "cache.db", safe_path(root, "cache.db"))
            os.replace(staging / "sqlite.db", safe_path(root, "sqlite.db"))
            staging.rmdir()
            return {"layout": "unified", "changed": True, "copied_rows": counts,
                    "backup": old_backup, "legacy_files_retained": True,
                    "schema_upgraded": schema_upgraded}
    finally:
        if guard is not None:
            guard.release()


def status(root):
    from .database_import import integration_counts
    _, saved = read_config(root / "jev.env")
    mode = "legacy" if legacy(root) else "unified"
    active_paths = paths(root)
    engine = saved.get("JEV_STORAGE_ENGINE", "sqlite")
    rollback_available = (
        engine in {"mssql", "mysql"}
        and saved.get("JEV_STORAGE_TARGET") == engine
        and safe_path(root, ".jev-external-migration.json").is_file()
    )
    return {"engine": engine, "layout": mode, "target": saved.get("JEV_STORAGE_TARGET", "sqlite"),
            "integration": integration_counts(active_paths["core"]) if engine == "sqlite" else
                {"available": False, "message": "当前为外部运行库；连接和任务以该外部数据库为准，不读取本机 SQLite 计数。"},
            "core_import_available": engine == "sqlite",
            "external_switch_available": mode == "unified" and engine == "sqlite" and saved.get("JEV_STORAGE_TARGET") in {"mssql", "mysql"},
            "external_rollback_available": rollback_available,
            "switch_message": ("外部仓储适配已可迁移；必须停服并使用专用空目标库。" if engine == "sqlite" else
                               "当前运行于外部数据库；回退会先备份外部库，无新增写入时核对后直切，有新增写入时反向迁移该安装合同内的全部表。"),
            "files": [{"role": role, "path": str(path), "bytes": path.stat().st_size if path.exists() else 0}
                      for role, path in active_paths.items()],
            "drivers": driver_status(), "backups": backup_history(root),
            "portability": portability_summary(),
            "backup_status": _backup_state(root),
            "backup_directory": str(safe_path(root, "backups")),
            "backup_consistency": "在线备份逐库一致；跨库时间点一致备份请先停服。"}


def _write_internal_setting(path: Path, key: str, value: str) -> None:
    from .releases.configuration import managed_edit
    from .settings_api import configuration_lock
    with managed_edit(path), configuration_lock(path):
        _write_internal_setting_unlocked(path, key, value)


def _write_internal_setting_unlocked(path: Path, key: str, value: str) -> None:
    raw, _ = read_config(path)
    lines = raw.decode("utf-8-sig").splitlines()
    output = []
    replaced = False
    for line in lines:
        current = line.split("=", 1)[0].strip() if "=" in line and not line.strip().startswith("#") else ""
        if current == key:
            if not replaced:
                output.append(f'{key}="{value}"')
                replaced = True
        else:
            output.append(line)
    if not replaced:
        output.append(f'{key}="{value}"')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".jev-storage-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write("\n".join(output) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def _normalized(value):
    if value is None:
        return value
    # SQL Server BIT values are returned as bool while SQLite persists the
    # same portable contract as INTEGER 0/1.  Digest both representations as
    # the canonical SQLite value so a safe reverse migration can be verified.
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (str, int, float)):
        return value
    return str(value)


def _row_digest(rows) -> str:
    hasher = hashlib.sha256()
    for row in rows:
        encoded = json.dumps([_normalized(value) for value in row], ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8")
        hasher.update(len(encoded).to_bytes(8, "big"))
        hasher.update(encoded)
    return hasher.hexdigest()


def _sqlite_table_snapshot(root: Path) -> dict[str, dict]:
    """Read the portable SQLite rows in the same stable order as migration."""
    source_paths = paths(root)
    sources = {
        "core": open_read(source_paths["core"]),
        "cache": open_read(source_paths["cache"]),
    }
    try:
        result = {}
        for table in (CREATE_ORDER if legacy_tables_present(root) else CURRENT_CREATE_ORDER):
            contract = PORTABLE_TABLES[table]
            columns = [column.name for column in contract.columns]
            row_order = ",".join(quote(name) for name in contract.primary_key)
            rows = sources[contract.database].execute(
                f"SELECT {','.join(quote(name) for name in columns)} "
                f"FROM {quote(table)} ORDER BY {row_order}"
            ).fetchall()
            result[table] = {
                "rows": rows,
                "count": len(rows),
                "digest": _row_digest(rows),
            }
        return result
    finally:
        for source in sources.values():
            source.close()


def _external_table_snapshot(connection, engine: str) -> dict:
    """Capture all business rows plus allocation high-water marks."""
    from .storage_external import verify_target_schema
    schema = verify_target_schema(connection, engine)
    if not schema['contract_ok']:
        raise DataError('外部核心库合同不完整，不能反向迁移。')
    order = CREATE_ORDER if schema['business_tables'] == len(CREATE_ORDER) else CURRENT_CREATE_ORDER
    q = (lambda name: f"[{name}]") if engine == "mssql" else (lambda name: f"`{name}`")
    cursor = connection.cursor()
    try:
        tables = {}
        for table in order:
            contract = PORTABLE_TABLES[table]
            columns = [column.name for column in contract.columns]
            row_order = ",".join(q(name) for name in contract.primary_key)
            cursor.execute(
                f"SELECT {','.join(q(name) for name in columns)} "
                f"FROM {q(table)} ORDER BY {row_order}"
            )
            rows = [tuple(row) for row in cursor.fetchall()]
            tables[table] = {
                "rows": rows,
                "count": len(rows),
                "digest": _row_digest(rows),
            }
        cursor.execute(
            f"SELECT {q('name')},{q('value')} FROM {q('_jev_sequence_counters')} "
            f"ORDER BY {q('name')}"
        )
        counters = {str(row[0]): int(row[1]) for row in cursor.fetchall()}
        identities = {}
        for (table, _column), strategy in GENERATED_COLUMNS.items():
            if strategy != "identity" or table not in tables:
                continue
            if engine == "mssql":
                cursor.execute(f"SELECT CONVERT(bigint, IDENT_CURRENT(N'{table}'))")
                row = cursor.fetchone()
                identities[table] = int(row[0] or 0) if row else 0
            else:
                cursor.execute(
                    "SELECT AUTO_INCREMENT FROM INFORMATION_SCHEMA.TABLES "
                    "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s",
                    (table,),
                )
                row = cursor.fetchone()
                identities[table] = max(0, int(row[0] or 1) - 1) if row else 0
        return {"tables": tables, "counters": counters, "identities": identities}
    finally:
        cursor.close()


def _sqlite_value(value):
    if value is None or isinstance(value, (str, int, float, bytes)):
        return value
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return str(value)


def _build_sqlite_from_external(staging: Path, external: dict) -> dict[str, dict]:
    """Build a complete two-file SQLite layout without touching live files."""
    from .core.attendance.storage import AttendanceStore
    from .core.kingdee.storage import KingdeeStore
    from .gateway.storage import GatewayStore
    from .storage_portability import inspect_source

    order = contract_order(external["tables"])
    core_path = staging / "sqlite.db"
    cache_path = staging / "cache.db"
    KingdeeStore(core_path).close()
    GatewayStore(core_path)
    if order == CREATE_ORDER:
        AttendanceStore(cache_path, job_path=core_path).close()
    databases = {
        "core": sqlite_connect(core_path),
        "cache": sqlite_connect(cache_path),
    }
    try:
        for database in databases.values():
            database.execute("PRAGMA foreign_keys=OFF")
        for table in reversed(order):
            contract = PORTABLE_TABLES[table]
            databases[contract.database].execute(f"DELETE FROM {quote(table)}")
        core = databases["core"]
        core.execute("DELETE FROM _jev_sequence_counters")
        for table in order:
            contract = PORTABLE_TABLES[table]
            columns = [column.name for column in contract.columns]
            rows = external["tables"][table]["rows"]
            if rows:
                sql = (
                    f"INSERT INTO {quote(table)} ({','.join(quote(name) for name in columns)}) "
                    f"VALUES ({','.join('?' for _ in columns)})"
                )
                normalized = [tuple(_sqlite_value(value) for value in row) for row in rows]
                for start in range(0, len(normalized), 500):
                    databases[contract.database].executemany(sql, normalized[start:start + 500])
        for (table, column), strategy in GENERATED_COLUMNS.items():
            if table not in order:
                continue
            high = max(
                [int(row[[item.name for item in PORTABLE_TABLES[table].columns].index(column)] or 0)
                 for row in external["tables"][table]["rows"]] or [0]
            )
            if strategy == "monotonic":
                high = max(high, int(external["counters"].get(table, 0)))
                core.execute(
                    "INSERT INTO _jev_sequence_counters(name,value) VALUES(?,?) "
                    "ON CONFLICT(name) DO UPDATE SET value=MAX(value,excluded.value)",
                    (table, high),
                )
            else:
                high = max(high, int(external["identities"].get(table, 0)))
                database = databases[PORTABLE_TABLES[table].database]
                current = database.execute(
                    "SELECT seq FROM sqlite_sequence WHERE name=?", (table,)
                ).fetchone()
                if current:
                    database.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (high, table))
                else:
                    database.execute("INSERT INTO sqlite_sequence(name,seq) VALUES(?,?)", (table, high))
        core.execute(
            "CREATE TABLE IF NOT EXISTS _jev_storage_layout("
            "id INTEGER PRIMARY KEY,version INTEGER NOT NULL)"
        )
        core.execute(
            "INSERT INTO _jev_storage_layout(id,version) VALUES(1,1) "
            "ON CONFLICT(id) DO UPDATE SET version=excluded.version"
        )
        for database in databases.values():
            database.commit()
            if database.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise DataError("外部数据反向整理后的SQLite完整性检查失败。")
            database.execute("PRAGMA journal_mode=DELETE")
    finally:
        for database in databases.values():
            database.close()
    report = inspect_source(staging, "unified")
    if not report["contract_ok"]:
        raise DataError("外部数据反向整理后的存储合同核验失败。")
    verification = _sqlite_table_snapshot(staging)
    for table in order:
        expected = external["tables"][table]
        if (verification[table]["count"] != expected["count"]
                or verification[table]["digest"] != expected["digest"]):
            raise DataError("外部数据反向整理后的内容指纹不一致。")
    return verification


def migrate_to_external(root: Path, *, held_service_guard: bool = False):
    """Copy the complete current or legacy profile without dropping preserved data."""
    from .runtime import service_guard
    from .storage_external import connect_external, create_target_schema, target_tables

    guard = None
    if not held_service_guard:
        guard = service_guard(root)
        if not guard.acquire():
            raise DataError("请先停止当前安装的JEV服务，再迁移外部数据库。")
    try:
        with data_lock(root):
            if not unified(root):
                raise DataError("请先完成SQLite统一双库整理。")
            env_path = root / "jev.env"
            _, saved = read_config(env_path)
            engine = saved.get("JEV_STORAGE_TARGET", "sqlite")
            if engine not in {"mssql", "mysql"}:
                raise DataError("请选择MSSQL或MySQL目标数据库。")
            if saved.get("JEV_STORAGE_ENGINE", "sqlite") != "sqlite":
                raise DataError("当前运行数据库已不是SQLite，未重复迁移。")
            order = CREATE_ORDER if legacy_tables_present(root) else CURRENT_CREATE_ORDER
            preflight = migration_preflight(root, saved, "unified")
            if not preflight["ready_for_external_migration"]:
                raise DataError("外部迁移预检未通过，未连接或写入目标数据库。")
            before = _backup(root, True, "before-external-migration")
            target = connect_external(saved)
            try:
                existing = target_tables(target, engine)
                if existing:
                    raise DataError("目标数据库不是空库，未创建或覆盖业务表。")
                schema = create_target_schema(target, engine, include_legacy=order == CREATE_ORDER)
                source_paths = paths(root)
                sources = {
                    "core": sqlite_connect(source_paths["core"]),
                    "cache": sqlite_connect(source_paths["cache"]),
                }
                try:
                    cursor = target.cursor()
                    counts = {}
                    digests = {}
                    try:
                        for table in order:
                            contract = PORTABLE_TABLES[table]
                            source = sources[contract.database]
                            columns = [column.name for column in contract.columns]
                            quoted_source = '"' + table + '"'
                            row_order = ",".join('"' + name + '"' for name in contract.primary_key)
                            selected_columns = ",".join('"' + name + '"' for name in columns)
                            rows = source.execute(
                                f"SELECT {selected_columns} "
                                f"FROM {quoted_source} ORDER BY {row_order}"
                            ).fetchall()
                            counts[table] = len(rows)
                            digests[table] = _row_digest(rows)
                            if not rows:
                                continue
                            q = (lambda name: f"[{name}]") if engine == "mssql" else (lambda name: f"`{name}`")
                            identity = any(
                                column.generated == "identity" for column in contract.columns
                            )
                            if engine == "mssql" and identity:
                                cursor.execute(f"SET IDENTITY_INSERT {q(table)} ON")
                            sql = (
                                f"INSERT INTO {q(table)} ({','.join(q(name) for name in columns)}) "
                                f"VALUES ({','.join('%s' for _ in columns)})"
                            )
                            for start in range(0, len(rows), 500):
                                cursor.executemany(sql, rows[start:start + 500])
                            if engine == "mssql" and identity:
                                cursor.execute(f"SET IDENTITY_INSERT {q(table)} OFF")
                        for (table, column), strategy in GENERATED_COLUMNS.items():
                            if table not in order:
                                continue
                            q = (lambda name: f"[{name}]") if engine == "mssql" else (lambda name: f"`{name}`")
                            high = sources[PORTABLE_TABLES[table].database].execute(
                                f'SELECT COALESCE(MAX("{column}"),0) FROM "{table}"'
                            ).fetchone()[0]
                            if strategy == "monotonic":
                                cursor.execute(
                                    f"UPDATE {q('_jev_sequence_counters')} SET {q('value')}=%s WHERE {q('name')}=%s",
                                    (high, table),
                                )
                            elif engine == "mssql":
                                cursor.execute(f"DBCC CHECKIDENT ({q(table)}, RESEED, {int(high)})")
                            else:
                                cursor.execute(f"ALTER TABLE {q(table)} AUTO_INCREMENT = {int(high) + 1}")
                        target.commit()
                    except BaseException:
                        target.rollback()
                        raise
                    finally:
                        cursor.close()
                    verification = {}
                    cursor = target.cursor()
                    try:
                        for table in order:
                            contract = PORTABLE_TABLES[table]
                            q = (lambda name: f"[{name}]") if engine == "mssql" else (lambda name: f"`{name}`")
                            columns = [column.name for column in contract.columns]
                            row_order = ",".join(q(name) for name in contract.primary_key)
                            cursor.execute(
                                f"SELECT {','.join(q(name) for name in columns)} FROM {q(table)} ORDER BY {row_order}"
                            )
                            rows = cursor.fetchall()
                            verification[table] = {
                                "rows": len(rows),
                                "digest": _row_digest(rows),
                                "matches": len(rows) == counts[table] and _row_digest(rows) == digests[table],
                            }
                    finally:
                        cursor.close()
                    if not all(row["matches"] for row in verification.values()):
                        raise DataError("目标数据库内容指纹不一致，未切换运行数据库。")
                finally:
                    for source in sources.values():
                        source.close()
                from .storage_external import core_identity
                database_identity = core_identity(target, engine)
            finally:
                target.close()
            manifest = {
                "format": "jev-external-migration-v1",
                "database_identity": database_identity,
                "created_at": datetime.now(UTC).isoformat(),
                "engine": engine,
                "database": saved.get("JEV_STORAGE_DATABASE", ""),
                "backup_id": before["id"],
                "schema": schema,
                "tables": verification,
            }
            pending = safe_path(root, ".jev-external-migration.tmp")
            pending.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(pending, safe_path(root, ".jev-external-migration.json"))
            _write_internal_setting(env_path, "JEV_STORAGE_ENGINE", engine)
            return {"engine": engine, "switched": True, "tables": len(verification),
                    "rows": sum(row["rows"] for row in verification.values()),
                    "backup": before, "contract_ok": schema["contract_ok"]}
    finally:
        if guard is not None:
            guard.release()


def rollback_from_external(root: Path, *, held_service_guard: bool = False):
    """Safely return an external runtime to SQLite, preserving all newer rows."""
    from .runtime import service_guard
    from .storage_external import connect_external

    guard = None
    if not held_service_guard:
        guard = service_guard(root)
        if not guard.acquire():
            raise DataError("请先停止当前安装的JEV服务，再回退运行数据库。")
    try:
        with data_lock(root):
            root = Path(root).resolve()
            env_path = root / "jev.env"
            _, saved = read_config(env_path)
            engine = saved.get("JEV_STORAGE_ENGINE", "sqlite")
            if engine not in {"mssql", "mysql"} or saved.get("JEV_STORAGE_TARGET") != engine:
                raise DataError("当前运行数据库不是可回退的MSSQL/MySQL配置。")
            from .collection.storage_retirement_external import assert_ready
            from .collection.storage_retirement_alignment import assert_local_ready
            assert_ready(saved)
            assert_local_ready(root)
            migration_path = safe_path(root, ".jev-external-migration.json")
            try:
                migration = json.loads(migration_path.read_text("utf-8"))
            except (OSError, ValueError, TypeError):
                raise DataError("缺少可核验的外部迁移清单，禁止直接回退。") from None
            if (migration.get("format") != "jev-external-migration-v1"
                    or migration.get("engine") != engine
                    or migration.get("database") != saved.get("JEV_STORAGE_DATABASE")
                    or not isinstance(migration.get("tables"), dict)):
                raise DataError("外部迁移清单与当前运行数据库不一致，禁止回退。")

            try:
                order = contract_order(migration['tables'])
            except ValueError:
                raise DataError('外部迁移清单范围不符合完整存储合同，禁止回退。') from None
            target = connect_external(saved)
            try:
                external = _external_table_snapshot(target, engine)
            finally:
                target.close()
            if set(external['tables']) != set(order):
                raise DataError('外部核心库范围已变化，请核对退役或迁移清单，禁止回退。')
            external_matches_migration = all(
                external["tables"][table]["count"] == migration["tables"][table]["rows"]
                and external["tables"][table]["digest"] == migration["tables"][table]["digest"]
                for table in order
            )
            local = None
            local_matches_migration = False
            if unified(root):
                try:
                    local = _sqlite_table_snapshot(root)
                except (OSError, ValueError):
                    local = None
                if local is not None:
                    if set(local) != set(order):
                        raise DataError("本地SQLite存储合同范围与迁移清单不一致，禁止回退或覆盖。")
                    local_matches_migration = all(
                        local[table]["count"] == migration["tables"][table]["rows"]
                        and local[table]["digest"] == migration["tables"][table]["digest"]
                        for table in order
                    )

            external_backup = _external_backup(root, saved, "before-external-rollback")
            mode = "direct" if external_matches_migration and local_matches_migration else "reverse-migration"
            local_backup = None
            verification = local
            if mode == "reverse-migration":
                if local is not None:
                    local_backup = _backup(root, True, "before-external-rollback-local")
                staging = safe_path(root, ".jev-external-rollback-" + uuid.uuid4().hex)
                staging.mkdir()
                try:
                    verification = _build_sqlite_from_external(staging, external)
                    # External remains active until both files are published and
                    # jev.env is switched, so partial replacement is retry-safe.
                    for name in ("cache.db", "sqlite.db"):
                        target_path = safe_path(root, name)
                        if target_path.exists():
                            with closing(sqlite_connect(target_path, timeout=2)) as database:
                                busy, _, _ = database.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                                if busy:
                                    raise DataError("本地SQLite仍被占用，未执行回退。")
                                if database.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
                                    raise DataError("本地SQLite无法取得独占维护权限。")
                    os.replace(staging / "cache.db", safe_path(root, "cache.db"))
                    os.replace(staging / "sqlite.db", safe_path(root, "sqlite.db"))
                finally:
                    if staging.exists():
                        shutil.rmtree(staging)

            rollback_manifest = {
                "format": "jev-external-rollback-v1",
                "created_at": datetime.now(UTC).isoformat(),
                "from_engine": engine,
                "database": saved.get("JEV_STORAGE_DATABASE", ""),
                "mode": mode,
                "external_backup_id": external_backup["id"],
                "local_backup_id": local_backup["id"] if local_backup else None,
                "external_matches_migration": external_matches_migration,
                "local_matches_migration": local_matches_migration,
                "tables": {
                    table: {
                        "rows": verification[table]["count"],
                        "digest": verification[table]["digest"],
                        "matches_external": (
                            verification[table]["count"] == external["tables"][table]["count"]
                            and verification[table]["digest"] == external["tables"][table]["digest"]
                        ),
                    }
                    for table in order
                },
            }
            if not all(row["matches_external"] for row in rollback_manifest["tables"].values()):
                raise DataError("回退前最终内容指纹不一致，运行数据库未切换。")
            pending = safe_path(root, ".jev-external-rollback.tmp")
            pending.write_text(
                json.dumps(rollback_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(pending, safe_path(root, ".jev-external-rollback.json"))
            _write_internal_setting(env_path, "JEV_STORAGE_ENGINE", "sqlite")
            return {
                "engine": "sqlite",
                "switched": True,
                "mode": mode,
                "tables": len(order),
                "rows": sum(external["tables"][table]["count"] for table in order),
                "external_backup": external_backup,
                "local_backup": local_backup,
            }
    finally:
        if guard is not None:
            guard.release()


def preflight(root):
    _, saved = read_config(root / "jev.env")
    mode = "legacy" if legacy(root) else "unified"
    return migration_preflight(root, saved, mode)


def _backup_state(root):
    p = safe_path(root, ".jev-backup-state.json")
    try:
        value = json.loads(p.read_text("utf-8"))
        return {k: value[k] for k in ("status", "at", "id", "message") if k in value}
    except (OSError, ValueError, TypeError):
        return {}


class BackupScheduler:
    def __init__(self, root, enabled, interval_hours=24, include_cache=True):
        self.root, self.enabled = root, enabled
        self.interval = max(1, int(interval_hours)) * 3600
        self.include_cache = include_cache
        self.stop_event = threading.Event()
        self.thread = None

    def run_once(self):
        try:
            result = backup(self.root, self.include_cache, "automatic")
            state = {"status": "success", "id": result["id"], "message": "自动备份完成"}
        except Exception:  # noqa: BLE001 - backup failure must not stop business service
            state = {"status": "failed", "message": "自动备份失败，请检查磁盘空间、权限及数据库完整性。"}
        state["at"] = datetime.now(UTC).isoformat()
        path = safe_path(self.root, ".jev-backup-state.json")
        temp = safe_path(self.root, ".jev-backup-state-" + uuid.uuid4().hex + ".tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
        return state

    def _run(self):
        retry_after = 0
        while not self.stop_event.is_set():
            try:
                records = backup_history(self.root)
                previous = max((datetime.fromisoformat(x["created_at"]).timestamp() for x in records if x.get("created_at")), default=0)
                if time.time() - previous >= self.interval and time.monotonic() >= retry_after:
                    result = self.run_once()
                    retry_after = time.monotonic() + (min(self.interval, 3600) if result["status"] == "failed" else 60)
            except Exception:  # noqa: BLE001 - backup failure must not stop business service
                import logging
                logging.getLogger(__name__).warning("Backup scheduling failed; inspect data management status")
            self.stop_event.wait(60)

    def start(self):
        if self.enabled:
            self.thread = threading.Thread(target=self._run, name="jev-backup", daemon=True)
            self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=70)
