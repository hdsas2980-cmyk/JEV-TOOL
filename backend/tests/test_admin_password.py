"""Identity migration replaces recoverable plaintext configuration."""
import os
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.security import IdentityStore, JwtAuth, hash_password, verify_password
from jev_workspace.desktop_control import dispatch
from jev_workspace.runtime import service_guard

FIRST="Env-Admin-Password-First1!"
SECOND="Env-Admin-Password-Second1!"

def test_file_migration_and_retired_parameters_removed(tmp_path, monkeypatch):
    monkeypatch.setenv("JEV_ADMIN_PASSWORD", SECOND)
    path=tmp_path/"jev.env"
    path.write_text(f'JEV_ADMIN_PASSWORD="{FIRST}"\nJEV_API_KEY=old\nJEV_DEV_AUTO_LOGIN=true\nOTHER=keep\n',encoding="utf-8")
    store=IdentityStore(tmp_path)
    auth=JwtAuth(store)
    token,_=auth.login("admin",FIRST,"local")
    assert auth.get(token)
    assert "OTHER=keep" in path.read_text()
    assert "JEV_ADMIN_PASSWORD" not in path.read_text()
    assert "JEV_API_KEY" not in path.read_text()
    assert FIRST not in store.path.read_text(encoding="utf-8")
    assert "JEV_ADMIN_PASSWORD" not in os.environ

def test_new_install_requires_local_password_initialization(tmp_path, monkeypatch):
    monkeypatch.delenv("JEV_ADMIN_PASSWORD")
    (tmp_path/"jev.env").write_text("JEV_PORT=8766\n")
    with TestClient(create_app(Settings(root=tmp_path))) as client:
        assert client.get("/v1/workspace/session").json()=={"authenticated":False,"setup_required":True}
        view=dispatch(tmp_path,"settings")
        assert not view["account"]["configured"]
        dispatch(tmp_path,"auth-reset",{"username":"operator","password":FIRST,"confirmation":FIRST,"revision":view["account"]["revision"]})
        assert client.post("/v1/auth/login",json={"username":"operator","password":FIRST}).status_code==200
    assert not (tmp_path/"admin-first-login.txt").exists()

def test_env_edit_cannot_override_established_identity(tmp_path):
    path=tmp_path/"jev.env";path.write_text(f"JEV_ADMIN_PASSWORD={FIRST}\n")
    auth=JwtAuth(IdentityStore(tmp_path));token,_=auth.login("admin",FIRST,"local")
    path.write_text(f"JEV_ADMIN_PASSWORD={SECOND}\n")
    again=JwtAuth(IdentityStore(tmp_path))
    assert again.get(token)
    with pytest.raises(HTTPException):again.login("admin",SECOND,"local")

def test_reset_is_revision_controlled_and_persistent(tmp_path):
    store=IdentityStore(tmp_path);auth=JwtAuth(store);view=store.view()
    store.reset("operator",SECOND,SECOND,view["revision"])
    with pytest.raises(HTTPException):store.reset("attacker",FIRST,FIRST,view["revision"])
    assert JwtAuth(store).login("operator",SECOND,"local")[1].username=="operator"

@pytest.mark.parametrize("password",["short","x"*257,"invalid\npassword!","invalid\rpassword!","invalid\0password!"])
def test_invalid_passwords_do_not_modify_identity(tmp_path,password):
    store=IdentityStore(tmp_path);view=store.view();before=store.path.read_bytes()
    with pytest.raises(ValueError):store.reset("admin",password,password,view["revision"])
    assert store.path.read_bytes()==before

@pytest.mark.parametrize("password",[' Spaces and 密码 1! ','Quotes\"and#secret1!','Aa1!'+ 'a'*252])
def test_password_unicode_and_quotes_roundtrip(tmp_path,password):
    store=IdentityStore(tmp_path);view=store.view();store.reset("admin",password,password,view["revision"])
    assert JwtAuth(store).login("admin",password,"local")[1]

@pytest.mark.parametrize("wrong",["bad",None,"", "$broken$"])
def test_invalid_hash_is_false(wrong):
    assert not verify_password(FIRST,wrong)

def test_invalid_migration_does_not_hold_service_lock(tmp_path):
    (tmp_path/"jev.env").write_text("JEV_ADMIN_PASSWORD="+"x"*257+"\n")
    with pytest.raises(ValueError):
        with TestClient(create_app(Settings(root=tmp_path))):pass
    guard=service_guard(tmp_path);assert guard.acquire();guard.release()
