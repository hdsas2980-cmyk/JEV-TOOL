"""Synthetic source responses only; never contacts DingTalk or writes records."""
import io
import json

import pytest

from jev_workspace.collection import dingtalk_preview as module
from jev_workspace.collection.activity import activity
from jev_workspace.collection.resources import Resources
from jev_workspace.collection_store import CollectionStore
from jev_workspace.core.kingdee.storage import KingdeeStore

BODY = {"expected_revision": 1, "application_ref": "office", "user_id": "synthetic-person-unique", "work_date": "2026-11-30", "confirm": True}
RAW = {"id": 2718281828, "userId": "synthetic-person-unique", "checkType": "OnDuty", "workDate": 1795996800000,
       "userCheckTime": 1796025600000, "private-token-as-key": {"secret": "sensitive-nested-value"}}


@pytest.fixture
def resources(tmp_path):
    store = KingdeeStore(tmp_path / "sqlite.db")
    resource = Resources(store)
    resource.save_resource(0, "applications", "office", {"name": "Test", "app_key": "private-app-key", "app_secret": "private-app-secret"})
    yield resource
    store.close()


@pytest.fixture
def source(monkeypatch):
    calls = []
    responses = {"/gettoken": {"access_token": "private-token", "expires_in": 7200},
                 "/attendance/list": {"errcode": 0, "recordresult": [RAW], "hasMore": True}}
    def transport(method, path, payload, timeout):
        calls.append((method, path, payload))
        value = responses[path]
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(module, "PreviewTransport", lambda: transport)
    return calls, responses


def run(resources, **values):
    return module.preview(resources, module.PreviewRequest(**(BODY | values)))


def test_bounded_read_masking_no_storage(resources, source, tmp_path, monkeypatch):
    before = resources.read()
    def forbidden(*args, **kwargs):
        raise AssertionError("preview touched sink")
    monkeypatch.setattr(CollectionStore, "write_records", forbidden)
    monkeypatch.setattr(Resources, "target_store", forbidden)
    result = run(resources)
    assert resources.read() == before
    assert not (tmp_path / "JEV_SC.db").exists()
    assert result["record_count"] == 1 and result["has_more"]
    assert result["persisted"] is False and result["target_verified"] is False
    text = json.dumps(result)
    for secret in ["private", "synthetic-person-unique", "sensitive-nested-value", "2718281828", "1796025600000"]:
        assert secret not in text
    assert result["samples"][0]["omitted_source_fields"] == 1
    assert "recordKey" in result["samples"][0]["target"]
    assert len(source[0]) == 2
    assert source[0][1][2]["limit"] == 5
    assert source[0][1][2]["offset"] == 0
    assert source[0][1][2]["userIdList"] == [BODY["user_id"]]


@pytest.mark.parametrize("change", [{"confirm": False}, {"expected_revision": 0}])
def test_requires_confirmation_and_current_revision(resources, source, change):
    with pytest.raises(ValueError):
        run(resources, **change)
    assert source[0] == []


@pytest.mark.parametrize("page", [None, {}, ["bad"], [{}], [RAW] * 6, [RAW | {"userId": "another-person"}]])
def test_rejects_invalid_or_oversized_records(resources, source, page):
    source[1]["/attendance/list"] = {"recordresult": page}
    with pytest.raises(ValueError, match="契约"):
        run(resources)


def test_empty_camelcase_page_reports_no_permissions_claim(resources, source):
    source[1]["/attendance/list"] = {"recordResult": [], "hasMore": False}
    result = run(resources)
    assert result["samples"] == [] and result["record_count"] == 0
    assert "不证明" in result["message"]


@pytest.mark.parametrize("path,stage", [("/gettoken", "授权验证失败"), ("/attendance/list", "考勤接口读取失败")])
def test_errors_are_stage_specific_and_redacted(resources, source, path, stage):
    source[1][path] = RuntimeError("private-token https://secret.example")
    with pytest.raises(ValueError, match=stage) as error:
        run(resources)
    assert "private-token" not in str(error.value)


def test_maintenance_blocks_read(resources, source):
    with activity.maintenance(), pytest.raises(ValueError):
        run(resources)
    assert not source[0]


def test_second_preview_is_rejected(resources, source):
    with module._preview_lock, pytest.raises(ValueError):
        run(resources)
    assert not source[0]


def test_revision_change_discards_result(resources, source, monkeypatch):
    original = resources.read
    count = 0
    def read():
        nonlocal count
        count += 1
        state = original()
        if count >= 3:
            state["revision"] += 1
        return state
    monkeypatch.setattr(resources, "read", read)
    with pytest.raises(ValueError, match="结果已丢弃"):
        run(resources)


def test_api_authenticated_csrf_and_no_configuration_write(admin, source):
    assert admin.put("/v1/collection/applications/item?identifier=office", json={"expected_revision": 0, "definition": {"name": "Test", "app_key": "key", "app_secret": "secret"}}).status_code == 200
    before = admin.get("/v1/collection/resources").json()
    result = admin.post("/v1/collection/preview/dingtalk", json=BODY)
    assert result.status_code == 200, result.text
    assert result.json()["persisted"] is False
    assert admin.get("/v1/collection/resources").json() == before
    assert admin.get("/v1/collection/tasks").json()["items"] == []
    assert admin.get("/v1/collection/runs").json()["items"] == []
    del admin.headers["X-JEV-CSRF"]
    assert admin.post("/v1/collection/preview/dingtalk", json=BODY).status_code == 403


def test_api_anonymous_denied(client, source):
    assert client.post("/v1/collection/preview/dingtalk", json=BODY).status_code == 401
    assert not source[0]


@pytest.mark.parametrize("values", [{"confirm": "true"}, {"user_id": "a b"}, {"user_id": "a,b"}, {"user_id": "a" * 129}, {"work_date": "2026-02-30"}, {"url": "http://127.0.0.1"}])
def test_invalid_request_rejected(values):
    with pytest.raises(ValueError):
        module.PreviewRequest(**(BODY | values))


def test_transport_size_request_origin_and_budget(monkeypatch):
    transport = module.PreviewTransport()
    seen = []
    class Response(io.BytesIO):
        pass
    class Opener:
        def open(self, req, timeout):
            seen.append((req.full_url, timeout))
            return Response(b'{"ok":true}')
    transport.opener = Opener()
    assert transport("GET", "/gettoken", {}, 15) == {"ok": True}
    assert seen[0][0].startswith("https://oapi.dingtalk.com/gettoken?")
    assert 0 < seen[0][1] <= 8
    transport("POST", "/attendance/list", {}, 15)
    with pytest.raises(ValueError, match="范围"):
        transport("POST", "/attendance/list", {}, 15)
    transport = module.PreviewTransport()
    transport.opener.open = lambda *a, **k: Response(b"x" * (module.MAX_BYTES + 1))
    with pytest.raises(ValueError, match="过大"):
        transport("GET", "/gettoken", {}, 15)
    transport = module.PreviewTransport()
    transport.deadline = 0
    with pytest.raises(ValueError, match="超时"):
        transport("GET", "/gettoken", {}, 15)
    with pytest.raises(ValueError, match="重定向"):
        module.NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.invalid")


def test_expired_preview_token_does_not_expand_two_request_budget(resources, source):
    source[1]["/attendance/list"] = {"errcode": 42001, "errmsg": "private-token"}
    with pytest.raises(ValueError, match="考勤接口读取失败"):
        run(resources)
    assert [request[1] for request in source[0]] == ["/gettoken", "/attendance/list"]
