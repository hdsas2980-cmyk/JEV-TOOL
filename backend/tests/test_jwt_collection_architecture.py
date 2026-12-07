import json
import time
from pathlib import Path

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.security import IdentityStore, JwtAuth, _protect, COOKIE_NAME
from jev_workspace.collection_store import CollectionStore, CollectionError, COLUMNS

PASSWORD = "IsolatedWorkspacePassword!"

def login(client):
    response = client.post("/v1/auth/login", json={"username": "admin", "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]

def test_login_bearer_cookie_revocation_and_reset(tmp_path):
    with TestClient(create_app(Settings(root=tmp_path))) as client:
        token = login(client)
        assert token.count(".") == 2
        assert client.get("/v1/workspace/session").json()["username"] == "admin"
        assert client.get("/v1/workspace/settings", headers={"Authorization": "Bearer " + token}).status_code == 410
        assert client.post("/v1/auth/tokens", headers={"JEV-API-KEY": "old"}).status_code == 410
        assert client.get("/v1/workspace/settings?access_token=" + token).status_code == 401
        assert client.get("/v1/auth/token-clock", headers={"Authorization": "Bearer " + token}).status_code == 200
        assert client.post("/v1/auth/logout", headers={"Authorization": "Bearer " + token}).status_code == 200
        assert client.get("/v1/workspace/settings", headers={"Authorization": "Bearer " + token}).status_code == 401
        fresh = login(client)
        store = IdentityStore(tmp_path)
        view = store.view()
        store.reset("admin", "ReplacementPassword1!", "ReplacementPassword1!", view["revision"])
        assert client.get("/v1/workspace/settings", headers={"Authorization": "Bearer " + fresh}).status_code == 401
        assert client.post("/v1/auth/login", json={"username": "admin", "password": "ReplacementPassword1!"}).status_code == 200
        assert "JEV_ADMIN_PASSWORD" not in (tmp_path / "jev.env").read_text() if (tmp_path / "jev.env").exists() else True

def test_claims_expiry_algorithm_and_restart(tmp_path):
    store = IdentityStore(tmp_path)
    auth = JwtAuth(store)
    token, _ = auth.login("admin", PASSWORD, "local")
    identity = store.read()
    claims = jwt.decode(token, options={"verify_signature": False})
    for patch in ({"exp": int(time.time()) - 10}, {"iss": "other"}, {"aud": "other"}, {"type": "refresh"}, {"role": "gateway"}, {"ver": 900}):
        bad = jwt.encode(claims | patch, _protect(identity["signing_key"], True), algorithm="HS256")
        assert auth.get(bad) is None
    assert auth.get(jwt.encode(claims, "", algorithm="none")) is None
    assert auth.get(token[:-4] + "xxxx") is None
    auth.logout(token)
    assert JwtAuth(store).get(token) is None

def test_no_dev_bypass_and_cookie_csrf(tmp_path):
    with TestClient(create_app(Settings(root=tmp_path, host="127.0.0.1", deployment_profile="development", dev_auto_login=True))) as client:
        assert not client.get("/v1/workspace/session").json()["authenticated"]
        login(client)
        assert client.post("/v1/workspace/logout").status_code == 403
        assert client.post("/v1/auth/login", json={"password": PASSWORD}).status_code == 422
        assert client.get("/v1/workspace/settings", headers={"Authorization": "Bearer invalid"}).status_code == 401

def test_collection_idempotency_fields_and_transaction(tmp_path):
    store = CollectionStore(tmp_path, {})
    assert store.initialize()["ready"]
    raw = {"id": 100, "recordId": 20, "userId": "u1", "userCheckTime": 1796000000000,
           "workDate": 1795910400000, "checkType": "OnDuty", "unknownFutureField": "保留"}
    assert store.write_records([{"payload": raw}], "dingtalk:test") == 1
    assert store.write_records([{"payload": raw | {"timeResult": "Normal"}}], "dingtalk:test") == 1
    assert store.status()["rows"] == 1
    with store.connect() as db:
        row = db.execute('SELECT userCheckTime,timeResult,payloadJson FROM DingDingAttendanceRecordTable').fetchone()
        assert row[0] == raw["userCheckTime"] and row[1] == "Normal"
        assert json.loads(row[2])["unknownFutureField"] == "保留"
    with pytest.raises(CollectionError):
        store.write_records([{"payload": raw | {"id": 200}}, {"payload": {"id": 300}}], "dingtalk:test")
    assert store.status()["rows"] == 1

def test_incompatible_collection_table_is_not_overwritten(tmp_path):
    store = CollectionStore(tmp_path, {})
    with store.connect() as db:
        db.execute('CREATE TABLE DingDingAttendanceRecordTable (other TEXT)')
        db.execute('INSERT INTO DingDingAttendanceRecordTable VALUES (?)', ('keep',))
    with pytest.raises(CollectionError):
        store.initialize()
    with store.connect() as db:
        assert db.execute('SELECT other FROM DingDingAttendanceRecordTable').fetchone()[0] == 'keep'

def test_existing_short_password_migrates_but_new_short_password_is_rejected(tmp_path, monkeypatch):
    monkeypatch.delenv('JEV_ADMIN_PASSWORD', raising=False)
    (tmp_path/'jev.env').write_text('JEV_ADMIN_PASSWORD="old123"\n')
    store=IdentityStore(tmp_path);auth=JwtAuth(store)
    token,_=auth.login('admin','old123','local')
    assert auth.get(token)
    assert 'JEV_ADMIN_PASSWORD' not in (tmp_path/'jev.env').read_text()
    with pytest.raises(ValueError):store.reset('admin','old123','old123',1)


def test_password_reset_survives_restart_and_repairs_inaccessible_key(tmp_path,monkeypatch):
    import jev_workspace.security as security
    store=IdentityStore(tmp_path);auth=JwtAuth(store)
    old,_=auth.login('admin',PASSWORD,'local')
    original=security._protect
    def inaccessible(value,decrypt=False):
        if decrypt:raise ValueError('different Windows account')
        return original(value,decrypt)
    monkeypatch.setattr(security,'_protect',inaccessible)
    view=store.view()
    store.reset('admin','NewResetPassword1!','NewResetPassword1!',view['revision'])
    monkeypatch.setattr(security,'_protect',original)
    current=JwtAuth(IdentityStore(tmp_path))
    assert current.get(old) is None
    assert current.login('admin','NewResetPassword1!','local')[0]


@pytest.mark.parametrize('path',['/v1/workspace/ocr/status','/v1/workspace/settings','/v1/auth/token-clock'])
def test_old_credential_forms_are_rejected_across_modules(tmp_path,path):
    with TestClient(create_app(Settings(root=tmp_path))) as client:
        token=login(client)
        assert client.get(path+'?access_token='+token).status_code==401
        assert client.get(path,headers={'JEV-API-KEY':'retired'}).status_code==401

def test_login_and_restored_session_share_readonly_ui_preferences(tmp_path):
    with TestClient(create_app(Settings(root=tmp_path))) as client:
        client.app.state.module_effective['JEV_UI_NOTIFICATION_POSITION'] = 'bottom-center'
        result = client.post('/v1/auth/login', json={'username': 'admin', 'password': PASSWORD})
        assert result.status_code == 200
        expected = {'notification_position': 'bottom-center'}
        assert result.json()['ui_preferences'] == expected
        assert client.get('/v1/workspace/session').json()['ui_preferences'] == expected
        assert client.get('/v1/workspace/settings').status_code == 410
