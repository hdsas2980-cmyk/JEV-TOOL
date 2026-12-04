"""JWT format migration, explicit LAN settings and consistent new-password policy."""
import secrets
import time

import jwt
import pytest
from fastapi.testclient import TestClient

from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.security import IdentityStore, JwtAuth, _protect, validate_password
from conftest import PASSWORD


def legacy_token(auth):
    identity = auth.store.read()
    now = int(time.time())
    claims = {"iss": identity["issuer"], "aud": "jev-modules", "sub": "admin",
              "iat": now, "nbf": now, "exp": now + 1800, "jti": secrets.token_urlsafe(24),
              "ver": identity["version"], "type": "access", "role": "admin",
              "account_ver": identity["version"], "csrf": secrets.token_urlsafe(24)}
    return jwt.encode(claims, _protect(identity["signing_key"], True), algorithm="HS256"), claims


def test_compact_is_standard_jwt_and_shorter_without_reducing_signature(tmp_path):
    auth = JwtAuth(IdentityStore(tmp_path))
    old, _ = legacy_token(auth)
    token, session = auth.login("admin", PASSWORD, "local")
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["v"] == 2 and set(claims) == {"iss", "aud", "sub", "iat", "nbf", "exp", "jti", "ver", "av", "v"}
    assert len(token) <= len(old) * .8
    assert len(token.split(".")[2]) == 43
    assert len(session.csrf) == 32 and session.csrf != claims["jti"]
    assert JwtAuth(auth.store).get(token) == session
    assert auth.get(session.csrf) is None


def test_v1_and_v2_coexist_and_revoke_across_restart_and_reset(tmp_path):
    auth = JwtAuth(IdentityStore(tmp_path))
    old, claims = legacy_token(auth)
    new, _ = auth.login("admin", PASSWORD, "local")
    assert auth.get(old).csrf == claims["csrf"]
    auth.logout(old)
    again = JwtAuth(auth.store)
    assert again.get(old) is None and again.get(new)
    old2, _ = legacy_token(auth)
    view = auth.store.view()
    auth.store.reset("admin", "Abcdef1!", "Abcdef1!", view["revision"])
    assert again.get(old2) is None and again.get(new) is None
    assert again.login("admin", "Abcdef1!", "local")[1]


@pytest.mark.parametrize("patch", [{"v": 3}, {"v": True}, {"av": 999}, {"role": "admin"},
                                  {"type": "access"}, {"csrf": "fake"}, {"app_id": "fake"},
                                  {"iat": "future"}, {"nbf": "future"}])
def test_compact_cannot_inject_legacy_scope_or_future_claims(tmp_path, patch):
    auth = JwtAuth(IdentityStore(tmp_path)); token, _ = auth.login("admin", PASSWORD, "local")
    claims = jwt.decode(token, options={"verify_signature": False})
    # Resolve relative time at execution, not collection: the full suite may
    # take longer than five minutes before this security assertion runs.
    effective_patch = {key: int(time.time()) + 300 if value == "future" else value
                       for key, value in patch.items()}
    forged = jwt.encode(claims | effective_patch, _protect(auth.store.read()["signing_key"], True), algorithm="HS256")
    assert auth.get(forged) is None


@pytest.mark.parametrize("field", ["iss", "aud", "sub", "iat", "nbf", "exp", "jti", "ver", "av", "v"])
def test_compact_missing_claim_fails_closed(tmp_path, field):
    auth = JwtAuth(IdentityStore(tmp_path)); token, _ = auth.login("admin", PASSWORD, "local")
    claims = jwt.decode(token, options={"verify_signature": False}); claims.pop(field)
    forged = jwt.encode(claims, _protect(auth.store.read()["signing_key"], True), algorithm="HS256")
    assert auth.get(forged) is None


def test_compact_cookie_csrf_and_legacy_cookie_still_work(tmp_path):
    with TestClient(create_app(Settings(root=tmp_path))) as client:
        response = client.post("/v1/auth/login", json={"username": "admin", "password": PASSWORD}).json()
        assert client.post("/v1/auth/logout", headers={"X-JEV-CSRF": "wrong"}).status_code == 403
        assert client.get("/v1/workspace/session").json()["csrf_token"] == response["csrf_token"]
        assert client.post("/v1/auth/logout", headers={"X-JEV-CSRF": response["csrf_token"]}).status_code == 200
        old, claims = legacy_token(client.app.state.auth)
        client.cookies.set("jev_jwt", old)
        assert client.post("/v1/auth/logout", headers={"X-JEV-CSRF": claims["csrf"]}).status_code == 200


@pytest.mark.parametrize("password", ["Abcdef1!", "Aa1!" + "a"*252, "Aa1! 中文 空格"])
def test_strong_password_at_eight_characters(password):
    validate_password(password)


@pytest.mark.parametrize("password", ["Abcde1!", "abcdefgh!1", "ABCDEFGH!1", "Abcdefgh!", "Abcdefgh1", "Abcdef1 ", "Aa1!"+"a"*253, "Abcde1!\t"])
def test_missing_password_category_rejected(password):
    with pytest.raises(ValueError): validate_password(password)


def test_lan_requires_explicit_production_and_remains_authenticated(tmp_path):
    with pytest.raises(ValueError): Settings(root=tmp_path, host="0.0.0.0", deployment_profile="development")
    with TestClient(create_app(Settings(root=tmp_path, host="0.0.0.0", deployment_profile="production"))) as client:
        assert client.get("/v1/workspace/settings").status_code == 401
        assert client.post("/v1/auth/tokens").status_code == 410
        token = client.post("/v1/auth/login", json={"username": "admin", "password": PASSWORD}).json()["access_token"]
        assert client.get("/v1/workspace/settings", headers={"Authorization": "Bearer "+token}).status_code == 410


def test_gateway_password_change_enforces_policy_and_revokes_compact_scope(tmp_path):
    with TestClient(create_app(Settings(root=tmp_path, gateway_enabled=True))) as client:
        token = client.post("/v1/auth/login", json={"username": "admin", "password": PASSWORD}).json()["access_token"]
        headers = {"Authorization": "Bearer " + token}
        result = client.post("/v1/gateway/config/apps", headers=headers, json={"name": "isolated", "password": "Abcdef1!", "groups": ["default"]})
        assert result.status_code == 200, result.text
        app = result.json()
        login = client.post("/v1/auth/login", json={"username": app["username"], "password": "Abcdef1!"}).json()
        for route in ("/v1/workspace/settings", "/v1/workspace/ocr/status", "/v1/integration/sources"):
            assert client.get(route, headers={"Authorization": "Bearer " + login["access_token"]}).status_code in (401,403)
        path = "/v1/gateway/apps/" + app["id"] + "/rotate"
        assert client.post(path, headers=headers, json={"version": app["version"], "password": "weakpassword", "confirmation": "weakpassword"}).status_code == 422
        assert client.app.state.auth.get(login["access_token"])
        assert client.post(path, headers=headers, json={"version": app["version"], "password": "Abcdef2!", "confirmation": "Abcdef2!"}).status_code == 200
        assert client.app.state.auth.get(login["access_token"]) is None


def test_desktop_reset_accepts_eight_strong_characters_and_revokes(tmp_path):
    from jev_workspace.desktop_control import dispatch
    auth = JwtAuth(IdentityStore(tmp_path))
    token, _ = auth.login("admin", PASSWORD, "local")
    revision = dispatch(tmp_path, "settings")["account"]["revision"]
    result = dispatch(tmp_path, "auth-reset", {"username": "admin", "password": "Abcdef1!",
        "confirmation": "Abcdef1!", "revision": revision})
    assert result["revision"] == revision + 1 and result["tokens_revoked"]
    assert auth.get(token) is None
    assert auth.login("admin", "Abcdef1!", "local")[1].role == "admin"


@pytest.mark.parametrize("password", ["Abcde1!", "abcdefgh!1", "ABCDEFGH!1", "Abcdefgh!", "Abcdefgh1"])
def test_desktop_reset_rejects_weak_password_without_changing_identity(tmp_path, password):
    from jev_workspace.desktop_control import dispatch
    auth = JwtAuth(IdentityStore(tmp_path))
    token, _ = auth.login("admin", PASSWORD, "local")
    revision = dispatch(tmp_path, "settings")["account"]["revision"]
    before = auth.store.path.read_bytes()
    with pytest.raises(ValueError):
        dispatch(tmp_path, "auth-reset", {"username": "admin", "password": password,
            "confirmation": password, "revision": revision})
    assert auth.store.path.read_bytes() == before
    assert auth.get(token)
