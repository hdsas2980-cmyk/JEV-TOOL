"""Isolated real startup/login checks for editable plaintext env passwords."""
import os

import pytest
from fastapi.testclient import TestClient

from jev_workspace.admin_password import load_admin_password_hash
from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.runtime import service_guard
from jev_workspace.security import COOKIE_NAME, hash_password, verify_password

FIRST = "Env-Admin-Password-First!"
SECOND = "Env-Admin-Password-Second!"
HEADER = "JEV工作台首次管理员登录密码（仅供本机保管）："


def open_client(root):
    return TestClient(create_app(Settings(root=root)))


def test_file_password_beats_legacy_hash_and_inherited_password(tmp_path, monkeypatch):
    monkeypatch.setenv("JEV_ADMIN_PASSWORD_HASH", hash_password(SECOND))
    path = tmp_path / "jev.env"
    path.write_text(f'JEV_ADMIN_PASSWORD="{FIRST}"\nOTHER=keep\n', encoding="utf-8-sig")
    with open_client(tmp_path) as client:
        assert client.post("/v1/workspace/login", json={"password": FIRST}).status_code == 200
        assert client.post("/v1/workspace/login", json={"password": SECOND}).status_code == 401
        assert "OTHER=keep" in path.read_text(encoding="utf-8-sig")
        assert not (tmp_path / "admin-first-login.txt").exists()


def test_first_start_generates_once_in_env_not_txt(tmp_path, monkeypatch, caplog):
    monkeypatch.delenv("JEV_ADMIN_PASSWORD", raising=False)
    path = tmp_path / "jev.env"
    with open_client(tmp_path) as client:
        password = os.environ["JEV_ADMIN_PASSWORD"]
        assert len(password) >= 12
        assert f'JEV_ADMIN_PASSWORD="{password}"' in path.read_text(encoding="utf-8-sig")
        assert client.post("/v1/workspace/login", json={"password": password}).status_code == 200
        assert not (tmp_path / "admin-first-login.txt").exists()
        assert "JEV_ADMIN_PASSWORD_HASH=" not in path.read_text(encoding="utf-8-sig")
    monkeypatch.delenv("JEV_ADMIN_PASSWORD", raising=False)
    with open_client(tmp_path) as client:
        assert client.post("/v1/workspace/login", json={"password": password}).status_code == 200
    assert password not in caplog.text


def test_edit_env_and_restart_changes_login_and_invalidates_sessions(tmp_path):
    path = tmp_path / "jev.env"
    path.write_text(f'JEV_ADMIN_PASSWORD="{FIRST}"\n', encoding="utf-8")
    with open_client(tmp_path) as client:
        assert client.post("/v1/workspace/login", json={"password": FIRST}).status_code == 200
        old_session = client.cookies.get(COOKIE_NAME)
        path.write_text(f'JEV_ADMIN_PASSWORD="{SECOND}"\n', encoding="utf-8")
        assert client.post("/v1/workspace/login", json={"password": SECOND}).status_code == 401
        assert client.get("/v1/workspace/session").json()["authenticated"]
    with open_client(tmp_path) as client:
        assert client.get("/v1/workspace/session", headers={"Cookie": COOKIE_NAME + "=" + old_session}).json() == {"authenticated": False}
        assert client.post("/v1/workspace/login", json={"password": FIRST}).status_code == 401
        assert client.post("/v1/workspace/login", json={"password": SECOND}).status_code == 200


@pytest.mark.parametrize("with_hash", [False, True])
def test_automatic_legacy_initial_migration(tmp_path, monkeypatch, with_hash):
    monkeypatch.delenv("JEV_ADMIN_PASSWORD", raising=False)
    if with_hash:
        monkeypatch.setenv("JEV_ADMIN_PASSWORD_HASH", hash_password(FIRST))
    (tmp_path / "admin-first-login.txt").write_text(HEADER + "\n" + FIRST + "\n", encoding="utf-8")
    path = tmp_path / "jev.env"
    path.write_text("OTHER=value\n", encoding="utf-8")
    with open_client(tmp_path) as client:
        assert client.post("/v1/workspace/login", json={"password": FIRST}).status_code == 200
    saved = path.read_text(encoding="utf-8-sig")
    assert f'JEV_ADMIN_PASSWORD="{FIRST}"' in saved and "OTHER=value" in saved


@pytest.mark.parametrize("legacy_file", [None, "stale", "malformed"])
def test_stale_txt_or_hash_only_cannot_reset_existing_password(tmp_path, monkeypatch, legacy_file):
    monkeypatch.delenv("JEV_ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("JEV_ADMIN_PASSWORD_HASH", hash_password(SECOND))
    if legacy_file:
        content = HEADER + "\n" + FIRST + "\n" if legacy_file == "stale" else "invalid-file"
        (tmp_path / "admin-first-login.txt").write_text(content, encoding="utf-8")
    with open_client(tmp_path) as client:
        assert client.post("/v1/workspace/login", json={"password": SECOND}).status_code == 200
        assert client.post("/v1/workspace/login", json={"password": FIRST}).status_code == 401
    assert "JEV_ADMIN_PASSWORD=" not in (tmp_path / "jev.env").read_text(encoding="utf-8-sig")
    (tmp_path / "jev.env").write_text(f'JEV_ADMIN_PASSWORD="{FIRST}"\n', encoding="utf-8")
    with open_client(tmp_path) as client:
        assert client.post("/v1/workspace/login", json={"password": FIRST}).status_code == 200
        assert client.post("/v1/workspace/login", json={"password": SECOND}).status_code == 401


@pytest.mark.parametrize("password", ["too-short", "x" * 257, "invalid\npassword!", "invalid\rpassword!", "invalid\0password!"])
def test_invalid_password_fails_safely_and_releases_lock(tmp_path, monkeypatch, caplog, password):
    monkeypatch.setenv("JEV_ADMIN_PASSWORD_HASH", hash_password(FIRST))
    if "\0" in password:
        (tmp_path / "jev.env").write_text('JEV_ADMIN_PASSWORD="' + password + '"\n', encoding="utf-8")
    else:
        monkeypatch.setenv("JEV_ADMIN_PASSWORD", password)
    with pytest.raises(ValueError, match="JEV_ADMIN_PASSWORD必须") as caught, open_client(tmp_path):
        pass
    assert password not in str(caught.value) and password not in caplog.text
    guard = service_guard(tmp_path)
    assert guard.acquire()
    guard.release()


@pytest.mark.parametrize("password", ['首尾#等号=美元$"和单引号\'密码', '  Keep-My-Spaces!  '])
def test_literal_password_not_interpolated_or_trimmed(tmp_path, password):
    path = tmp_path / "jev.env"
    path.write_text('JEV_ADMIN_PASSWORD="' + password + '"\n', encoding="utf-8-sig")
    assert verify_password(password, load_admin_password_hash(path))
    with open_client(tmp_path) as client:
        assert client.post("/v1/workspace/login", json={"password": password}).status_code == 200


def test_no_plaintext_in_settings_static_errors_or_logs(tmp_path, caplog):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "index.html").write_text("<h1>Workspace</h1>", encoding="utf-8")
    (tmp_path / "jev.env").write_text(f'JEV_ADMIN_PASSWORD="{FIRST}"\n', encoding="utf-8")
    with open_client(tmp_path) as client:
        login = client.post("/v1/workspace/login", json={"password": FIRST})
        assert login.status_code == 200
        client.headers["X-JEV-CSRF"] = login.json()["csrf_token"]
        settings = client.get("/v1/workspace/settings")
        responses = [login, settings, client.get("/v1/workspace/status"), client.get("/jev.env"),
                     client.get("/admin-first-login.txt"),
                     client.post("/v1/workspace/login", json={"password": FIRST * 100})]
        assert [r.status_code for r in responses[-3:]] == [404, 404, 422]
        for response in responses:
            assert FIRST not in response.text
        assert client.put("/v1/workspace/settings", json={"expected_revision": settings.json()["revision"],
            "values": {"JEV_ADMIN_PASSWORD": SECOND}}).status_code == 422
    assert FIRST not in caplog.text and SECOND not in caplog.text


@pytest.mark.parametrize("value", ['"A-long-first-line!\nsecond-line"', "'Unclosed-password-value", '"'])
def test_multiline_or_unclosed_file_password_is_rejected(tmp_path, value):
    path = tmp_path / "jev.env"
    path.write_text("JEV_ADMIN_PASSWORD=" + value + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="JEV_ADMIN_PASSWORD引号未闭合"):
        load_admin_password_hash(path)


def test_blank_template_generates_persistent_local_password(tmp_path):
    path = tmp_path / "jev.env"
    path.write_text("JEV_ADMIN_PASSWORD=\nOTHER=keep\n", encoding="utf-8")
    with open_client(tmp_path) as client:
        generated = os.environ["JEV_ADMIN_PASSWORD"]
        assert verify_password(generated, client.app.state.admin_sessions.password_hash)
    saved = path.read_text(encoding="utf-8-sig")
    assert f'JEV_ADMIN_PASSWORD="{generated}"' in saved and "OTHER=keep" in saved
    assert not (tmp_path / "admin-first-login.txt").exists()
