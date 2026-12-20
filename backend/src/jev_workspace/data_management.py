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
from sqlite3 import DatabaseError

from .db_drivers import driver_status, sqlite_connect
from .settings_api import read_config
from .storage_names import physical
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
            from .mssql_core_migration import _connect
            db = _connect(saved, autocommit=True)
            cursor = None
            server_file = None
            try:
                cursor = db.cursor()
                quoted_database = "[" + database.replace("]", "]]" ) + "]"
                cursor.execute("SELECT CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS nvarchar(4000))")
                row = cursor.fetchone()
                if not row or not row[0]:
                    # Manual, scheduled and rollback backups use the same instance
                    # backup path; never change registry settings or guess a directory.
                    cursor.execute(r"""DECLARE @path nvarchar(4000);
                        EXEC master.dbo.xp_instance_regread N'HKEY_LOCAL_MACHINE',
                            N'Software\Microsoft\MSSQLServer\MSSQLServer', N'BackupDirectory', @path OUTPUT;
                        SELECT @path""")
                    row = cursor.fetchone()
                if not row or not row[0]:
                    raise DataError("MSSQL未提供默认备份目录。")
                server_file = Path(str(row[0])) / ("JEV-" + uuid.uuid4().hex + ".bak")
                quoted_path = str(server_file).replace("'", "''")
                cursor.execute(
                    f"BACKUP DATABASE {quoted_database} TO DISK=N'{quoted_path}' "
                    "WITH COPY_ONLY, INIT, CHECKSUM, STATS=10"
                )
                if reason == "before-external-rollback":
                    try:
                        cursor.execute(f"RESTORE VERIFYONLY FROM DISK=N'{quoted_path}' WITH CHECKSUM")
                    except Exception:  # noqa: BLE001 - driver details are private
                        raise DataError("原生备份 RESTORE VERIFYONLY 核验失败，请核对还原验证权限和备份完整性；未回退。") from None
                if not server_file.is_file():
                    raise DataError("MSSQL备份文件位于远程服务器，当前单机工具无法收集。")
                shutil.move(str(server_file), target)
                native_verification = ("sqlserver-copy-only-checksum-verifyonly" if reason == "before-external-rollback"
                                       else "sqlserver-copy-only-checksum")
            except DataError:
                raise
            except Exception:  # noqa: BLE001 - driver diagnostics may expose local details
                raise DataError("MSSQL原生备份或VERIFYONLY核验失败。") from None
            finally:
                if cursor is not None:
                    cursor.close()
                db.close()
                if server_file is not None:
                    server_file.unlink(missing_ok=True)
        else:
            tool_value = saved.get("JEV_STORAGE_BACKUP_TOOL", "").strip()
            tool = Path(tool_value).expanduser().resolve() if tool_value else None
            if tool and (not tool.is_file() or tool.name.casefold() != "mysqldump.exe"):
                raise DataError("已配置的 MySQL 备份工具无效，请核对 mysqldump.exe 路径。")
            if not tool:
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
            except (OSError, subprocess.TimeoutExpired):
                raise DataError("MySQL 备份工具执行失败或超时，请核对路径、权限与磁盘空间。") from None
            finally:
                env.pop("MYSQL_PWD", None)
            if result.returncode or not target.is_file() or target.stat().st_size < 256:
                raise DataError("MySQL 导出失败，请核对 mysqldump、TLS 证书、连接和导出权限。")
            with target.open("rb") as stream:
                header = stream.read(4096)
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
        if saved.get("JEV_STORAGE_ENGINE", "sqlite") not in {"sqlite", "mssql", "mysql"}:
            raise DataError("运行库类型无效，未使用本地副本备份。")
        external_core = saved.get("JEV_STORAGE_ENGINE", "sqlite") in {"mssql", "mysql"}
        result = _external_backup(root, saved, reason) if external_core else _backup(root, include_cache, reason)
        from .collection_store import configuration
        try:
            target = configuration(saved)
            collection = None
            if target["JEV_STORAGE_TARGET"] != "sqlite":
                target["JEV_STORAGE_ENGINE"] = target["JEV_STORAGE_TARGET"]
                target["JEV_STORAGE_BACKUP_TOOL"] = saved.get("JEV_STORAGE_BACKUP_TOOL", "")
                collection = _external_backup(root, target, reason + "-collection")
            elif external_core and (root / "JEV_SC.db").exists():
                collection = _backup(root, False, reason + "-collection", only_files=("JEV_SC.db",))
            if collection:
                result["collection_backup"] = collection
            label = {"sqlite": "SQLite", "mssql": "SQL Server", "mysql": "MySQL"}[saved.get("JEV_STORAGE_ENGINE", "sqlite")]
            result["message"] = label + " 备份已保存，可在备份记录中校验。"
            return result
        except Exception:  # noqa: BLE001 - collection drivers must not expose connection details after a partial backup
            raise DataError("核心库备份已保存，但独立采集库备份失败。请查看备份列表并核对采集连接、权限及MySQL备份工具；本次不算完整成功。") from None


def backup_history(root, *, backup_id=None):
    base = safe_path(root, "backups")
    if not base.exists():
        return []
    rows = []
    if backup_id is not None and not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{8}", str(backup_id)):
        return []
    candidates = [base / str(backup_id)] if backup_id is not None else sorted(base.iterdir(), reverse=True)
    for path in candidates:
        if not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{8}", path.name):
            continue
        safe_path(root, "backups/" + path.name)
        manifest_path = safe_path(root, "backups/" + path.name + "/manifest.json")
        try:
            value = json.loads(manifest_path.read_text("utf-8"))
            # A retained SQLite snapshot is not a backup of the active SQL Server.
            if value["format"] == "jev-backup-v1":
                engine = "sqlite"
            elif value["format"] == "jev-backup-v2-external" and value["engine"] in ("mssql", "mysql"):
                engine = value["engine"]
            else:
                raise ValueError("备份格式不正确")
            datetime.fromisoformat(value["created_at"])
            if not isinstance(value["files"], list) or not value["files"]:
                raise ValueError("备份清单缺失文件")
            collection = ("collection_target" in value or str(value["reason"]).endswith(("-collection", "-target"))
                          or (engine == "sqlite" and len(value["files"]) == 1 and value["files"][0]["path"] == "JEV_SC.db"))
            rows.append({"id": path.name, "engine": engine, "collection": collection,
                         "database": value.get("database", ""),
                         "created_at": value["created_at"], "reason": value["reason"],
                         "files": len(value["files"]), "bytes": sum(x["bytes"] for x in value["files"])})
        except (OSError, ValueError, KeyError, TypeError):
            rows.append({"id": path.name, "reason": "清单不可读", "files": 0, "bytes": 0})
    return rows[:30]


def verify_backup(root, backup_id):
    try:
        return _verify_backup(root, backup_id)
    except DataError:
        raise
    except FileNotFoundError:
        raise DataError("备份清单或文件缺失，请刷新备份记录并核对备份目录。") from None
    except (OSError, DatabaseError, ValueError, TypeError, KeyError, AttributeError):
        raise DataError("备份清单或文件不可读，请核对文件完整性和读取权限。") from None


def _verify_backup(root, backup_id):
    if not isinstance(backup_id, str) or not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{8}", backup_id):
        raise DataError("备份标识无效。")
    base = safe_path(root, "backups/" + backup_id)
    manifest = json.loads(safe_path(root, "backups/" + backup_id + "/manifest.json").read_text("utf-8"))
    format_name = manifest.get("format")
    if (format_name not in {"jev-backup-v1", "jev-backup-v2-external"}
            or not isinstance(manifest.get("files"), list) or not manifest["files"]):
        raise DataError("备份清单无效。")
    if format_name == "jev-backup-v2-external":
        filename = {"mssql": "database.bak", "mysql": "database.sql"}.get(manifest.get("engine"))
        if not filename or len(manifest["files"]) != 1 or manifest["files"][0]["path"] != filename:
            raise DataError("外部备份文件与数据库类型不匹配。")
    names = set()
    for row in manifest["files"]:
        if not isinstance(row, dict) or type(row.get("bytes")) is not int or row["bytes"] <= 0:
            raise DataError("备份清单中的文件大小无效。")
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
            with path.open("rb") as stream:
                header = stream.read(4096)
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


def _migration_record(root, saved):
    """Local evidence only. Verify live identity again before any rollback."""
    engine = saved.get("JEV_STORAGE_ENGINE")
    if engine not in {"mssql", "mysql"} or saved.get("JEV_STORAGE_TARGET") != engine:
        raise DataError("当前运行库与目标类型不一致，请核对连接配置，不能回退。")
    path = safe_path(root, ".jev-external-migration.json")
    try:
        record = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        raise DataError("迁移清单缺失或不可读，无法核对运行库身份或回退。请核对原安装的 data 目录。") from None
    if (not isinstance(record, dict) or record.get("format") != "jev-external-migration-v1"
            or record.get("engine") != engine or not record.get("database")
            or record["database"] != saved.get("JEV_STORAGE_DATABASE")):
        raise DataError("迁移清单与当前运行库不一致，请核对原安装的库名和配置，不能回退。")
    identity = record.get("database_identity")
    if (not isinstance(identity, list) or len(identity) != (5 if engine == "mssql" else 4)
            or identity[1] != record["database"] or not all(isinstance(v, str) and v for v in identity[:2])
            or type(identity[-1]) is not int or not identity[-1]
            or (engine == "mssql" and (type(identity[2]) is not int or identity[2] <= 4
                                       or not isinstance(identity[3], str) or not identity[3]))
            or (engine == "mysql" and (not isinstance(identity[2], str) or not identity[2]))):
        raise DataError("迁移清单缺少有效的数据库身份，不能回退。")
    tables = record.get("tables")
    try:
        order = contract_order(tables if isinstance(tables, dict) else ())
    except ValueError:
        raise DataError("迁移清单表范围不完整，不能回退。") from None
    for row in tables.values():
        if (not isinstance(row, dict) or type(row.get("rows")) is not int or row["rows"] < 0
                or not isinstance(row.get("digest"), str) or not re.fullmatch(r"[0-9a-f]{64}", row["digest"])
                or row.get("matches") is not True):
            raise DataError("迁移清单行数或指纹无效，不能回退。")
    return record, order


def check_local_core(root):
    """Test the files selected by this installation, not an in-memory driver."""
    layout = _local_layout(root)
    if layout != "unified":
        message = {"uninitialized": "本地 SQLite 尚未初始化，请先核对安装目录。",
                   "legacy": "当前为旧存储，请先备份并整理旧存储。",
                   "unreadable": "无法读取 sqlite.db，请核对文件完整性及读取权限。"}
        raise DataError(message[layout])
    report = inspect_source(root, layout)
    if not report["contract_ok"]:
        for db in report["databases"]:
            name = Path(db["path"]).name
            if not db["exists"]:
                raise DataError(f"缺少 {name}，请核对原安装的 data 目录。")
            if not db["integrity"]:
                raise DataError(f"{name} 完整性检查失败，请核对文件与读取权限。")
        raise DataError("SQLite 表结构或存储标记不一致，请核对原安装的数据库文件。")
    return {"engine": "sqlite", "connected": True, "contract_ok": True,
            "message": "SQLite 核心库和缓存库的结构与完整性检查通过。"}


def check_active_core(root, saved):
    """One explicit GUI check, never the create/adopt path or a startup dependency."""
    from . import storage_external
    from .mssql_core_migration import inspect_active_core

    engine = saved.get("JEV_STORAGE_ENGINE")
    if engine not in {"mssql", "mysql"} or saved.get("JEV_STORAGE_TARGET") != engine:
        raise DataError("运行库和目标类型不一致，请先核对配置。")
    record, _ = _migration_record(root, saved)
    try:
        if engine == "mssql":
            actual = inspect_active_core(saved)
        else:
            with closing(storage_external.connect_external(saved)) as db:
                if not storage_external.verify_target_schema(db, engine)["contract_ok"]:
                    raise DataError("已连接 MySQL，但核心表或字段结构不完整。")
                actual = storage_external.core_identity(db, engine)
    except DataError:
        raise
    except Exception:  # noqa: BLE001 - driver exceptions may include sensitive connection details
        raise DataError("无法核对当前核心库，请检查连接、数据库结构及元数据读取权限。") from None
    if actual != record["database_identity"]:
        raise DataError("已连接，但数据库身份与迁移清单不一致，请核对实例及数据库。")
    return {"engine": engine, "connected": True, "contract_ok": True,
            "message": "连接成功，核心结构和数据库身份核对通过。"}


def _local_layout(root):
    try:
        if unified(root):
            return "unified"
        return "legacy" if any(safe_path(root, name).exists() for name in LEGACY_TABLES) else "uninitialized"
    except (DatabaseError, OSError):
        return "unreadable"


def status(root):
    from .database_import import integration_counts
    _, saved = read_config(root / "jev.env")
    engine = saved.get("JEV_STORAGE_ENGINE", "sqlite")
    rollback_issue = ""
    if engine == "sqlite":
        mode = _local_layout(root)
    else:
        mode = "external"
        try:
            _migration_record(root, saved)
        except DataError as error:
            rollback_issue = str(error)
    active_paths = (paths(root) if mode == "legacy" else
                    {"core": safe_path(root, "sqlite.db"), "cache": safe_path(root, "cache.db")})
    backups = backup_history(root)
    backup_issue = ""
    if engine in ("mysql", "mssql") and not any(
        item.get("engine") == engine and item.get("database") == saved.get("JEV_STORAGE_DATABASE")
        and not item.get("collection") for item in backups
    ):
        label = "SQL Server" if engine == "mssql" else "MySQL"
        backup_issue = f"最近的备份记录中未找到当前 {label} 核心库的备份。其他库的备份不能替代，请执行立即备份并校验。"
    rollback_available = mode == "external" and not rollback_issue
    can_migrate = mode == "unified" and saved.get("JEV_STORAGE_TARGET") in {"mssql", "mysql"}
    return {"engine": engine, "layout": mode, "target": saved.get("JEV_STORAGE_TARGET", "sqlite"),
            "integration": integration_counts(active_paths["core"]) if engine == "sqlite" else
                {"available": False, "message": "当前为外部运行库；连接和任务以该外部数据库为准，不读取本机 SQLite 计数。"},
            "core_import_available": engine == "sqlite",
            "external_switch_available": can_migrate,
            "external_rollback_available": rollback_available, "rollback_issue": rollback_issue,
            "switch_message": ("停服后可迁入专用空库。仅 SQL Server 可确认接入符合要求的已有 JEV 库。" if engine == "sqlite" else
                               "先备份外部库；数据和编号一致时直切，有差异时以外部库重建 SQLite，不合并本地独有修改。"),
            "files": [{"role": role, "path": str(path), "bytes": path.stat().st_size if path.exists() else 0}
                      for role, path in active_paths.items()],
            "drivers": driver_status(), "backups": backups, "backup_issue": backup_issue,
            "portability": portability_summary() | {"external_switch_available": can_migrate},
            "backup_status": _backup_state(root),
            "backup_directory": str(safe_path(root, "backups")),
            "backup_consistency": "自动备份仅在服务运行期间执行，按本次切换后当前库的成功自动备份计时。手动备份不推迟计划。在线备份逐库一致；跨库同一时间点请先停服并暂停外部写入。"}


def _write_internal_setting(path: Path, key: str, value: str, *, expected: bytes | None = None) -> None:
    from .releases.configuration import managed_edit
    from .settings_api import configuration_lock
    with managed_edit(path), configuration_lock(path):
        if expected is not None and path.read_bytes() != expected:
            raise DataError("迁移期间配置已改变，未切换。请核对配置、迁移清单和已保留的目标库。")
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


def _sqlite_highwaters(sources, order):
    # MAX alone reuses allocated numbers after the highest rows are deleted.
    result = {}
    for (table, column), strategy in GENERATED_COLUMNS.items():
        if table not in order:
            continue
        db = sources[PORTABLE_TABLES[table].database]
        maximum = db.execute(f'SELECT COALESCE(MAX({quote(column)}),0) FROM {quote(table)}').fetchone()[0]
        sql = ("SELECT value FROM _jev_sequence_counters WHERE name=?" if strategy == "monotonic"
               else "SELECT seq FROM sqlite_sequence WHERE name=?")
        saved = db.execute(sql, (table,)).fetchone()
        result[table] = max(int(maximum), int(saved[0]) if saved else 0)
    return result


def _sqlite_table_snapshot(root: Path) -> dict[str, dict]:
    """Read the portable SQLite rows in the same stable order as migration."""
    source_paths = paths(root)
    sources = {
        "core": open_read(source_paths["core"]),
        "cache": open_read(source_paths["cache"]),
    }
    try:
        result = {}
        order = CREATE_ORDER if legacy_tables_present(root) else CURRENT_CREATE_ORDER
        highs = _sqlite_highwaters(sources, order)
        for table in order:
            contract = PORTABLE_TABLES[table]
            columns = [column.name for column in contract.columns]
            row_order = ",".join(quote(name) for name in contract.primary_key)
            rows = sources[contract.database].execute(
                f"SELECT {','.join(quote(name) for name in columns)} "
                f"FROM {quote(table)} ORDER BY {row_order}"
            ).fetchall()
            result[table] = {
                "highwater": highs.get(table, 0),
                "rows": rows,
                "count": len(rows),
                "digest": _row_digest(rows),
            }
        return result
    finally:
        for source in sources.values():
            source.close()


def _sqlite_key_order(rows, contract):
    # SQL collations (even BIN2 for supplementary characters) need not order
    # text like SQLite UTF-8 BINARY. Keep the original SQLite digest format.
    names = [column.name for column in contract.columns]
    indexes = [names.index(key) for key in contract.primary_key]
    rows.sort(key=lambda row: tuple(row[index] for index in indexes))


def _external_table_snapshot(connection, engine: str) -> dict:
    """Capture all business rows plus allocation high-water marks."""
    from .storage_external import verify_target_schema
    schema = verify_target_schema(connection, engine)
    if not schema['contract_ok']:
        raise DataError('外部核心库合同不完整，不能反向迁移。')
    order = CREATE_ORDER if schema['business_tables'] == len(CREATE_ORDER) else CURRENT_CREATE_ORDER
    q = (lambda name: f"[{physical(name)}]") if engine == "mssql" else (lambda name: f"`{name}`")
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
            if engine == "mssql":
                _sqlite_key_order(rows, contract)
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
        if engine == "mysql":
            # Read current AUTO_INCREMENT rather than cached information_schema statistics.
            cursor.execute("SET SESSION information_schema_stats_expiry=0")
        for (table, _column), strategy in GENERATED_COLUMNS.items():
            if strategy != "identity" or table not in tables:
                continue
            if engine == "mssql":
                # Before the first insert, a reseed is the *next* number, not the last one.
                cursor.execute(f"SELECT COALESCE(CONVERT(bigint,last_value), "
                               f"CONVERT(bigint,IDENT_CURRENT(N'dbo.{physical(table)}'))-1) "
                               f"FROM sys.identity_columns WHERE object_id=OBJECT_ID(N'dbo.{physical(table)}')")
                row = cursor.fetchone()
                if not row:
                    raise DataError("无法核对 SQL Server 自增列，未回退。")
                identities[table] = int(row[0] or 0)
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


def migrate_to_external(root: Path, *, held_service_guard: bool = False, expected_revision: str | None = None):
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
            env_path = root / "jev.env"
            original, saved = read_config(env_path)
            if expected_revision is not None and expected_revision != hashlib.sha256(original).hexdigest():
                raise DataError("连接配置已改变，请刷新后重新确认迁移目标。")
            engine = saved.get("JEV_STORAGE_TARGET", "sqlite")
            if engine not in {"mssql", "mysql"}:
                raise DataError("请选择MSSQL或MySQL目标数据库。")
            if saved.get("JEV_STORAGE_ENGINE", "sqlite") != "sqlite":
                raise DataError("当前运行数据库已不是SQLite，未重复迁移。")
            if not unified(root):
                raise DataError("请先完成SQLite统一双库整理。")
            order = CREATE_ORDER if legacy_tables_present(root) else CURRENT_CREATE_ORDER
            preflight = migration_preflight(root, saved, "unified")
            if not preflight["ready_for_external_migration"]:
                raise DataError("外部迁移预检未通过，未连接或写入目标数据库。")
            if engine == "mssql":
                from .mssql_core_migration import check_collection, prepare
                check_collection(root, saved)
            before = _backup(root, True, "before-external-migration", only_files=("sqlite.db", "cache.db"))
            verify_backup(root, before["id"])
            if env_path.read_bytes() != original:
                raise DataError("备份期间配置已改变，未连接目标库。")
            preparation = None
            if engine == "mssql":
                target, preparation = prepare(saved)
            else:
                target = connect_external(saved)
            try:
                existing = target_tables(target, engine)
                if existing:
                    raise DataError("目标数据库不是空库，未创建或覆盖业务表。")
                schema = create_target_schema(target, engine, include_legacy=order == CREATE_ORDER,
                                              commit=engine != "mssql")
                if not schema["contract_ok"]:
                    raise DataError("目标结构未通过合同核对，未切换。")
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
                        highs = _sqlite_highwaters(sources, order)
                        if engine == "mysql":
                            # ALTER TABLE commits implicitly: finish DDL before any business inserts.
                            for (table, _), strategy in GENERATED_COLUMNS.items():
                                if strategy == "identity" and table in order and highs[table]:
                                    cursor.execute(f"ALTER TABLE `{table}` AUTO_INCREMENT = {highs[table] + 1}")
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
                            q = (lambda name: f"[{physical(name)}]") if engine == "mssql" else (lambda name: f"`{name}`")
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
                            q = (lambda name: f"[{physical(name)}]") if engine == "mssql" else (lambda name: f"`{name}`")
                            high = highs[table]
                            if strategy == "monotonic":
                                cursor.execute(
                                    f"UPDATE {q('_jev_sequence_counters')} SET {q('value')}=%s WHERE {q('name')}=%s",
                                    (high, table),
                                )
                            elif engine == "mssql":
                                # A newly created, never-filled table uses RESEED itself for its first row.
                                reseed = int(high) if counts[table] else int(high) + 1
                                cursor.execute(f"DBCC CHECKIDENT ({q(table)}, RESEED, {reseed})")
                    finally:
                        cursor.close()
                    verification = {}
                    cursor = target.cursor()
                    try:
                        for table in order:
                            contract = PORTABLE_TABLES[table]
                            q = (lambda name: f"[{physical(name)}]") if engine == "mssql" else (lambda name: f"`{name}`")
                            columns = [column.name for column in contract.columns]
                            row_order = ",".join(q(name) for name in contract.primary_key)
                            cursor.execute(
                                f"SELECT {','.join(q(name) for name in columns)} FROM {q(table)} ORDER BY {row_order}"
                            )
                            rows = cursor.fetchall()
                            if engine == "mssql":
                                _sqlite_key_order(rows, contract)
                            actual_digest = _row_digest(rows)
                            verification[table] = {
                                "rows": len(rows),
                                "digest": actual_digest,
                                "matches": len(rows) == counts[table] and actual_digest == digests[table],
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
                if env_path.read_bytes() != original:
                    raise DataError("迁移期间配置已改变，未切换。")
                if engine == 'mysql':
                    target.commit()
                else:
                    from .core.integrations.org_storage import provision_projection
                    # This existing hook commits at the end. Keep all SQL Server
                    # DDL, rows, digests and projection in that single transaction.
                    provision_projection(target)
            except BaseException:
                target.rollback()
                raise
            finally:
                target.close()
            manifest = {
                "format": "jev-external-migration-v1",
                "database_identity": database_identity,
                "preparation": preparation,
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
            _write_internal_setting(env_path, "JEV_STORAGE_ENGINE", engine, expected=original)
            return {"engine": engine, "switched": True, "tables": len(verification),
                    "message": "迁移及指纹核对完成，下次启动使用目标库。原 SQLite 和备份已保留。",
                    "preparation": preparation,
                    "rows": sum(row["rows"] for row in verification.values()),
                    "backup": before, "contract_ok": schema["contract_ok"]}
    finally:
        if guard is not None:
            guard.release()


def connect_existing_external(root, *, expected_revision, expected_identity):
    """Explicitly adopt a compatible core without inserting or changing target rows."""
    from .mssql_core_migration import check_collection, open_existing
    from .runtime import service_guard
    from .storage_external import core_identity

    guard = service_guard(root)
    if not guard.acquire():
        raise DataError("请先停止当前安装的JEV服务，再接入已有数据库。")
    try:
        with data_lock(root):
            env_path = root / "jev.env"
            original, saved = read_config(env_path)
            if hashlib.sha256(original).hexdigest() != expected_revision:
                raise DataError("连接配置已改变，请刷新后重新确认目标。")
            if saved.get("JEV_STORAGE_ENGINE", "sqlite") != "sqlite" or saved.get("JEV_STORAGE_TARGET") != "mssql":
                raise DataError("只有 SQLite 运行库可以接入已有 SQL Server 目标库，请刷新数据管理。")
            check_collection(root, saved)
            before = _backup(root, True, "before-existing-core", only_files=("sqlite.db", "cache.db"))
            verify_backup(root, before["id"])
            if env_path.read_bytes() != original:
                raise DataError("备份期间配置已改变，未连接目标库。")
            target, preparation = open_existing(saved, expected_identity)
            try:
                snapshot = _external_table_snapshot(target, "mssql")
                identity = core_identity(target, "mssql")
                verification = {
                    table: {"rows": row["count"], "digest": row["digest"], "matches": True}
                    for table, row in snapshot["tables"].items()
                }
                # Recheck catalog identity before switching. This operation never writes SQL.
                from .mssql_core_migration import _identity
                with closing(target.cursor()) as cursor:
                    if list(_identity(cursor, saved["JEV_STORAGE_DATABASE"]) or ()) != expected_identity:
                        raise DataError("目标数据库身份已改变，未切换。")
            finally:
                target.close()
            manifest = {
                "format": "jev-external-migration-v1", "mode": "existing",
                "database_identity": identity, "preparation": preparation,
                "created_at": datetime.now(UTC).isoformat(), "engine": "mssql",
                "database": saved["JEV_STORAGE_DATABASE"], "backup_id": before["id"],
                "tables": verification,
            }
            pending = safe_path(root, ".jev-external-migration.tmp")
            pending.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(pending, safe_path(root, ".jev-external-migration.json"))
            _write_internal_setting(env_path, "JEV_STORAGE_ENGINE", "mssql", expected=original)
            return {"engine": "mssql", "switched": True, "mode": "existing",
                    "preparation": preparation, "contract_ok": True, "backup": before,
                    "tables": len(verification), "rows": sum(r["rows"] for r in verification.values()),
                    "message": "已接入原 JEV 数据库，原库配置、任务和映射保持不变。SQLite 和备份已保留。"}
    finally:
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
            original, saved = read_config(env_path)
            engine = saved.get("JEV_STORAGE_ENGINE", "sqlite")
            migration, order = _migration_record(root, saved)
            from .collection.storage_retirement_alignment import assert_local_ready
            from .collection.storage_retirement_external import assert_ready
            from .storage_external import core_identity
            assert_ready(saved)
            assert_local_ready(root)
            target = connect_external(saved)
            try:
                if core_identity(target, engine) != migration["database_identity"]:
                    raise DataError("目标数据库身份与迁移清单不一致，禁止回退。")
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
            if any(safe_path(root, name).exists() for name in ("sqlite.db", "cache.db")):
                if _local_layout(root) != "unified" or not safe_path(root, "cache.db").is_file():
                    raise DataError("本地 SQLite 副本缺失或损坏，请核对原安装文件，未覆盖。")
                try:
                    local = _sqlite_table_snapshot(root)
                except (DatabaseError, OSError, ValueError):
                    raise DataError("无法完整读取本地 SQLite 副本，未覆盖。") from None
                if set(local) != set(order):
                    raise DataError("本地SQLite存储合同范围与迁移清单不一致，禁止回退或覆盖。")
                local_matches_migration = all(
                    local[table]["count"] == migration["tables"][table]["rows"]
                    and local[table]["digest"] == migration["tables"][table]["digest"]
                    for table in order
                )

            if env_path.read_bytes() != original:
                raise DataError("回退期间配置已改变，请刷新后重新核对。")
            external_backup = _external_backup(root, saved, "before-external-rollback")
            allocated = {**external["counters"], **external["identities"]}
            same_numbers = local is not None and all(
                local[table]["highwater"] == value for table, value in allocated.items() if table in order
            )
            direct = external_matches_migration and local_matches_migration and same_numbers
            mode = "direct" if direct else "reverse-migration"
            local_backup = None
            verification = local
            if mode == "reverse-migration":
                if local is not None:
                    local_backup = _backup(root, True, "before-external-rollback-local", only_files=("sqlite.db", "cache.db"))
                staging = safe_path(root, ".jev-external-rollback-" + uuid.uuid4().hex)
                staging.mkdir()
                try:
                    verification = _build_sqlite_from_external(staging, external)
                    if env_path.read_bytes() != original:
                        raise DataError("回退期间配置已改变，未覆盖本地副本。")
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
            _write_internal_setting(env_path, "JEV_STORAGE_ENGINE", "sqlite", expected=original)
            return {
                "engine": "sqlite",
                "switched": True,
                "mode": mode,
                "message": ("数据与编号一致，已备份外部库并直接切换至 SQLite。" if direct else
                            "本地副本不存在，已从外部库重建 SQLite。" if local is None else
                            "数据或编号存在差异，已备份两端并以外部库重建 SQLite，未合并本地独有修改。"),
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
    mode = _local_layout(root) if saved.get("JEV_STORAGE_ENGINE", "sqlite") == "sqlite" else "external"
    report = migration_preflight(root, saved, mode)
    if report["ready_for_external_migration"] and report["target"] == "mysql":
        from .storage_external import connect_external, target_tables
        try:
            with closing(connect_external(saved)) as db:
                occupied = bool(target_tables(db, "mysql"))
        except Exception:  # noqa: BLE001 - do not surface raw MySQL driver errors to the desktop
            message = "无法检查 MySQL 目标库，请核对连接、TLS 与读取权限。"
        else:
            if not occupied:
                report["message"] = "MySQL 专用空库检查通过；不自动建库，不合并已有数据。"
                return report
            message = "MySQL 目标库已有表，请选择专用空库。"
        report.update(ready_for_external_migration=False, external_switch_available=False, message=message)
        report["blockers"].append({"code": "mysql-core-target", "message": message})
    if report["ready_for_external_migration"] and report["target"] == "mssql":
        from .mssql_core_migration import check_collection, probe
        try:
            check_collection(root, saved)
            check = probe(saved)
        except DataError as error:
            report.update(ready_for_external_migration=False, external_switch_available=False,
                          message=str(error))
            report["blockers"].append({"code": "mssql-core-target", "message": str(error)})
        else:
            report["preparation"] = check["preparation"]
            usable = check["preparation"].get("usable", True)
            report["ready_for_external_migration"] = usable
            report["external_switch_available"] = usable
            report["message"] = check["message"]
            if not usable:
                report["blockers"].append({"code": "mssql-core-target", "message": check["message"]})
    return report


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
        except DataError as error:
            state = {"status": "failed", "message": "自动备份失败：" + str(error)}
        except Exception:  # noqa: BLE001 - backup failure must not stop business service
            state = {"status": "failed", "message": "自动备份失败，请检查磁盘空间、权限及数据库完整性。"}
        state["at"] = datetime.now(UTC).isoformat()
        path = safe_path(self.root, ".jev-backup-state.json")
        temp = safe_path(self.root, ".jev-backup-state-" + uuid.uuid4().hex + ".tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
        return state

    def _last_automatic_backup(self):
        # Only a completed scheduled run counts. A partial core backup, manual
        # snapshot or collection archive must not mask a failed scheduled run.
        state = _backup_state(self.root)
        if state.get("status") != "success" or not state.get("id"):
            return 0
        _, saved = read_config(self.root / "jev.env")
        engine = saved.get("JEV_STORAGE_ENGINE", "sqlite")
        marker = ".jev-external-rollback.json" if engine == "sqlite" else ".jev-external-migration.json"
        switch = safe_path(self.root, marker)
        for row in backup_history(self.root, backup_id=state.get("id")):
            if (row["id"] != state.get("id") or row.get("engine") != engine or row.get("collection")
                    or row["reason"] != "automatic"
                    or (engine != "sqlite" and row["database"] != saved.get("JEV_STORAGE_DATABASE"))):
                continue
            created = datetime.fromisoformat(row["created_at"]).timestamp()
            return 0 if switch.is_file() and switch.stat().st_mtime > created else created
        return 0

    def _run(self):
        retry_after = 0
        while not self.stop_event.is_set():
            try:
                previous = self._last_automatic_backup()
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
