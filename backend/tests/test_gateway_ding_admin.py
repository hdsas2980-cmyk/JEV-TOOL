"""Real isolated gateway + core CAS; no provider traffic, including token requests."""
import io
import json
import secrets
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest
from test_gateway import credential
from test_gateway import gateway as gateway_fixture

from jev_workspace.collection import ding_admin, dingtalk_transport
from jev_workspace.collection import ding_admin_transport as api
from jev_workspace.collection.ding_admin_contracts import REQUESTS
from jev_workspace.collection.principals import KINDS, Grant, Principals
from jev_workspace.core.integrations.dingtalk.errors import DingTalkApiError
from jev_workspace.gateway.ding_admin import CATALOG
from jev_workspace.security import Session

gateway = gateway_fixture
URL = "/g/modules/dingtalk/"
APP = {"application_ref": "test-app"}
STATUS = {**APP, "request_id": "test-batch-000001"}
USER = {"row_id": "r1", "action": "user.update", "user_id": "u1", "changes": {"title": "新岗位"}}
DEPT = {"row_id": "r2", "action": "department.update", "department_id": "2", "changes": {"name": "新部门"}}
PREVIEW = {**STATUS, "rows": [USER, DEPT]}
PERMISSIONS = ("dingtalk.read", "dingtalk.write")


class Response(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {}


class Provider:
    def __init__(self):
        self.calls = []
        self.writes = []
        self.overrides = {}
        self.member = {"name": "原姓名", "userid": "u1", "dept_id_list": [2], "title": "原岗位", "active": False,
                       "mobile": "PRIVATE", "email": "PRIVATE", "extension": "PRIVATE"}

    def open(self, request, timeout):
        url = urlsplit(request.full_url)
        path = url.path
        data = json.loads(request.data) if request.data else {}
        assert url.scheme == "https" and 0 < timeout <= 8
        self.calls.append((path, data))
        if path == "/gettoken":
            return Response(json.dumps({"errcode": 0, "access_token": "stub-token"}).encode())
        if path == api.OAUTH:
            assert url.hostname == "api.dingtalk.com" and set(data) == {"appKey", "appSecret"}
            return Response(b'{"accessToken":"stub-v1"}')
        if path == api.DISMISSED:
            assert url.hostname == "api.dingtalk.com" and request.get_method() == "GET"
            assert request.get_header("X-acs-dingtalk-access-token") == "stub-v1"
            assert parse_qs(url.query) == {"nextToken": ["0"], "maxResults": ["50"]}
            return Response(b'{"userIdList":["u4"],"hasMore":false}')
        assert url.hostname == "oapi.dingtalk.com" and request.get_method() == "POST"
        assert parse_qs(url.query) == {"access_token": ["stub-token"]}
        if path in {api.USER_UPDATE, api.DEPARTMENT_UPDATE}:
            self.writes.append((path, data))
        if path in self.overrides:
            value = self.overrides[path]()
        elif path == api.USER:
            value = {"errcode": 0, "result": self.member}
        elif path == api.MEMBERS:
            value = {"errcode": 0, "result": {"list": [self.member], "has_more": True, "next_cursor": 50}}
        elif path == api.DEPARTMENT:
            value = {"errcode": 0, "result": {"dept_id": data["dept_id"], "name": "原部门", "parent_id": 1}}
        elif path == api.CHILDREN:
            value = {"errcode": 0, "result": [{"dept_id": 2, "parent_id": 1, "name": "原部门", "secret": "PRIVATE"}]}
        elif path == api.ON_JOB:
            value = {"errcode": 0, "success": True, "result": {"data_list": ["u3"], "next_cursor": 50}}
        else:
            assert path in {api.USER_UPDATE, api.DEPARTMENT_UPDATE}
            value = {"errcode": 0, "errmsg": "PRIVATE"}
        return Response(json.dumps(value).encode())


@pytest.fixture
def provider(gateway, monkeypatch):
    fake = Provider()
    monkeypatch.setattr(dingtalk_transport, "build_opener", lambda *_: fake)
    resources = gateway.app.state.collection_service.resources
    resources.save_resource(0, "applications", APP["application_ref"], {
        "name": "isolated", "app_key": secrets.token_hex(), "app_secret": secrets.token_hex(),
        "request_policy": {"qps_interval_seconds": 0.05}})
    return fake


def confirm(gateway, body=PREVIEW, **kwargs):
    response = gateway.post(URL + "batch/preview", json=body, **kwargs)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "previewed", response.text
    if "headers" in kwargs:
        assert "diffs" not in response.json()
    else:
        assert response.json()["diffs"][0] == {"row_id": "r1", "before": {"title": "原岗位"}, "after": {"title": "新岗位"}}
    return {**body, "preview_token": response.json()["preview_token"], "confirm": True}


def account(gateway, name, permissions):
    principals = Principals(gateway.app.state.collection_service.store)
    password = secrets.token_urlsafe(24) + "Aa1!"
    grants = [{"permission": p, "kind": "applications", "ids": ["test-app"]} for p in permissions]
    principals.save(principals.read()["revision"], name, {"name": name, "enabled": True, "password": password,
                    "password_confirmation": password, "grants": grants}, Session("", 0), create=True)
    token, _ = gateway.app.state.auth.login("collection:" + name, password, "test")
    return {"Authorization": "Bearer " + token}


def test_real_application_grants_and_independent_scopes(gateway, provider):
    for permission in PERMISSIONS:
        assert KINDS.get(permission) == {"applications"}
        Grant(permission=permission, kind="applications", ids=["test-app"])
    read = account(gateway, "reader", ["source.use", "dingtalk.read"])
    write = account(gateway, "writer", ["source.use", "dingtalk.write"])
    other = account(gateway, "other", ["source.use", "dingtalk.write"])
    assert gateway.post(URL + "organization", json=APP, headers=read).status_code == 200
    assert gateway.post(URL + "batch/preview", json=PREVIEW, headers=read).status_code == 403
    assert gateway.post(URL + "organization", json=APP, headers=write).status_code == 403
    assert gateway.post(URL + "organization", json={"application_ref": "other"}, headers=read).status_code == 403
    body = confirm(gateway, headers=write)
    assert gateway.post(URL + "batch/status", json=STATUS, headers=other).status_code == 404
    assert gateway.post(URL + "batch/confirm", json=body, headers=other).status_code == 409
    assert gateway.post(URL + "batch/confirm", json=body, headers=write).json()["status"] == "succeeded"
    assert len(provider.writes) == 2


def test_default_deny_and_catalog(gateway, provider):
    assert {i["path"] for i in CATALOG} == {URL + a for a in REQUESTS}
    assert len(CATALOG) == 10
    assert all(i["method"] == "POST" and i["module"] == "dingtalk" for i in CATALOG)
    legacy = account(gateway, "legacy", ["source.use", "read", "source.manage"])
    sql = {"Authorization": "Bearer " + credential(gateway)["credential"]}
    for headers in (legacy, sql):
        assert gateway.post(URL + "organization", json=APP, headers=headers).status_code == 403
        assert gateway.post(URL + "batch/preview", json=PREVIEW, headers=headers).status_code == 403
    assert not provider.calls


def test_fixed_routes_and_strict_json(gateway, provider):
    path = URL + "organization"
    assert gateway.get(path).status_code == 405
    assert gateway.post(path, data=APP).status_code == 415
    assert gateway.post(path, json=APP, params=APP).status_code == 422
    assert gateway.post(path, json={**APP, "url": "denied"}).status_code == 422
    assert gateway.post(path, json=APP, headers={"Authorization": ""}).status_code == 401
    assert gateway.post(URL + "users/delete", json=APP).status_code == 404
    assert gateway.post(URL + "batch/preview", content=b'{"rows":[{"name":"a","name":"b"}]}',
                        headers={"Content-Type": "application/json"}).status_code == 422
    assert not provider.calls


def test_minimal_pages_and_hr_evidence(gateway, provider):
    def read(action, **fields):
        response = gateway.post(URL + action, json={**APP, **fields})
        assert response.status_code == 200, response.text
        assert response.headers["Cache-Control"] == "no-store" and response.headers["X-JEV-Trace"]
        assert "PRIVATE" not in response.text and "stub-token" not in response.text
        return response.json()
    assert read("organization")["root"]["department_id"] == "1"
    assert read("departments/list", department_id="1")["items"][0]["department_id"] == "2"
    assert read("departments/get", department_id="2")["department"]["parent_id"] == "1"
    assert read("users/list", department_id="2")["next_cursor"] == 50
    item = read("users/get", user_id="u1")["user"]
    assert item["activated"] is False and item["employment_status"] == "unknown"
    assert read("employment/onjob")["items"] == [{"user_id": "u3"}]
    assert read("employment/dismissed") == {"items": [{"user_id": "u4"}], "evidence": "dismissed",
                                           "has_more": False, "next_cursor": None}
    assert not provider.writes


def test_bad_cursor_missing_user_and_no_hr_fallback(gateway, provider):
    provider.overrides[api.MEMBERS] = lambda: {"errcode": 0, "result": {"list": [provider.member], "has_more": True, "next_cursor": 0}}
    provider.overrides[api.ON_JOB] = provider.overrides[api.USER] = lambda: {"errcode": 60011, "errmsg": "PRIVATE"}
    for action, extra in [("users/list", {"department_id": "2"}), ("users/get", {"user_id": "u1"}), ("employment/onjob", {})]:
        response = gateway.post(URL + action, json={**APP, **extra})
        assert response.status_code == 502 and "PRIVATE" not in response.text and "dismissed" not in response.text
    assert not provider.writes


def test_invalid_rows_do_not_touch_provider(gateway, provider):
    for rows in ([], [USER, USER], [dict(USER, changes={"active": False})], [dict(USER, action="user.delete")],
                 [dict(USER, changes={"title": None})], [dict(USER, changes={})], [dict(DEPT, changes={"parent_id": 1})],
                 [dict(USER, changes={"mobile": "PRIVATE"})], [USER] * 21):
        response = gateway.post(URL + "batch/preview", json={**STATUS, "rows": rows})
        assert response.status_code == 422 and "PRIVATE" not in response.text
    assert not provider.calls


def test_bound_preview_once_and_minimal_durable_receipt(gateway, provider):
    body = confirm(gateway)
    assert not provider.writes
    path = URL + "batch/confirm"
    for patch, code in [({"confirm": 1}, 422), ({"confirm": False}, 422), ({"preview_token": "0" * 64}, 409),
                        ({"rows": [DEPT]}, 409), ({"request_id": "other-request-0001"}, 409)]:
        assert gateway.post(path, json={**body, **patch}).status_code == code
    assert not provider.writes
    result = gateway.post(path, json=body).json()
    assert result["status"] == "succeeded", result
    assert gateway.post(path, json=body).json() == gateway.post(URL + "batch/status", json=STATUS).json() == result
    assert provider.writes == [(api.USER_UPDATE, {"userid": "u1", "title": "新岗位"}),
                            (api.DEPARTMENT_UPDATE, {"dept_id": 2, "name": "新部门"})]
    records = gateway.app.state.collection_service.store.settings(ding_admin.PREFIX)
    assert len(records) == 1
    assert all(secret not in str(records) for secret in ("原姓名", "新岗位", "新部门", "PRIVATE", "stub-token", body["preview_token"]))


def test_blocked_preview_scope_and_failed_rows(gateway, provider):
    resources = gateway.app.state.collection_service.resources
    resources.save_resource(1, "applications", "test-app", {"name": "limited", "app_key": resources.read()["applications"]["test-app"]["app_key"],
                                                            "root_department_id": "3"})
    assert gateway.post(URL + "employment/dismissed", json=APP).status_code == 403
    assert gateway.post(URL + "users/get", json={**APP, "user_id": "u1"}).status_code == 403
    result = gateway.post(URL + "batch/preview", json=PREVIEW).json()
    assert result["status"] == "blocked" and "preview_token" not in result
    assert [r["status"] for r in result["rows"]] == ["failed", "failed"]
    assert not provider.writes


def test_drift_and_partial_failure(gateway, provider):
    body = confirm(gateway)
    provider.member["title"] = "他人已改"
    result = gateway.post(URL + "batch/confirm", json=body).json()
    assert result["status"] == "partial" and result["rows"][0]["code"] == "changed"
    assert [p for p, _ in provider.writes] == [api.DEPARTMENT_UPDATE]


@pytest.mark.parametrize("mode", ["timeout", "malformed", "busy", "rejected"])
def test_no_retry_unknown_outcomes(gateway, provider, mode):
    body = confirm(gateway)
    def fail():
        if mode == "timeout":
            raise TimeoutError("PRIVATE")
        if mode == "malformed":
            return {}
        return {"errcode": -1 if mode == "busy" else 40014, "errmsg": "PRIVATE"}
    provider.overrides[api.USER_UPDATE] = fail
    response = gateway.post(URL + "batch/confirm", json=body)
    result = response.json()
    assert result["status"] == ("failed" if mode == "rejected" else "uncertain"), result
    assert result["rows"][1]["status"] == "skipped" and "PRIVATE" not in response.text
    assert gateway.post(URL + "batch/confirm", json=body).json() == result
    assert len(provider.writes) == 1


def test_global_write_switch_and_app_drift(gateway, provider, monkeypatch):
    body = confirm(gateway)
    service = gateway.app.state.gateway_host.service()
    settings = service.settings
    monkeypatch.setattr(service, "settings", replace(settings, gateway_allow_writes=False))
    assert gateway.post(URL + "batch/confirm", json=body).status_code == 403
    monkeypatch.setattr(service, "settings", settings)
    resources = gateway.app.state.collection_service.resources
    resources.save_resource(1, "applications", "test-app", {"name": "changed", "app_key": secrets.token_hex(), "app_secret": secrets.token_hex()})
    assert gateway.post(URL + "batch/confirm", json=body).status_code == 409
    assert not provider.writes


def test_transport_never_expands_collection_allowlist():
    for path in [api.USER_UPDATE, api.DEPARTMENT_UPDATE, "/attendance/list", "/topapi/v2/user/delete", "https://example.invalid"]:
        with pytest.raises(DingTalkApiError):
            api.AdminTransport(api.Deadline(1))("POST", path, {}, 1)
        if path != "/attendance/list":
            with pytest.raises(DingTalkApiError):
                dingtalk_transport.CollectionTransport()("POST", path, {}, 1)


def test_expired_and_replaced_preview_cannot_write(gateway, provider, monkeypatch):
    original = confirm(gateway)
    from types import SimpleNamespace

    expired = confirm(gateway)
    assert gateway.post(URL + "batch/confirm", json=original).status_code == 409
    now = ding_admin.time.time()
    monkeypatch.setattr(ding_admin, "time", SimpleNamespace(time=lambda: now + ding_admin.TTL + 1))
    assert gateway.post(URL + "batch/confirm", json=expired).status_code == 409
    assert gateway.post(URL + "batch/status", json=STATUS).json()["status"] == "expired"
    assert not provider.writes


def test_revoked_session_between_preflight_and_dispatch(gateway, provider):
    headers = account(gateway, "delegate", ["source.use", "dingtalk.write"])
    body = confirm(gateway, headers=headers)

    def revoke():
        gateway.app.state.auth.logout(headers["Authorization"].split()[1])
        return {"errcode": 0, "result": provider.member}

    provider.overrides[api.USER] = revoke
    result = gateway.post(URL + "batch/confirm", json=body, headers=headers).json()
    assert [r["status"] for r in result["rows"]] == ["failed", "skipped"]
    assert gateway.post(URL + "batch/status", json=STATUS, headers=headers).status_code == 401
    assert not provider.writes


def test_concurrent_confirmation_during_send_and_durable_status(gateway, provider):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, release = Event(), Event()
    body = confirm(gateway)

    def wait_for_duplicate():
        started.set()
        assert release.wait(5)
        return {"errcode": 0}

    provider.overrides[api.USER_UPDATE] = wait_for_duplicate
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(gateway.post, URL + "batch/confirm", json=body)
        try:
            assert started.wait(5)
            duplicate = gateway.post(URL + "batch/confirm", json=body).json()
            assert duplicate["status"] == "running" and duplicate["rows"][0]["status"] == "uncertain"
            assert gateway.post(URL + "batch/status", json=STATUS).json() == duplicate
        finally:
            release.set()
        assert future.result().json()["status"] == "succeeded"
    assert len(provider.writes) == 2


def test_source_use_required_even_with_both_ding_grants(gateway, provider):
    headers = account(gateway, "no-source", list(PERMISSIONS))
    for action, values in [("organization", APP), ("batch/preview", PREVIEW), ("batch/status", STATUS)]:
        assert gateway.post(URL + action, json=values, headers=headers).status_code == 403
    assert not provider.calls


def directory_tree(provider, parents):
    def department():
        dept = provider.calls[-1][1]["dept_id"]
        if dept not in parents:
            return {"errcode": 60011}
        return {"errcode": 0, "result": {"dept_id": dept, "parent_id": parents[dept], "name": f"部门{dept}"}}

    provider.overrides[api.DEPARTMENT] = department


def membership(*ids, uid="u1"):
    return {**USER, "row_id": uid, "user_id": uid, "changes": {"department_ids": list(ids)}}


def move(dept, parent):
    return {**DEPT, "row_id": f"d{dept}", "department_id": dept, "changes": {"parent_id": parent}}


def preview_structure(gateway, rows, **kwargs):
    body = {**STATUS, "rows": rows}
    response = gateway.post(URL + "batch/preview", json=body, **kwargs)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "previewed", data
    return data["diffs"], {**body, "preview_token": data["preview_token"], "confirm": True}


def test_multiple_members_with_retained_departments_and_complete_replacement(gateway, provider):
    directory_tree(provider, {1: 0, 2: 1, 3: 1, 4: 3, 5: 1})
    headers = account(gateway, "mover", ["source.use", *PERMISSIONS])

    def member():
        uid = provider.calls[-1][1]["userid"]
        ids = [2, 3] if uid == "u1" else "[2,5]"
        return {"errcode": 0, "result": dict(provider.member, userid=uid, dept_id_list=ids)}

    provider.overrides[api.USER] = member
    diffs, body = preview_structure(gateway, [membership("4", "3"), membership("3", "5", uid="u2")], headers=headers)
    change = diffs[0]["department_change"]
    assert change["mode"] == "replace_all" and "兼职" in change["warning"]
    assert change["removed"] == ["2"] and change["added"] == ["4"] and change["retained"] == ["3"]
    assert diffs[0]["before"] == {"department_ids": ["2", "3"]}
    assert diffs[0]["after"] == {"department_ids": ["4", "3"]}
    assert diffs[0]["department_names"] == {"2": "部门2", "3": "部门3", "4": "部门4"}
    assert diffs[1]["department_change"]["retained"] == ["5"]
    assert not provider.writes
    edited = dict(body, rows=[membership("4"), body["rows"][1]])
    assert gateway.post(URL + "batch/confirm", json=edited, headers=headers).status_code == 409
    assert gateway.post(URL + "batch/confirm", json=body, headers=headers).json()["status"] == "succeeded"
    assert provider.writes == [(api.USER_UPDATE, {"userid": "u1", "dept_id_list": "4,3"}),
                               (api.USER_UPDATE, {"userid": "u2", "dept_id_list": "3,5"})]
    saved = str(gateway.app.state.collection_service.store.settings(ding_admin.PREFIX))
    assert "部门3" not in saved and "department_change" not in saved


def test_parent_move_rechecks_both_chains_and_sends_integer(gateway, provider):
    directory_tree(provider, {1: 0, 2: 1, 3: 1, 4: 3})
    diffs, body = preview_structure(gateway, [move("2", "4")])
    assert diffs[0]["before"] == {"parent_id": "1"} and diffs[0]["after"] == {"parent_id": "4"}
    assert diffs[0]["department_change"]["mode"] == "move_subtree"
    assert not provider.writes
    result = gateway.post(URL + "batch/confirm", json=body).json()
    assert result["status"] == "succeeded"
    assert provider.writes == [(api.DEPARTMENT_UPDATE, {"dept_id": 2, "parent_id": 4})]
    assert [d["dept_id"] for p, d in provider.calls if p == api.DEPARTMENT] == [2, 1, 4, 3] * 2


def test_no_implicit_membership_clear_or_duplicate_ids(gateway, provider):
    for ids in [[], None, ["3", "3"], ["0"], ["03"], [3], "2,3", [str(i) for i in range(1, 102)]]:
        row = {**USER, "changes": {"department_ids": ids, "name": "无效"}}
        assert gateway.post(URL + "batch/preview", json={**STATUS, "rows": [row]}).status_code == 422
    assert not provider.calls


def test_structural_changes_need_both_permissions(gateway, provider):
    headers = account(gateway, "writer", ["source.use", "dingtalk.write"])
    for row in [membership("3"), move("2", "3")]:
        assert gateway.post(URL + "batch/preview", json={**STATUS, "rows": [row]}, headers=headers).status_code == 403
    assert not provider.calls


@pytest.mark.parametrize("rows", [
    [move("1", "2")], [move("2", "2")], [move("2", "4")], [move("2", "8")],
    [move("2", "5"), move("5", "2")], [move("2", "6"), move("5", "4")],
    [move("2", "5"), membership("4")], [membership("9")],
])
def test_cycle_missing_and_cross_row_dependencies_block_preview(gateway, provider, rows):
    directory_tree(provider, {1: 0, 2: 1, 3: 2, 4: 3, 5: 1, 6: 5, 7: 8, 8: 7})
    result = gateway.post(URL + "batch/preview", json={**STATUS, "rows": rows}).json()
    assert result["status"] == "blocked" and "preview_token" not in result
    assert not provider.writes


@pytest.mark.parametrize(("old", "row"), [([2, 8], membership("3")), ([2], membership("3", "8")),
                                       ([2], move("8", "3")), ([2], move("3", "8")), ([2], move("7", "3"))])
def test_scoped_tree_denies_old_and_new_outside_root(gateway, provider, old, row):
    resources = gateway.app.state.collection_service.resources
    resources.save_resource(1, "applications", "test-app", {"name": "subtree", "root_department_id": "7",
                            "app_key": resources.read()["applications"]["test-app"]["app_key"]})
    directory_tree(provider, {1: 0, 2: 7, 3: 7, 7: 1, 8: 1})
    provider.member["dept_id_list"] = old
    result = gateway.post(URL + "batch/preview", json={**STATUS, "rows": [row]}).json()
    assert result["status"] == "blocked" and result["rows"][0]["code"] == "forbidden"
    assert not provider.writes


@pytest.mark.parametrize("change", ["new_cycle", "ancestor", "member"])
def test_scope_or_membership_drift_never_writes(gateway, provider, change):
    tree = {1: 0, 2: 1, 3: 1, 4: 3, 5: 1}
    directory_tree(provider, tree)
    _, body = preview_structure(gateway, [move("2", "4") if change == "new_cycle" else membership("4")])
    if change == "member":
        provider.member["dept_id_list"] = [2, 5]
    else:
        tree[3] = 2 if change == "new_cycle" else 5
    result = gateway.post(URL + "batch/confirm", json=body).json()
    assert result["status"] == "failed" and result["rows"][0]["code"] in {"changed", "unsafe_hierarchy"}
    assert not provider.writes


def test_catalog_documents_both_structural_changes_and_real_write_risk():
    catalog = {i["id"]: i for i in CATALOG}
    for action in ["preview", "confirm"]:
        entry = catalog["dingtalk.batch." + action]
        body = entry["example"]["json"].copy()
        assert "兼职" in entry["body"]["rows"] and "完整集合替换" in entry["body"]["rows"]
        assert "dingtalk.read" in entry["authorization"]
        if action == "confirm":
            assert "实际写入" in entry["retry"] and "batch/status" in entry["retry"]
            body["preview_token"] = "0" * 64
        parsed = REQUESTS["batch/" + action].model_validate(body)
        assert parsed.rows[0].changes.department_ids == ["201", "202"] and parsed.rows[1].changes.parent_id == "302"
