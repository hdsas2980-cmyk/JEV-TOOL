from fastapi.testclient import TestClient

from jev_workspace.app import create_app
from jev_workspace.config import Settings


def test_dev_auto_login_flag_is_inert_even_on_loopback(tmp_path):
    app = create_app(Settings(root=tmp_path, deployment_profile="development", host="127.0.0.1", dev_auto_login=True))
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        assert client.get("/v1/workspace/session").json()["authenticated"] is False
        assert client.get("/v1/integration/tasks").status_code == 401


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


def test_production_ignores_retired_auto_login(tmp_path):
    with TestClient(create_app(Settings(root=tmp_path, dev_auto_login=True))) as client:
        assert not client.get("/v1/workspace/session").json()["authenticated"]


def test_development_profile_rejects_non_loopback_binding(tmp_path):
    try:
        Settings(root=tmp_path, deployment_profile="development", host="0.0.0.0")
    except ValueError as error:
        assert "回环地址" in str(error)
    else:
        raise AssertionError("development配置不得监听非回环地址")

