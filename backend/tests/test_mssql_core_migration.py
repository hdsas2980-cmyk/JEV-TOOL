"""Offline safety gates for the desktop's explicit core migration."""

import hashlib
from contextlib import closing

import pytest

from jev_workspace import data_management as dm
from jev_workspace import mssql_core_migration as prep
from jev_workspace import storage_external as sql
from jev_workspace.collection.repository import KEY
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.desktop_control import dispatch


class Catalog:
    def __init__(self, permissions=(1, 1, 0, 0)):
        self.permissions = permissions
        self.calls = []

    def cursor(self):
        return self

    def execute(self, statement, params=()):
        self.calls.append((statement, params))
        if statement.startswith("CREATE DATABASE"):
            raise RuntimeError("private diagnostics")

    def fetchone(self):
        return self.permissions if "HAS_PERMS_BY_NAME" in self.calls[-1][0] else None

    def close(self):
        pass


@pytest.fixture
def root(tmp_path):
    dm.migrate(tmp_path)
    (tmp_path / "jev.env").write_text(
        "JEV_STORAGE_TARGET=mssql\nJEV_STORAGE_DATABASE=JEV_测试\n"
        "JEV_STORAGE_HOST=localhost\nJEV_STORAGE_USERNAME=fixture\n",
        encoding="utf-8",
    )
    return tmp_path


def confirmation(root):
    return {
        "confirm": True,
        "expected_revision": hashlib.sha256(
            (root / "jev.env").read_bytes()
        ).hexdigest(),
    }


def no_connection(*args, **kwargs):
    pytest.fail("unexpected target connection")


@pytest.mark.parametrize(
    "database",
    [
        "",
        "master",
        "mOdEl",
        "tempdb",
        "msdb",
        "YP",
        "Nx",
        "jEv_sc",
        "JEV_SC_采集",
        "JEV]; DROP DATABASE foo",
        "JEV\n",
        "JEV" + "x" * 126,
    ],
)
def test_reserved_or_unsafe_names_never_connect(database, monkeypatch):
    monkeypatch.setattr(sql, "connect_external", no_connection)
    with pytest.raises(dm.DataError):
        prep.prepare({"JEV_STORAGE_TARGET": "mssql", "JEV_STORAGE_DATABASE": database})


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"confirm": True},
        {"confirm": 1, "expected_revision": "x"},
        {"confirm": False, "expected_revision": "x"},
        {"confirm": True, "expected_revision": "x", "database": "JEV"},
    ],
)
def test_desktop_requires_an_explicit_revision_bound_request(
    root, payload, monkeypatch
):
    monkeypatch.setattr(dm, "migrate_to_external", no_connection)
    assert dispatch(root, "data-external-migrate", payload)["blocked"]


def test_sqlite_default_saved_revision_and_stop_guard(root, monkeypatch):
    monkeypatch.setattr(sql, "connect_external", no_connection)
    env = root / "jev.env"
    assert dispatch(root, "data-status")["engine"] == "sqlite"
    request = confirmation(root)
    env.write_text(env.read_text("utf-8") + "JEV_STORAGE_PORT=1411\n", encoding="utf-8")
    assert "已改变" in dispatch(root, "data-external-migrate", request)["message"]
    from jev_workspace import runtime

    monkeypatch.setattr(
        runtime,
        "service_guard",
        lambda root: type("Busy", (), {"acquire": lambda self: False})(),
    )
    assert (
        "停止" in dispatch(root, "data-external-migrate", confirmation(root))["message"]
    )
    assert dm.read_config(env)[1].get("JEV_STORAGE_ENGINE", "sqlite") == "sqlite"


def test_saved_collection_target_blocked_even_when_missing(root, monkeypatch):
    monkeypatch.setattr(sql, "connect_external", no_connection)
    with closing(KingdeeStore(root / "sqlite.db")) as core:
        core.put_setting(
            KEY, {"targets": {"sink": {"engine": "mssql", "database": "jev_测试"}}}
        )
    assert not dispatch(root, "data-test")["connected"]
    assert not dispatch(root, "data-preflight")["ready_for_external_migration"]
    assert (
        "采集目标"
        in dispatch(root, "data-external-migrate", confirmation(root))["message"]
    )


def test_read_only_probes_and_create_race_do_not_adopt_a_competing_database(
    root, monkeypatch
):
    master = Catalog()

    def connect(saved, *, autocommit):
        assert autocommit and saved["JEV_STORAGE_DATABASE"] == "master"
        return master

    monkeypatch.setattr(sql, "connect_external", connect)
    original = (root / "jev.env").read_bytes()
    assert dispatch(root, "data-test")["preparation"]["state"] == "missing"
    assert dispatch(root, "data-preflight")["ready_for_external_migration"]
    assert all(statement.startswith("SELECT") for statement, _ in master.calls)
    result = dispatch(root, "data-external-migrate", confirmation(root))
    assert (
        result["blocked"]
        and "建库未确认" in result["message"]
        and "private" not in str(result)
    )
    assert [s for s, _ in master.calls if not s.startswith("SELECT")] == [
        "CREATE DATABASE [JEV_测试] COLLATE Chinese_PRC_BIN2"
    ]
    assert (root / "jev.env").read_bytes() == original


@pytest.mark.parametrize(
    "permissions", [(0, 1, 0, 0), (1, 0, 0, 0), (None, None, None, None)]
)
def test_insufficient_metadata_or_create_rights_never_try_ddl(
    root, monkeypatch, permissions
):
    master = Catalog(permissions)
    monkeypatch.setattr(sql, "connect_external", lambda *a, **k: master)
    assert not dispatch(root, "data-preflight")["ready_for_external_migration"]
    result = dispatch(root, "data-external-migrate", confirmation(root))
    assert result["blocked"] and "权限" in result["message"]
    assert all(statement.startswith("SELECT") for statement, _ in master.calls)


def test_backup_verification_is_before_create_and_settings_cas_is_fail_closed(
    root, monkeypatch
):
    monkeypatch.setattr(sql, "connect_external", no_connection)

    def invalid(*args):
        raise dm.DataError("invalid backup")

    monkeypatch.setattr(dm, "verify_backup", invalid)
    assert (
        dispatch(root, "data-external-migrate", confirmation(root))["message"]
        == "invalid backup"
    )
    env = root / "jev.env"
    original = env.read_bytes()
    with pytest.raises(dm.DataError, match="配置已改变"):
        dm._write_internal_setting(env, "JEV_STORAGE_ENGINE", "mssql", expected=b"old")
    assert env.read_bytes() == original


def test_verifyonly_denied_is_distinct_from_write_access(root, monkeypatch):
    class DenyVerification(Catalog):
        def execute(self, statement, params=()):
            super().execute(statement, params)
            if statement.startswith("RESTORE VERIFYONLY"):
                raise RuntimeError("private driver error")

        def fetchone(self):
            return (str(root),)

    db = DenyVerification()
    monkeypatch.setattr(sql, "connect_external", lambda *a, **k: db)
    saved = dm.read_config(root / "jev.env")[1] | {"JEV_STORAGE_ENGINE": "mssql"}
    with pytest.raises(dm.DataError, match="VERIFYONLY") as exc:
        dm._external_backup(root, saved, "before-external-rollback")
    assert "private" not in str(exc.value)
    assert db.calls[-2][0].startswith("BACKUP DATABASE")
    assert db.calls[-1][0].startswith("RESTORE VERIFYONLY")


@pytest.mark.parametrize(
    "err,tag",
    [
        (Exception(18456, b"private"), "LOGIN"),
        (Exception(4060, b"private"), "ACCESS"),
        (Exception(20002, b"TLS handshake private"), "TLS"),
        (Exception(20009, b"private"), "CONNECT"),
        (TimeoutError("private"), "CONNECT"),
        (RuntimeError("private"), "DRIVER"),
    ],
)
def test_probe_diagnoses_only_safe_categories(root, monkeypatch, err, tag):
    calls = []

    def failed(saved, **kwargs):
        calls.append(saved["JEV_STORAGE_DATABASE"])
        raise err

    monkeypatch.setattr(sql, "connect_external", failed)
    before = (root / "jev.env").read_bytes()
    reply = dispatch(root, "data-test")
    assert calls == ["master"] and reply["connected"] is False
    assert f"[SQL-{tag}]" in reply["message"] and "master" in reply["message"]
    assert "private" not in str(reply) and "fixture" not in str(reply)
    assert before == (root / "jev.env").read_bytes()


def test_existing_target_open_failure_is_not_a_master_failure(root, monkeypatch):
    monkeypatch.setattr(prep, "_catalog", lambda *args: (("existing",), False))

    def failed(saved):
        raise RuntimeError(916, "private")

    monkeypatch.setattr(sql, "connect_external", failed)
    reply = dispatch(root, "data-test")
    assert not reply["connected"] and "[SQL-ACCESS]" in reply["message"]
    assert "目标专用库" in reply["message"] and "private" not in str(reply)


@pytest.mark.parametrize("state, usable", [("existing", True), ("occupied", False), ("incompatible", False)])
def test_preflight_distinguishes_connectivity_from_existing_core_readiness(root, monkeypatch, state, usable):
    monkeypatch.setattr(prep, "check_collection", lambda *args: None)
    monkeypatch.setattr(prep, "probe", lambda saved: {
        "connected": True, "preparation": {"state": state, "usable": usable}, "message": state})
    result = dispatch(root, "data-preflight")
    assert result["ready_for_external_migration"] is usable
    assert result["external_switch_available"] is usable
    assert result["preparation"]["state"] == state


@pytest.mark.parametrize("identity", [None, [], ["a"] * 5, ["a", "b", True, "c", "d"]])
def test_adoption_rejects_malformed_identity_before_database_access(root, monkeypatch, identity):
    monkeypatch.setattr(dm, "connect_existing_external", no_connection)
    assert dispatch(root, "data-external-migrate", confirmation(root) | {"existing_identity": identity})["blocked"]


def test_existing_core_classifies_missing_structure_without_changing_objects(monkeypatch):
    monkeypatch.setattr(sql, "target_tables", lambda *args: {"kingdee_settings"})
    monkeypatch.setattr(sql, "verify_target_schema", lambda *args: {
        "contract_ok": False, "missing_tables": ["kingdee_outbox"], "column_drift": {}})
    result = prep._existing_core(object())
    assert result["state"] == "incompatible" and not result["usable"]
    assert "JEV_KingdeeOutbox" in result["detail"]
