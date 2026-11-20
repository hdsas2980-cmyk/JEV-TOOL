from fastapi.testclient import TestClient

from jev_workspace.app import create_app
from jev_workspace.config import Settings


def test_dev_auto_login_only_for_loopback_and_returns_csrf(tmp_path):
    app = create_app(Settings(root=tmp_path, deployment_profile="development",
                              host="127.0.0.1", dev_auto_login=True))
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        response = client.get("/v1/workspace/session")
        assert response.status_code == 200
        assert response.json()["authenticated"] is True
        csrf = response.json()["csrf_token"]
        assert csrf
        assert client.get("/v1/integration/tasks", headers={"X-JEV-CSRF": csrf}).status_code != 401



def test_dev_auto_login_disabled_keeps_login_gate(tmp_path):
    app = create_app(Settings(root=tmp_path, dev_auto_login=False))
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        response = client.get("/v1/workspace/session")
        assert response.json() == {"authenticated": False}


def test_dev_auto_login_does_not_apply_to_non_loopback_host(tmp_path):
    app = create_app(Settings(root=tmp_path, deployment_profile="development",
                              host="127.0.0.1", dev_auto_login=True))
    with TestClient(app, base_url="http://192.168.1.10:8766") as client:
        response = client.get("/v1/workspace/session")
        assert response.json() == {"authenticated": False}


def test_production_profile_rejects_auto_login(tmp_path):
    try:
        Settings(root=tmp_path, deployment_profile="production", dev_auto_login=True)
    except ValueError as error:
        assert "免登录仅允许" in str(error)
    else:
        raise AssertionError("production配置不得启用免登录")


def test_development_profile_rejects_non_loopback_binding(tmp_path):
    try:
        Settings(root=tmp_path, deployment_profile="development", host="0.0.0.0")
    except ValueError as error:
        assert "回环地址" in str(error)
    else:
        raise AssertionError("development配置不得监听非回环地址")

