"""NX JU_VER token publishing boundary and overlap regression tests."""

import time
from datetime import datetime

import jwt
import pytest
from conftest import PASSWORD

from jev_workspace.nx_token_sync import NxTokenSynchronizer, validate_config
from jev_workspace.security import IdentityStore, JwtAuth


def test_validate_nx_token_sync_requires_exact_single_row_target():
    disabled = validate_config({})
    assert not disabled["enabled"] and disabled["table"] == "JU_VER"
    with pytest.raises(ValueError, match="唯一定位"):
        validate_config({"enabled": True, "key_value": "1"})
    with pytest.raises(ValueError, match="各不相同"):
        validate_config({"enabled": True, "key_field": "expires_in", "key_value": "1"})
    with pytest.raises(ValueError, match="刷新周期"):
        validate_config(
            {
                "enabled": True,
                "key_field": "FId",
                "key_value": "1",
                "refresh_interval_hours": 2,
            }
        )
    with pytest.raises(ValueError, match="字母、数字和下划线"):
        validate_config(
            {
                "enabled": True,
                "schema": "dbo; DROP TABLE x",
                "key_field": "FId",
                "key_value": "1",
            }
        )


def test_minted_jwt_overlap_keeps_previously_published_token_valid(tmp_path):
    auth = JwtAuth(IdentityStore(tmp_path))
    old, _ = auth.login("admin", PASSWORD, "local")
    before = time.time()
    new, expires = auth.issue_admin_token(86400)
    assert auth.validate_access_token(old)
    assert auth.validate_access_token(new)
    assert 86390 <= expires - int(before) <= 86400
    assert jwt.decode(new, options={"verify_signature": False})["sub"] == "admin"


class FakeCursor:
    def __init__(self, rows, *, expiry_type="datetime2"):
        self.rows = rows
        self.expiry_type = expiry_type
        self.rowcount = -1
        self.calls = []
        self.closed = False

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if "INFORMATION_SCHEMA.COLUMNS" in sql:
            self.result = [
                ("access_token", "nvarchar", 512),
                ("expires_in", self.expiry_type, None),
            ]
        elif sql.startswith("SELECT"):
            self.result = self.rows
        else:
            self.rowcount = len(self.rows)

    def fetchall(self):
        return self.result

    def close(self):
        self.closed = True


class FakeDb:
    def __init__(self, rows, *, expiry_type="datetime2"):
        self.cursor_value = FakeCursor(rows, expiry_type=expiry_type)
        self.committed = self.rolled_back = self.closed = False

    def cursor(self):
        return self.cursor_value

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def test_writer_updates_only_the_selected_row_and_commits_once(monkeypatch):
    import jev_workspace.nx_token_sync as module

    db = FakeDb([(1,)])
    monkeypatch.setattr(module, "credential", lambda store, kind, value, decrypt=False: "secret")
    sync = NxTokenSynchronizer(
        None, None, connection_factory=lambda db=db, **kwargs: db
    )
    source = {
        "server": "nx",
        "port": 1433,
        "username": "writer",
        "database": "NX",
        "password_encrypted": "enc",
    }
    config = validate_config(
        {
            "enabled": True,
            "schema": "dbo",
            "table": "JU_VER",
            "token_field": "access_token",
            "key_field": "FId",
            "key_value": "1",
            "refresh_interval_hours": 12,
        }
    )
    expires = 1_797_000_000
    sync._write_token(source, config, "jwt-token", expires)
    assert db.committed and not db.rolled_back
    assert (
        db.cursor_value.calls[2][0]
        == "UPDATE [dbo].[JU_VER] SET [access_token]=%s, [expires_in]=%s "
        "WHERE [FId]=%s"
    )
    assert db.cursor_value.calls[2][1] == (
        "jwt-token",
        datetime.fromtimestamp(expires).replace(microsecond=0),
        "1",
    )
    assert db.closed and db.cursor_value.closed


def test_writer_refuses_zero_or_multiple_matches_without_update(monkeypatch):
    import jev_workspace.nx_token_sync as module

    monkeypatch.setattr(module, "credential", lambda store, kind, value, decrypt=False: "secret")
    config = validate_config({"enabled": True, "key_field": "FId", "key_value": "1"})
    source = {
        "server": "nx",
        "port": 1433,
        "username": "writer",
        "database": "NX",
        "password_encrypted": "enc",
    }
    for rows in ([], [(1,), (1,)]):
        db = FakeDb(rows)
        sync = NxTokenSynchronizer(
            None, None, connection_factory=lambda db=db, **kwargs: db
        )
        with pytest.raises(ValueError, match="必须且只能匹配一行"):
            sync._write_token(source, config, "jwt-token", 1_797_000_000)
        assert db.rolled_back and not db.committed
        assert len(db.cursor_value.calls) == 2


def test_writer_rejects_date_only_expiry_field_before_token_write(monkeypatch):
    import jev_workspace.nx_token_sync as module

    monkeypatch.setattr(module, "credential", lambda store, kind, value, decrypt=False: "secret")
    db = FakeDb([(1,)], expiry_type="date")
    sync = NxTokenSynchronizer(None, None, connection_factory=lambda **kwargs: db)
    config = validate_config({"enabled": True, "key_field": "FId", "key_value": "1"})
    source = {
        "server": "nx",
        "port": 1433,
        "username": "writer",
        "database": "NX",
        "password_encrypted": "enc",
    }
    with pytest.raises(ValueError, match="DATETIME或DATETIME2"):
        sync._write_token(source, config, "jwt-token", 1_797_000_000)
    assert db.rolled_back and not db.committed
    assert len(db.cursor_value.calls) == 1
