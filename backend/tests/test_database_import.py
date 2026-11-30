import sqlite3
from unittest.mock import Mock

import pytest

from jev_workspace import data_management as dm
from jev_workspace.database_import import (
    fingerprint,
    import_core,
    preview,
)
from jev_workspace.desktop_control import dispatch
from jev_workspace.releases.store import digest


@pytest.fixture
def databases(tmp_path):
    from jev_workspace.core.kingdee.storage import KingdeeStore
    roots = [tmp_path / name for name in ("current", "old")]
    for root in roots:
        root.mkdir()
        (root / "jev.env").write_text("JEV_HOST=127.0.0.1\nJEV_STORAGE_ENGINE=sqlite\n")
        store = KingdeeStore(root / "sqlite.db")
        store.put_setting("source:one", {"id": "one", "password_encrypted": "private"})
        store.close()
        dm.migrate(root)
    store = KingdeeStore(roots[1] / "sqlite.db")
    store.put_setting("integration-target:target", {"id": "target"})
    store.put_setting("integration-config:task", {"id": "task"})
    store.close()
    return roots


def test_visible_counts_and_preview_no_secret_or_source_changes(databases):
    root, old = databases
    before = digest(old / "sqlite.db")
    result = dispatch(root, "data-import-preview", {"path": str(old / "sqlite.db")})
    assert result["incoming"] == {"sources": 1, "targets": 1, "tasks": 1, "available": True}
    assert result["current"]["targets"] == 0
    assert "private" not in str(result)
    assert digest(old / "sqlite.db") == before
    assert dispatch(root, "data-status")["integration"]["tasks"] == 0


def test_import_backs_up_current_and_preserves_cache_env_source(databases):
    root, old = databases
    before = {path: digest(path) for path in (root / "cache.db", root / "jev.env", old / "sqlite.db")}
    current = fingerprint(root / "sqlite.db")
    result = dispatch(root, "data-import", preview(root, {"path": str(old / "sqlite.db")}))
    assert result["imported"] and result["integration"]["tasks"] == 1
    assert before == {path: digest(path) for path in before}
    assert fingerprint(root / "backups" / result["backup"]["id"] / "sqlite.db") == current
    assert dm.verify_backup(root, result["backup"]["id"])["verified"]
    assert not list(root.glob(".jev-import-*"))


@pytest.mark.parametrize("changed", ["source", "current", "config"])
def test_preview_changes_refused(databases, changed):
    root, old = databases
    request = preview(root, {"path": str(old / "sqlite.db")})
    if changed == "config":
        (root / "jev.env").write_text((root / "jev.env").read_text() + "# changed\n")
    else:
        with sqlite3.connect((old if changed == "source" else root) / "sqlite.db") as db:
            db.execute("INSERT INTO kingdee_settings(name,value_json) VALUES('source:extra','{}')")
    before = fingerprint(root / "sqlite.db")
    with pytest.raises(dm.DataError, match="已变化"):
        import_core(root, request)
    assert fingerprint(root / "sqlite.db") == before


def test_import_online_refused(databases, monkeypatch):
    from jev_workspace import runtime
    root, old = databases
    request = preview(root, {"path": str(old / "sqlite.db")})
    monkeypatch.setattr(runtime, "service_guard", lambda *args: Mock(acquire=lambda: False))
    with pytest.raises(dm.DataError, match="停止"):
        import_core(root, request)


def test_wrong_source_and_external_storage_refused(databases):
    root, old = databases
    for path in (root / "sqlite.db", old / "cache.db"):
        with pytest.raises(dm.DataError):
            preview(root, {"path": str(path)})
    (root / "jev.env").write_text("JEV_STORAGE_ENGINE=mysql\n")
    with pytest.raises(dm.DataError, match="外部数据库"):
        preview(root, {"path": str(old / "sqlite.db")})


def test_backup_failure_never_replaces_current(databases, monkeypatch):
    root, old = databases
    request = preview(root, {"path": str(old / "sqlite.db")})
    before = fingerprint(root / "sqlite.db")
    monkeypatch.setattr(dm, "_backup", lambda *args: (_ for _ in ()).throw(OSError("full disk")))
    with pytest.raises(OSError):
        import_core(root, request)
    assert fingerprint(root / "sqlite.db") == before
    assert not list(root.glob(".jev-import-*"))
