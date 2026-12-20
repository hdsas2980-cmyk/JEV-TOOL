"""Desktop-only preparation of the dedicated SQL Server core, never a runtime initializer."""

from __future__ import annotations

import json
import re
from contextlib import closing

from . import mssql_tls, storage_external
from .data_management import DataError, open_read, safe_path

# SQL Server 2012: retain a Chinese code page for non-Unicode legacy literals;
# compare Unicode identifiers by code point, not case/accent-insensitive weights.
from .storage_schema import MSSQL_CORE_COLLATION as COLLATION


def database_name(saved):
    if saved.get("JEV_STORAGE_ENGINE", "sqlite") != "sqlite":
        raise DataError("只有 SQLite 运行库可以迁移或接入目标库，请刷新数据管理。")
    name = saved.get("JEV_STORAGE_DATABASE", "")
    collection = saved.get("JEV_COLLECTION_DATABASE", "").strip().casefold()
    if (
        saved.get("JEV_STORAGE_TARGET") != "mssql"
        or not name
        or name != name.strip()
        or len(name.encode("utf-16le")) > 256
        or any(c in name for c in "\x00\n\r[];'")
        or name.casefold()
        in {"master", "model", "msdb", "tempdb", "resource", "yp", "nx", collection}
        or name.casefold().startswith(("jev_sc", "jev-sc"))
    ):
        raise DataError("请使用专用核心库，不能使用采集库、系统库或业务库。")
    return name


def check_collection(root, saved):
    """Reject even an uninitialized collection target recorded in the local workspace."""
    from .collection.repository import KEY

    name = database_name(saved).casefold()
    with closing(open_read(safe_path(root, "sqlite.db"))) as source:
        row = source.execute(
            "SELECT value_json FROM kingdee_settings WHERE name=?", (KEY,)
        ).fetchone()
    if not row:
        return
    try:
        targets = json.loads(row[0]).get("targets", {}).values()
        overlap = any(
            t.get("engine") == "mssql"
            and t.get("database", "JEV_SC").strip().casefold() == name
            for t in targets
        )
    except (ValueError, AttributeError, TypeError):
        raise DataError("无法核对采集目标清单，未连接目标库。") from None
    if overlap:
        raise DataError("核心库与已配置的采集目标同名，请另选专用空库。")


def _identity(cursor, name):
    cursor.execute(
        """SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ServerName')), name, database_id,
        CONVERT(varchar(40),create_date,126), collation_name, state, is_read_only, source_database_id
        FROM sys.databases WHERE database_id=DB_ID(%s)""",
        (name,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    if (
        not row[0]
        or row[1] != name
        or row[2] <= 4
        or not row[4]
        or row[5] != 0
        or row[6]
        or row[7] is not None
    ):
        raise DataError(
            "目标库名称、状态或读写属性不符，禁止迁移。请核对实例和专用空库。"
        )
    return tuple(row[:5])


def _connect(saved, *, catalog=False, autocommit=False):
    """Expose only fixed diagnostic categories; never return driver text or connection fields."""
    try:
        if catalog or autocommit:
            return storage_external.connect_external(saved, autocommit=True)
        return storage_external.connect_external(saved)
    except Exception as error:  # noqa: BLE001 - sanitize all driver exceptions at the GUI boundary
        stage = "实例 master" if catalog else "目标专用库"
        code = error.args[0] if error.args and type(error.args[0]) is int else None
        text = str(error).lower()
        if code in (18452, 18456):
            detail = "登录失败，请核对 SQL 登录方式、账号及密码。"
            tag = "LOGIN"
        elif code in (4060, 916):
            detail = "登录无权打开该数据库，请核对数据库状态及访问权限。"
            tag = "ACCESS"
        elif any(
            x in text
            for x in (
                "tls",
                "ssl",
                "certificate",
                "handshake",
                "encryption",
                "证书",
                "加密",
            )
        ):
            detail = "请核对实例补丁、TLS 协议和证书；未降级加密。"
            tag = "TLS"
        elif code in (20002, 20003, 20009, 20012, 20013) or isinstance(error, OSError):
            detail = "请核对主机、实例 TCP 端口及 TLS 兼容性；同机可填 127.0.0.1。"
            tag = "CONNECT"
        else:
            detail = "请核对 SQL Server 驱动、连接参数及加密配置。"
            tag = "DRIVER"
        raise DataError(
            f"[SQL-{tag}] {stage}连接失败。{detail}不会清理目标库。"
        ) from None


def _catalog(saved, name, create):
    master = saved | {"JEV_STORAGE_DATABASE": "master"}
    with (
        closing(_connect(master, catalog=True)) as db,
        closing(db.cursor()) as cur,
    ):
        identity = _identity(cur, name)
        if identity:
            return identity, False
        # Legacy explicitly supplied empty databases need no JEV prefix or CREATE rights.
        # Only this stricter allowlist can ever reach interpolated CREATE DATABASE.
        if not re.fullmatch(r"[Jj][Ee][Vv][A-Za-z0-9_\u4e00-\u9fff-]{0,125}", name):
            raise DataError("指定库不存在或不可见。自动创建仅限 JEV 开头的专用库。")
        cur.execute("""SELECT HAS_PERMS_BY_NAME(NULL,NULL,'VIEW ANY DATABASE'),
            HAS_PERMS_BY_NAME(NULL,NULL,'CREATE ANY DATABASE'),
            HAS_PERMS_BY_NAME(NULL,NULL,'ALTER ANY DATABASE'),
            HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','CREATE DATABASE')""")
        permissions = cur.fetchone()
        if not permissions or permissions[0] != 1 or 1 not in permissions[1:]:
            raise DataError(
                "无法确认目标不存在或缺少建库权限。请核对库可见性和 CREATE DATABASE 权限。"
            )
        if not create:
            return None, False
        try:
            # Must be its own autocommit batch. Never adopt a concurrent creator's database on error.
            cur.execute(f"CREATE DATABASE [{name}] COLLATE {COLLATION}")
        except Exception:  # noqa: BLE001 - never expose driver diagnostics
            raise DataError(
                "建库未确认。请核对权限、同名库和磁盘空间；不会删除、覆盖或自动重试。"
            ) from None
        identity = _identity(cur, name)
        if not identity or identity[4] != COLLATION:
            raise DataError("新库身份或排序规则无法核对，请检查保留的目标库。")
        return identity, True


def _check_empty(db, identity, *, lock, inspect_existing=False):
    with closing(db.cursor()) as cur:
        if lock:
            cur.execute("""DECLARE @r int;
                EXEC @r=sys.sp_getapplock @Resource=N'JEV.CoreMigration', @LockMode='Exclusive',
                     @LockOwner='Transaction', @LockTimeout=0; SELECT @r""")
            if cur.fetchone()[0] < 0:
                raise DataError("该目标库有其他迁移进行中，请稍后重新核对。")
        if _identity(cur, identity[1]) != identity:
            raise DataError("目标实例或数据库身份已变化，未创建结构。")
        # DDL/DML use the caller's default schema. A role member may have an
        # explicit DENY hiding foreign objects, so inspect as dbo or fail closed.
        cur.execute(
            "SELECT DB_NAME(), USER_NAME(), SCHEMA_NAME(), IS_ROLEMEMBER(N'db_owner')"
        )
        database, user, schema, owner = cur.fetchone()
        if database != identity[1] or schema != "dbo" or (user != "dbo" and owner != 1):
            raise DataError(
                "请确认专用库身份为 dbo 或 db_owner 成员，且默认架构为 dbo。"
            )
        if user != "dbo":
            try:
                cur.execute("EXECUTE AS USER=N'dbo'")
            except Exception:  # noqa: BLE001 - never expose driver diagnostics
                raise DataError("无法以 dbo 核对全部对象，禁止按空库迁移。") from None
        try:
            return _inspect_objects(cur, inspect_existing=inspect_existing)
        finally:
            if user != "dbo":
                cur.execute("REVERT")


def _inspect_objects(cur, *, inspect_existing=False):
    cur.execute("""SELECT CASE WHEN EXISTS(SELECT 1 FROM sys.objects WHERE is_ms_shipped=0)
        OR EXISTS(SELECT 1 FROM sys.triggers WHERE is_ms_shipped=0)
        OR EXISTS(SELECT 1 FROM sys.types WHERE is_user_defined=1)
        OR EXISTS(SELECT 1 FROM sys.schemas WHERE schema_id BETWEEN 5 AND 16383)
        OR EXISTS(SELECT 1 FROM sys.assemblies WHERE is_user_defined=1)
        OR EXISTS(SELECT 1 FROM sys.xml_schema_collections WHERE xml_collection_id>1)
        THEN 1 ELSE 0 END""")
    occupied = cur.fetchone()[0] != 0
    if occupied and not inspect_existing:
        raise DataError("目标数据库不是空库，未创建或覆盖任何对象。已有 JEV 库请先测试连接，再确认使用原库。")
    return occupied


def _existing_core(db):
    from .core.integrations.org_storage import _PROJECTION_CHECK
    from .storage_schema import PORTABLE_TABLES, TARGET_AUXILIARY_TABLES

    tables = storage_external.target_tables(db, "mssql")
    known = set(PORTABLE_TABLES) | set(TARGET_AUXILIARY_TABLES)
    if not tables & known:
        return {"state": "occupied", "usable": False,
                "detail": "目标库已有对象，未识别到 JEV 核心结构。连接成功，未修改目标库。"}
    schema = storage_external.verify_target_schema(db, "mssql")
    if not schema["contract_ok"]:
        missing = [storage_external.physical(t) for t in schema["missing_tables"]]
        drift = [storage_external.physical(t) for t in schema["column_drift"] if t not in schema["missing_tables"]]
        details = []
        if missing:
            details.append("缺少表 " + "、".join(missing))
        if drift:
            details.append("字段结构不一致 " + "、".join(drift))
        return {"state": "incompatible", "usable": False,
                "detail": "已识别 JEV 结构，当前版本暂不能接入。" + "。".join(details) + "。请保留原库，未修改任何对象。"}
    try:
        with closing(db.cursor()) as cur:
            cur.execute(_PROJECTION_CHECK)
    except Exception:  # noqa: BLE001 - metadata driver errors must not expose connection details
        return {"state": "incompatible", "usable": False,
                "detail": "JEV 核心表可识别，但组织映射表或视图缺失、字段不符或不可读取。请保留原库核对，未修改任何对象。"}
    return {"state": "existing", "usable": True,
            "detail": "已识别可用 JEV 数据库。可确认使用原库，保留库内配置、任务和映射，不重复迁入 SQLite。"}


def _open(saved, *, create, inspect_existing=False):
    name = database_name(saved)
    try:
        identity, created = _catalog(saved, name, create)
        if identity is None:
            return None, {"state": "missing", "collation": COLLATION}
        db = _connect(saved)
        try:
            occupied = _check_empty(db, identity, lock=create, inspect_existing=inspect_existing)
            info = _existing_core(db) if occupied else {"state": "created" if created else "empty"}
            return db, info | {"collation": identity[4], "identity": list(identity)}
        except BaseException:
            db.close()
            raise
    except DataError:
        raise
    except Exception:  # noqa: BLE001 - never expose driver diagnostics
        raise DataError(
            "[SQL-CHECK] 已连接实例，无法完成目录或空库核对。请检查权限和库状态；不会清理目标库。"
        ) from None


def inspect_active_core(saved):
    """Inspect the active core without master, DDL checks or source SQLite."""
    with closing(_connect(saved)) as db:
        check = _existing_core(db)
        if not check["usable"]:
            raise DataError(check["detail"])
        return storage_external.core_identity(db, "mssql")


def probe(saved):
    """Read-only GUI test/preflight. Never request the migration lock or run DDL."""
    db, info = _open(saved, create=False, inspect_existing=True)
    if db is not None:
        db.close()
    message = info.get("detail") or (
        "实例连接成功，目标不存在，确认迁移后才会建库。"
        if info["state"] == "missing"
        else "实例连接成功，目标为可用专用空库。"
    )
    return {
        "engine": "mssql", "connected": True,
        "preparation": info,
        "message": message + mssql_tls.profile_note(saved),
    }


def open_existing(saved, expected_identity):
    """Read and validate an explicitly confirmed core without any target DDL/DML."""
    db, info = _open(saved, create=False, inspect_existing=True)
    if db is None:
        raise DataError("待接入的 JEV 库已不存在，请重新测试连接。")
    if info.get("state") != "existing" or info.get("identity") != expected_identity:
        db.close()
        raise DataError("目标库身份或结构已变化，请重新测试连接并核对，未切换运行库。")
    return db, info


def prepare(saved):
    """Only after explicit confirmation, stop guard, source checks and backup."""
    return _open(saved, create=True)
