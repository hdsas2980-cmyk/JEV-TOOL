"""Isolated principal/JWT contracts; no production accounts or source requests."""
import json
import time
from copy import deepcopy
from dataclasses import replace

import jwt
import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from jev_workspace.collection.principals import (
    KEY,
    Grant,
    PrincipalDefinition,
    Principals,
)
from jev_workspace.collection.repository import CollectionConflict
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.security import (
    IdentityStore,
    JwtAuth,
    Session,
    _protect,
    require_admin,
)

PASSWORD = "SyntheticCollectorAa1!"
ADMIN = Session("unused", time.time() + 1800, "admin", "admin")
GRANT = {"permission": "task.execute", "kind": "tasks", "ids": ["task-a"]}


def definition(**patch):
    return {"name": "合成测试账户", "enabled": True, "grants": [GRANT],
            "password": PASSWORD, "password_confirmation": PASSWORD, **patch}


@pytest.fixture
def domain(tmp_path):
    store = KingdeeStore(tmp_path / "sqlite.db")
    principals = Principals(store)
    auth = JwtAuth(IdentityStore(tmp_path), collection_accounts=lambda: principals)
    yield principals, auth
    store.close()


def create(principals, **patch):
    return principals.save(principals.read()["revision"], "operator", definition(**patch), ADMIN, create=True)


def test_empty_store_has_no_automatic_accounts_or_grants(domain):
    principals, auth = domain
    assert principals.store.setting(KEY) is None
    assert principals.list(ADMIN) == {"revision": 0, "items": [], "audit": [], "audit_count": 0, "audit_capacity": 10000,
                                      "archived_audit_count": 0, "archive_batches": 0, "archive_head": None}
    assert principals.account("collection:operator") is None
    with pytest.raises(HTTPException) as exc:
        auth.login("collection:operator", PASSWORD, "local")
    assert exc.value.status_code == 401
    assert principals.store.setting(KEY) is None


def test_creation_password_hash_and_audit_are_not_public(domain):
    principals, _ = domain
    result = create(principals)
    assert result["revision"] == 1
    assert result["item"]["username"] == "collection:operator"
    assert "password_hash" not in result["item"]
    assert PASSWORD not in json.dumps(principals.read())
    assert PASSWORD not in repr(PrincipalDefinition.model_validate(definition()))
    view = principals.list(ADMIN)
    assert "password_hash" not in json.dumps(view)
    assert view["audit"][0]["actor"] == "admin"
    assert view["audit"][0]["action"] == "create"


def test_disabled_by_default_and_never_grants_by_default(domain):
    principals, auth = domain
    body = definition(); del body["enabled"]; del body["grants"]
    principals.save(0, "operator", body, ADMIN, create=True)
    assert not principals.read()["accounts"]["operator"]["enabled"]
    assert principals.read()["accounts"]["operator"]["grants"] == []
    with pytest.raises(HTTPException):
        auth.login("collection:operator", PASSWORD, "local")


def test_jwt_current_subject_and_no_legacy_admin_access(domain):
    principals, auth = domain
    create(principals)
    token, actor = auth.login("collection:operator", PASSWORD, "local")
    assert actor.role == "collection" and actor.principal_id == "operator" and actor.app_id is None
    assert auth.get(token) == actor
    assert not auth.validate_access_token(token)
    assert set(jwt.decode(token, options={"verify_signature": False})) == {"iss", "aud", "sub", "iat", "nbf", "exp", "jti", "ver", "av", "v"}
    app = FastAPI(); app.state.auth = auth
    @app.get("/admin", dependencies=[Depends(require_admin)])
    def admin_route():
        return {"should_not_reach": True}
    with TestClient(app) as client:
        assert client.get("/admin", headers={"Authorization": "Bearer " + token}).status_code == 403
    assert principals.allows(actor, "task.execute", "tasks", "task-a")
    assert not principals.allows(actor, "task.execute", "tasks", "task-b")
    assert not principals.allows(actor, "task.publish", "tasks", "task-a")
    assert not principals.allows(actor, "source.use", "applications", "task-a")


@pytest.mark.parametrize("patch", [{"enabled": False}, {"grants": []},
    {"password": "ChangedCollectorBb2!", "password_confirmation": "ChangedCollectorBb2!"}])
def test_account_edits_revoke_existing_jwt_immediately(domain, patch):
    principals, auth = domain; create(principals)
    token, actor = auth.login("collection:operator", PASSWORD, "local")
    body = definition(password=None, password_confirmation=None) | patch
    principals.save(1, "operator", body, ADMIN)
    assert auth.get(token) is None
    if patch.get("enabled") is False or patch.get("grants") == []:
        assert not principals.allows(actor, "task.execute", "tasks", "task-a")


def test_archive_retains_identity_never_reuses_schedule_subject(domain):
    principals, auth = domain; create(principals)
    token, actor = auth.login("collection:operator", PASSWORD, "local")
    principals.archive(1, "operator", ADMIN)
    assert auth.get(token) is None
    assert not principals.allows(actor, "task.execute", "tasks", "task-a")
    assert principals.read()["accounts"]["operator"]["archived"]
    with pytest.raises(CollectionConflict):
        principals.save(2, "operator", definition(), ADMIN, create=True)
    with pytest.raises(ValueError):
        principals.save(2, "operator", definition(), ADMIN)


def test_stale_revision_does_not_overwrite_password_grants_or_audit(domain):
    principals, _ = domain; create(principals)
    before = deepcopy(principals.read())
    with pytest.raises(CollectionConflict):
        principals.save(0, "operator", definition(grants=[]), ADMIN)
    assert principals.read() == before


def test_cas_race_rejects_update(domain, monkeypatch):
    principals, _ = domain; create(principals)
    before = deepcopy(principals.read())
    def race(*args):
        raise ValueError("stale")
    monkeypatch.setattr(principals.store, "compare_and_put_setting", race)
    with pytest.raises(CollectionConflict):
        principals.save(1, "operator", definition(grants=[]), ADMIN)
    assert principals.read() == before


@pytest.mark.parametrize("actor", [None, {"role": "admin"}, Session("x", 9999999999, "gateway:test", "gateway"),
                                    Session("x", 9999999999, "collection:operator", "collection", principal_id="operator")])
def test_only_resolved_admin_can_provision_or_inspect_accounts(domain, actor):
    principals, _ = domain
    for call in (lambda: principals.list(actor), lambda: principals.save(0, "operator", definition(), actor, create=True),
                 lambda: principals.archive(0, "operator", actor)):
        with pytest.raises(HTTPException) as exc:
            call()
        assert exc.value.status_code == 403
    assert principals.store.setting(KEY) is None


@pytest.mark.parametrize("grant", [
    {**GRANT, "permission": "admin"}, {**GRANT, "kind": "targets"},
    {**GRANT, "ids": []}, {**GRANT, "ids": ["task-*"]}, {**GRANT, "ids": ["*", "task-a"]},
    {**GRANT, "ids": ["task-a", "task-a"]}, {**GRANT, "ids": ["../task-a"]},
    {**GRANT, "role": "admin"}, {**GRANT, "ids": [1]},
])
def test_unknown_permissions_bad_scopes_and_pattern_expansion_rejected(grant):
    with pytest.raises(ValidationError):
        Grant.model_validate(grant)


@pytest.mark.parametrize("patch", [{"password_confirmation": "Different1!"}, {"password_confirmation": None},
                                   {"enabled": "true"}, {"name": " "}, {"grants": [GRANT, GRANT]}, {"role": "admin"}])
def test_invalid_account_definition_rejected(patch):
    with pytest.raises(ValidationError):
        PrincipalDefinition.model_validate(definition(**patch))


def test_weak_password_and_passwordless_create_refused(domain):
    principals, _ = domain
    for body in (definition(password="weak", password_confirmation="weak"),
                 definition(password=None, password_confirmation=None)):
        with pytest.raises(ValueError):
            principals.save(0, "operator", body, ADMIN, create=True)
    assert principals.store.setting(KEY) is None


def test_explicit_wildcard_is_not_privilege_inheritance(domain):
    principals, auth = domain
    create(principals, grants=[{**GRANT, "ids": ["*"]}])
    _, actor = auth.login("collection:operator", PASSWORD, "local")
    assert principals.allows(actor, "task.execute", "tasks", "other-task")
    for permission, kind, identifier in [("task.execute", "tasks", "*"), ("target.ddl", "targets", "db"),
                                         ("read", "tasks", "other-task"), ("unknown", "tasks", "other-task")]:
        assert not principals.allows(actor, permission, kind, identifier)
    assert not principals.allows(replace(actor, username="collection:someone-else"), "task.execute", "tasks", "other-task")


def test_corrupt_grants_fail_closed_without_default_full_access(domain):
    principals, auth = domain; create(principals)
    _, actor = auth.login("collection:operator", PASSWORD, "local")
    state = principals.read(); state["accounts"]["operator"]["grants"] = [{"permission": "*"}]
    principals.store.put_setting(KEY, state)
    assert not principals.allows(actor, "task.execute", "tasks", "task-a")


def test_configured_collection_authority_is_opt_in_and_fail_closed(domain):
    principals, auth = domain; create(principals)
    token, _ = auth.login("collection:operator", PASSWORD, "local")
    assert JwtAuth(auth.store).get(token) is None
    def unavailable():
        raise RuntimeError("Synthetic database offline")
    assert JwtAuth(auth.store, collection_accounts=unavailable).get(token) is None
    with pytest.raises(HTTPException) as exc:
        JwtAuth(auth.store, collection_accounts=unavailable).login("collection:operator", PASSWORD, "local")
    assert exc.value.status_code == 401


def test_signed_claim_injection_cannot_upgrade_collection_to_admin(domain):
    principals, auth = domain; create(principals)
    token, _ = auth.login("collection:operator", PASSWORD, "local")
    claims = jwt.decode(token, options={"verify_signature": False})
    for patch in ({"role": "admin"}, {"principal_id": "other"}, {"app_id": "app"}, {"av": 900}):
        forged = jwt.encode(claims | patch, _protect(auth.store.read()["signing_key"], True), algorithm="HS256")
        assert auth.get(forged) is None


def test_password_reset_and_logout_revoke_collection_tokens(domain):
    principals, auth = domain; create(principals)
    token, _ = auth.login("collection:operator", PASSWORD, "local")
    auth.logout(token)
    assert auth.get(token) is None
    token, _ = auth.login("collection:operator", PASSWORD, "local")
    revision = auth.store.view()["revision"]
    auth.store.reset("admin", "NewAdminAa1!", "NewAdminAa1!", revision)
    assert auth.get(token) is None


def test_persisted_account_does_not_change_host_identity_or_module_configuration(domain):
    principals, auth = domain
    before = deepcopy(auth.store.read())
    principals.store.put_setting("collection-workspace-v1", {"schema": 1, "revision": 17, "tasks": {}})
    create(principals)
    assert auth.store.read() == before
    assert principals.store.setting("collection-workspace-v1")["revision"] == 17
    rebuilt = Principals(principals.store)
    assert rebuilt.account("collection:operator")["version"] == 1
    assert rebuilt.account("gateway:operator") is None


@pytest.mark.parametrize("permission", ["task.edit", "task.publish", "task.execute"])
def test_task_scope_cannot_launder_source_or_target_credentials(domain, permission):
    principals, auth = domain
    task_grant = {**GRANT, "permission": permission}
    create(principals, grants=[task_grant])
    _, actor = auth.login("collection:operator", PASSWORD, "local")
    task = {"name": "合成任务", "source": {"kind": "dingtalk.attendance", "application_ref": "app-a"},
            "execution": {"lifecycle": "finite", "invocation": "manual"},
            "sink": {"connection_ref": "target-a", "table": "DingDingAttendanceRecordTable"}}
    with pytest.raises(HTTPException):
        principals.require_task(actor, permission, "task-a", task)
    grants = [task_grant, {"permission": "source.use", "kind": "applications", "ids": ["app-a"]}]
    principals.save(1, "operator", definition(grants=grants, password=None, password_confirmation=None), ADMIN)
    with pytest.raises(HTTPException):
        principals.require_task(actor, permission, "task-a", task)
    grants.append({"permission": "target.use", "kind": "targets", "ids": ["target-a"]})
    principals.save(2, "operator", definition(grants=grants, password=None, password_confirmation=None), ADMIN)
    principals.require_task(actor, permission, "task-a", task)
    for changed in (task | {"source": {"kind": "dingtalk.attendance", "application_ref": "other-app"}},
                    task | {"sink": {"connection_ref": "other-target", "table": "DingDingAttendanceRecordTable"}}):
        with pytest.raises(HTTPException):
            principals.require_task(actor, permission, "task-a", changed)
    # Revocation must also stop the next background authorization decision.
    principals.save(3, "operator", definition(grants=[task_grant], password=None, password_confirmation=None), ADMIN)
    with pytest.raises(HTTPException):
        principals.require_task(actor, permission, "task-a", task)


def test_principal_login_name_fits_existing_shared_login_contract(domain):
    principals, _ = domain
    with pytest.raises(ValidationError):
        principals.save(0, "a" * 65, definition(), ADMIN, create=True)
    result = principals.save(0, "a" * 64, definition(), ADMIN, create=True)
    assert len(result["item"]["username"]) <= 80


@pytest.mark.parametrize("identifier", ["*", "", "../task-a", "task/a", " task-a", "a" * 81])
def test_invalid_object_never_authorized_even_for_owner(domain, identifier):
    principals, _ = domain
    assert not principals.allows(ADMIN, "task.execute", "tasks", identifier)


def test_opt_in_identity_cannot_enter_other_modules(client):
    # Enable only the identity resolver in this isolated app. Production runtime
    # intentionally does not register it until all route and schedule gates exist.
    principals = Principals(client.app.state.kingdee_service.store)
    create(principals)
    client.app.state.auth.collection_accounts = lambda: principals
    response = client.post("/v1/auth/login", json={"username": "collection:operator", "password": PASSWORD})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["role"] == "collection"
    assert "httponly" in response.headers["set-cookie"].lower()
    token = payload["access_token"]
    for path in ("/v1/workspace/settings", "/v1/integration/tasks", "/v1/workspace/ocr/status"):
        denied = client.get(path, headers={"Authorization": "Bearer " + token})
        assert denied.status_code == 403, (path, denied.text)
    assert client.get("/v1/attendance/collection-status", headers={"Authorization": "Bearer " + token}).status_code == 404
    assert client.get("/v1/collection/tasks", headers={"Authorization": "Bearer " + token}).json()["items"] == []
    gateway = client.get("/v1/gateway/status", headers={"Authorization": "Bearer " + token})
    assert gateway.status_code in {401, 403}, gateway.text
    assert client.get("/v1/workspace/session", headers={"Authorization": "Bearer " + token}).json()["role"] == "collection"
