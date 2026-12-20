"""Opt in only on a disposable Windows localhost SQL instance; no installed configuration."""

import hashlib
import json
import os
from contextlib import closing
from uuid import uuid4

import pytest

from jev_workspace import data_management as dm
from jev_workspace import mssql_core_migration as prep
from jev_workspace import storage_external as sql
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.desktop_control import dispatch
from jev_workspace.settings_api import read_config


@pytest.mark.skipif(
    not os.getenv("TEST_LOCAL_MSSQL_PORT"),
    reason="explicit localhost Windows test port required",
)
@pytest.mark.parametrize("with_attendance", [False, True])
@pytest.mark.parametrize("inject_failure", [False, True])
@pytest.mark.parametrize("profile", ["encrypted", "local-2012"])
def test_local_autocreate_rollback_retry_and_reverse(
    tmp_path, monkeypatch, inject_failure, profile, with_attendance
):
    port = int(os.environ["TEST_LOCAL_MSSQL_PORT"])
    name = "JEV_隔离_" + uuid4().hex
    saved = {
        "JEV_STORAGE_ENGINE": "sqlite",
        "JEV_STORAGE_TARGET": "mssql",
        "JEV_STORAGE_HOST": "127.0.0.1",
        "JEV_STORAGE_MSSQL_PROFILE": profile,
        "JEV_STORAGE_PORT": str(port),
        "JEV_STORAGE_DATABASE": name,
        "JEV_STORAGE_USERNAME": "windows-test",
    }
    master = saved | {"JEV_STORAGE_DATABASE": "master"}
    driver = sql.mssql_connect

    def integrated(**kw):
        assert (
            kw["server"] == "127.0.0.1"
            and kw["port"] == port
            and kw["database"] in {"master", name}
        )
        assert kw.pop("user") == "windows-test" and not kw.pop("password")
        return driver(
            **kw
        )  # Windows integrated test identity; no SQL login is created.

    monkeypatch.setattr(sql, "mssql_connect", integrated)
    env = tmp_path / "jev.env"
    env.write_text("".join(f"{k}={v}\n" for k, v in saved.items()), encoding="utf-8")
    if with_attendance:
        from jev_workspace.core.attendance.storage import AttendanceStore
        with closing(AttendanceStore(tmp_path / "attendance.sqlite3")) as old:
            old.upsert_people([{"ding_userid": "probe", "name": "隔离验证"}])
    table_count = 14 if with_attendance else 11
    dm.migrate(tmp_path)
    marker = tmp_path / "JEV_SC.db"
    marker.write_bytes(b"collection-not-a-core-database")
    with closing(KingdeeStore(tmp_path / "sqlite.db")) as core:
        for key in ["a", "A", "中文验证", "首行", "abc", "ABC"]:
            core.put_setting(key, {"值": key + "：雪、库存、订单"})
    request = {
        "confirm": True,
        "expected_revision": hashlib.sha256(env.read_bytes()).hexdigest(),
    }
    with (
        closing(sql.connect_external(master, autocommit=True)) as admin,
        closing(admin.cursor()) as cur,
    ):
        cur.execute("SELECT encrypt_option, protocol_version FROM sys.dm_exec_connections WHERE session_id=@@SPID")
        encrypted, protocol = cur.fetchone()
        if profile == "local-2012":
            assert protocol == 0x07000000
        else:
            assert encrypted == "TRUE" and protocol == 0x74000004
        print(profile, encrypted, hex(protocol))
        assert prep._identity(cur, name) is None
        assert dispatch(tmp_path, "data-test")["preparation"]["state"] == "missing"
        assert dispatch(tmp_path, "data-preflight")["ready_for_external_migration"]
        assert prep._identity(cur, name) is None
        assert read_config(env)[1]["JEV_STORAGE_ENGINE"] == "sqlite"
        created = None
        catalog = prep._catalog

        def capture(config, database, create):
            nonlocal created
            assert database == name
            identity, new = catalog(config, database, create)
            if new:
                created = identity
                cur.execute(f"ALTER DATABASE [{name}] SET COMPATIBILITY_LEVEL = 110")
            return identity, new

        monkeypatch.setattr(prep, "_catalog", capture)
        try:
            if inject_failure:
                with monkeypatch.context() as patch:
                    # Fail after schema creation and row verification but before projection commit.
                    def fail(*args):
                        raise dm.DataError("injected-before-commit")

                    patch.setattr(sql, "core_identity", fail)
                    failure = dispatch(tmp_path, "data-external-migrate", request)
                    assert failure == {
                        "blocked": True,
                        "message": "injected-before-commit",
                    }, failure
                assert created and read_config(env)[1]["JEV_STORAGE_ENGINE"] == "sqlite"
                assert not (tmp_path / ".jev-external-migration.json").exists()
                assert (
                    dispatch(tmp_path, "data-test")["preparation"]["state"] == "empty"
                )
            forward = dispatch(tmp_path, "data-external-migrate", request)
            assert forward.get("switched") and forward["tables"] == table_count, forward
            assert forward["preparation"]["state"] == (
                "empty" if inject_failure else "created"
            )
            assert forward["backup"]["files"] == 2
            active_env = env.read_bytes()
            active = dispatch(tmp_path, "data-status")
            assert active["external_rollback_available"] and not active["external_switch_available"]
            assert dispatch(tmp_path, "data-preflight")["blockers"][0]["code"] == "source-engine"
            assert dispatch(tmp_path, "data-test")["contract_ok"]
            assert dispatch(tmp_path, "data-external-migrate", request | {
                "expected_revision": hashlib.sha256(active_env).hexdigest()
            })["blocked"]
            # A deliberately invalid collection marker must not be called a full backup.
            partial = dispatch(tmp_path, "data-backup")
            assert partial["blocked"] and "核心库备份已保存" in partial["message"], partial
            parked = tmp_path / "marker-not-a-database"
            marker.rename(parked)
            try:
                manual = dispatch(tmp_path, "data-backup")
            finally:
                parked.rename(marker)
            assert "id" in manual, manual
            assert dispatch(tmp_path, "data-verify", {"id": manual["id"]})["verified"]
            backups = {row["id"]: row for row in dispatch(tmp_path, "data-status")["backups"]}
            assert backups[manual["id"]]["engine"] == "mssql"
            assert backups[forward["backup"]["id"]]["engine"] == "sqlite"
            assert env.read_bytes() == active_env
            manifest = json.loads(
                (tmp_path / ".jev-external-migration.json").read_text("utf-8")
            )
            assert all(item["matches"] for item in manifest["tables"].values())
            with (
                closing(sql.connect_external(saved)) as db,
                closing(db.cursor()) as check,
            ):
                check.execute(
                    "SELECT compatibility_level,collation_name FROM sys.databases WHERE database_id=DB_ID()"
                )
                assert tuple(check.fetchone()) == (110, prep.COLLATION)
                check.execute(
                    "SELECT COUNT(*) FROM sys.views WHERE name IN ('JEV_MasterIdentity','JEV_EntryReceipt','V_JEV_MASTER_STATUS')"
                )
                assert check.fetchone()[0] == 0
                check.execute("SELECT OBJECT_ID(N'dbo.JEV_MasterStatus')")
                assert check.fetchone()[0] is None
                from jev_workspace.storage_names import physical
                for exact in [
                    *map(physical, manifest["tables"]),
                    "JEV_SequenceCounters",
                    "JEV_OrgIdentity",
                    "V_JEV_MASTER_IDENTITY",
                    "V_JEV_ENTRY_RECEIPT",
                ]:
                    check.execute(
                        "SELECT OBJECT_ID(%s), OBJECT_ID(%s)",
                        ("dbo." + exact, "dbo." + exact.swapcase()),
                    )
                    found, wrong_case = check.fetchone()
                    assert found and wrong_case is None, exact
                check.execute(
                    "SELECT COUNT(*) FROM dbo.JEV_KingdeeSettings WHERE name IN (N'A', N'a')"
                )
                assert check.fetchone()[0] == 2
            with closing(
                KingdeeStore(
                    tmp_path / "sqlite.db", engine="mssql", external_config=saved
                )
            ) as core:
                assert core.setting("中文验证") == {"值": "中文验证：雪、库存、订单"}
                core.put_setting("反迁新增", {"摘要": "本地隔离写入"})
            reverse = dispatch(tmp_path, "data-external-rollback")
            assert reverse["mode"] == "reverse-migration" and reverse["tables"] == table_count
            assert read_config(env)[1]["JEV_STORAGE_ENGINE"] == "sqlite"
            backup = dm.verify_backup(tmp_path, reverse["external_backup"]["id"])
            assert backup["verified"] and backup["native_verification"].endswith(
                "verifyonly"
            )
            rollback = json.loads(
                (tmp_path / ".jev-external-rollback.json").read_text("utf-8")
            )
            assert all(item["matches_external"] for item in rollback["tables"].values())
            with closing(KingdeeStore(tmp_path / "sqlite.db")) as core:
                assert core.setting("反迁新增") == {"摘要": "本地隔离写入"}
                assert core.setting("A") != core.setting("a")
            assert marker.read_bytes() == b"collection-not-a-core-database"
            retry = request | {
                "expected_revision": hashlib.sha256(env.read_bytes()).hexdigest()
            }
            denied = dispatch(tmp_path, "data-external-migrate", retry)
            assert denied["blocked"] and "不是空库" in denied["message"]
            with closing(
                KingdeeStore(
                    tmp_path / "sqlite.db", engine="mssql", external_config=saved
                )
            ) as core:
                assert core.setting("反迁新增") == {"摘要": "本地隔离写入"}
            probe = dispatch(tmp_path, "data-test")
            assert probe["connected"] and probe["preparation"]["state"] == "existing", probe
            preflight = dispatch(tmp_path, "data-preflight")
            assert preflight["ready_for_external_migration"], preflight
            expected = preflight["preparation"]["identity"]
            bad_identity = expected[:]
            bad_identity[2] += 1
            unchanged = env.read_bytes()
            rejected = dispatch(tmp_path, "data-external-migrate", retry | {"existing_identity": bad_identity})
            assert rejected["blocked"] and env.read_bytes() == unchanged, rejected
            with closing(KingdeeStore(tmp_path / "sqlite.db")) as core:
                core.put_setting("local-only", {"preserved": True})
            source_bytes = (tmp_path / "sqlite.db").read_bytes()
            # Wrap the actual driver connection so every SQL statement is checked.
            connect = prep._connect
            class ReadOnlyCursor:
                def __init__(self, raw): self.raw = raw
                def execute(self, statement, *args, **kwargs):
                    assert statement.lstrip().upper().startswith("SELECT"), statement
                    return self.raw.execute(statement, *args, **kwargs)
                def __getattr__(self, key): return getattr(self.raw, key)
            class ReadOnlyConnection:
                def __init__(self, raw): self.raw = raw
                def cursor(self): return ReadOnlyCursor(self.raw.cursor())
                def __getattr__(self, key): return getattr(self.raw, key)
            with monkeypatch.context() as read_only:
                read_only.setattr(prep, "_connect", lambda *args, **kwargs: ReadOnlyConnection(connect(*args, **kwargs)))
                adopted = dispatch(tmp_path, "data-external-migrate", retry | {"existing_identity": expected})
            assert adopted.get("mode") == "existing" and adopted.get("switched"), adopted
            assert dispatch(tmp_path, "data-test")["contract_ok"]
            assert dispatch(tmp_path, "data-status")["external_rollback_available"]
            assert (tmp_path / "sqlite.db").read_bytes() == source_bytes
            with closing(KingdeeStore(tmp_path / "sqlite.db", engine="mssql", external_config=saved)) as core:
                assert core.setting("local-only") is None
                assert core.setting("反迁新增") == {"摘要": "本地隔离写入"}
            restored = dispatch(tmp_path, "data-external-rollback")
            assert restored.get("switched") and restored["mode"] == "reverse-migration", restored
            assert read_config(env)[1]["JEV_STORAGE_ENGINE"] == "sqlite"
            print(
                "localhost",
                name,
                "forward",
                forward["tables"],
                forward["rows"],
                "reverse",
                reverse["tables"],
                reverse["rows"],
                reverse["mode"],
            )
        finally:
            if created:
                assert (
                    created == prep._identity(cur, name)
                    and created[1] == name
                    and name.startswith("JEV_隔离_")
                )
                cur.execute(f"DROP DATABASE [{name}]")
                assert prep._identity(cur, name) is None
                print("temporary database removed:", name)


@pytest.mark.skipif(
    not os.getenv("TEST_LOCAL_MSSQL_PORT"),
    reason="explicit localhost Windows test port required",
)
def test_local_existing_nonprefixed_db_owner_and_untrusted_objects(
    tmp_path, monkeypatch
):
    port = int(os.environ["TEST_LOCAL_MSSQL_PORT"])
    name = "Core_专用_" + uuid4().hex
    saved = {
        "JEV_STORAGE_ENGINE": "sqlite",
        "JEV_STORAGE_TARGET": "mssql",
        "JEV_STORAGE_HOST": "localhost",
        "JEV_STORAGE_PORT": str(port),
        "JEV_STORAGE_DATABASE": name,
        "JEV_STORAGE_USERNAME": "windows-test",
    }
    driver = sql.mssql_connect
    principal = "core_owner"

    def integrated(**kw):
        assert (
            kw["server"] == "localhost"
            and kw["port"] == port
            and kw["database"] in {"master", name}
        )
        assert kw.pop("user") == "windows-test" and not kw.pop("password")
        db = driver(**kw)
        if kw["database"] == name:
            with closing(db.cursor()) as cur:
                assert principal in {"core_owner", "wrong_schema", "viewer"}
                cur.execute(f"EXECUTE AS USER=N'{principal}'")
                cur.execute(
                    "SELECT USER_NAME(), IS_ROLEMEMBER(N'db_owner'), SCHEMA_NAME()"
                )
                assert tuple(cur.fetchone()) == (
                    principal,
                    int(principal != "viewer"),
                    "guest" if principal == "wrong_schema" else "dbo",
                )
        return db

    monkeypatch.setattr(sql, "mssql_connect", integrated)
    env = tmp_path / "jev.env"
    env.write_text("".join(f"{k}={v}\n" for k, v in saved.items()), encoding="utf-8")
    dm.migrate(tmp_path)
    request = {
        "confirm": True,
        "expected_revision": hashlib.sha256(env.read_bytes()).hexdigest(),
    }
    master = saved | {"JEV_STORAGE_DATABASE": "master"}
    with (
        closing(sql.connect_external(master, autocommit=True)) as admin,
        closing(admin.cursor()) as cur,
    ):
        assert prep._identity(cur, name) is None
        assert (
            "仅限 JEV"
            in dispatch(tmp_path, "data-external-migrate", request)["message"]
        )
        assert prep._identity(cur, name) is None
        cur.execute(f"CREATE DATABASE [{name}] COLLATE Chinese_PRC_CI_AS")
        identity = prep._identity(cur, name)
        try:
            with (
                closing(
                    driver(
                        server="localhost",
                        port=port,
                        database=name,
                        encryption="require",
                        tds_version="7.4",
                        autocommit=True,
                    )
                ) as owner,
                closing(owner.cursor()) as c,
            ):
                c.execute(
                    "CREATE USER core_owner WITHOUT LOGIN WITH DEFAULT_SCHEMA=dbo"
                )
                c.execute(
                    "CREATE USER wrong_schema WITHOUT LOGIN WITH DEFAULT_SCHEMA=guest"
                )
                c.execute("CREATE USER viewer WITHOUT LOGIN WITH DEFAULT_SCHEMA=dbo")
                c.execute("ALTER ROLE db_owner ADD MEMBER core_owner")
                c.execute("ALTER ROLE db_owner ADD MEMBER wrong_schema")
                for principal in ["viewer", "wrong_schema"]:
                    denied = dispatch(tmp_path, "data-external-migrate", request)
                    assert denied["blocked"] and "默认架构" in denied["message"], denied
                principal = "core_owner"
                c.execute("CREATE VIEW dbo.foreign_view AS SELECT 1 AS preserved")
                c.execute("DENY VIEW DEFINITION ON dbo.foreign_view TO core_owner")
                tested = dispatch(tmp_path, "data-test")
                assert tested["connected"] and tested["preparation"]["state"] == "occupied", tested
                assert not dispatch(tmp_path, "data-preflight")["ready_for_external_migration"]
                denied = dispatch(tmp_path, "data-external-migrate", request)
                assert denied["blocked"] and "不是空库" in denied["message"], denied
                c.execute(
                    "SELECT preserved, OBJECT_ID(N'dbo.JEV_KingdeeSettings') FROM dbo.foreign_view"
                )
                assert tuple(c.fetchone()) == (1, None)
                c.execute("DROP VIEW dbo.foreign_view")
                c.execute("DENY IMPERSONATE ON USER::dbo TO core_owner")
                assert dispatch(tmp_path, "data-external-migrate", request)["blocked"]
                c.execute("REVOKE IMPERSONATE ON USER::dbo TO core_owner")
                assert (
                    dispatch(tmp_path, "data-test")["preparation"]["state"] == "empty"
                )
                result = dispatch(tmp_path, "data-external-migrate", request)
                assert (
                    result.get("switched") and result["preparation"]["state"] == "empty"
                ), result
                c.execute(
                    "SELECT collation_name FROM sys.columns WHERE object_id=OBJECT_ID(N'dbo.JEV_KingdeeSettings') AND name=N'name'"
                )
                assert c.fetchone()[0] == prep.COLLATION
                assert prep._identity(cur, name)[4] == "Chinese_PRC_CI_AS"
                print(
                    "non-prefixed db_owner",
                    name,
                    "forward",
                    result["tables"],
                    result["rows"],
                )
        finally:
            assert (
                identity
                and identity == prep._identity(cur, name)
                and name.startswith("Core_专用_")
            )
            cur.execute(f"DROP DATABASE [{name}]")
            assert prep._identity(cur, name) is None
            print("temporary database removed:", name)
