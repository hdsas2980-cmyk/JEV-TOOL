"""Fixed protocol, synthetic transport, no credentials or live platform traffic."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier, Event

import pytest

from jev_workspace.core.integrations.dingtalk.basic import (
    DingTalkBasicClient,
    DingTalkCancelled,
)
from jev_workspace.core.integrations.dingtalk.errors import (
    DingTalkApiError,
    response_error,
)

DAY = date(2026, 12, 1)
PAGE = {"recordresult": [{"recordId": 1, "userId": "u"}], "hasMore": False}


def client(transport, **kwargs):
    return DingTalkBasicClient(app_key="SyntheticApp", app_secret="SyntheticSecret", transport=transport,
        qps_interval_seconds=0, backoff_base_seconds=0, backoff_max_seconds=0, **kwargs)


@pytest.mark.parametrize("failure", [
    {"errcode": 40001}, {"errcode": "40014"}, {"errcode": 42001},
    {"errcode": 88, "sub_code": "42001"}, {"errcode": 88, "subCode": 40014},
])
def test_invalid_token_refreshes_once_and_replays_identical_read(failure):
    calls, tokens = [], []
    def transport(method, path, payload, timeout):
        calls.append((path, payload.copy()))
        if path == "/gettoken":
            token = "first" if not tokens else "second"
            tokens.append(token)
            return {"errcode": 0, "access_token": token, "expires_in": 7200}
        return failure if payload["__query__"]["access_token"] == "first" else PAGE
    records = client(transport).fetch_attendance(DAY, DAY, ["u"])
    assert len(records) == 1 and tokens == ["first", "second"]
    assert [x[0] for x in calls] == ["/gettoken", "/attendance/list", "/gettoken", "/attendance/list"]
    assert {k: v for k, v in calls[1][1].items() if k != "__query__"} == {k: v for k, v in calls[3][1].items() if k != "__query__"}


def test_second_token_failure_stops_and_does_not_enter_backoff():
    calls = []
    def transport(method, path, payload, timeout):
        calls.append(path)
        return {"access_token": str(len(calls)), "expires_in": 7200} if path == "/gettoken" else {"errcode": 42001}
    with pytest.raises(DingTalkApiError) as error:
        client(transport, max_retry=10).fetch_attendance(DAY, DAY, ["u"])
    assert error.value.kind == "token"
    assert calls.count("/gettoken") == calls.count("/attendance/list") == 2


def test_direct_token_never_uses_app_secret_to_refresh():
    calls = []
    def transport(method, path, payload, timeout):
        calls.append(path)
        return {"errcode": 42001}
    with pytest.raises(DingTalkApiError):
        client(transport, access_token="explicit-test-token").fetch_attendance(DAY, DAY, ["u"])
    assert calls == ["/attendance/list"]


@pytest.mark.parametrize("path,refresh", [("/unknown/write", True), ("/attendance/list", False)])
def test_only_known_reads_may_refresh_and_preview_can_disable_it(path, refresh):
    calls = []
    def transport(method, url, payload, timeout):
        calls.append(url)
        return {"access_token": "first"} if url == "/gettoken" else {"errcode": 42001}
    with pytest.raises(DingTalkApiError):
        client(transport)._call("POST", path, {}, refresh_invalid_token=refresh)
    assert calls == ["/gettoken", path]


def test_cached_token_refreshes_before_expiration(monkeypatch):
    import jev_workspace.core.integrations.dingtalk.basic as module
    clock, calls = [1000], []
    monkeypatch.setattr(module.time, "time", lambda: clock[0])
    def transport(*args):
        calls.append(args[1])
        return {"access_token": str(len(calls)), "expires_in": 120}
    source = client(transport)
    assert source._get_access_token() == "1"
    clock[0] = 1059
    assert source._get_access_token() == "1"
    clock[0] = 1060
    assert source._get_access_token() == "2"
    assert calls == ["/gettoken", "/gettoken"]


def test_concurrent_invalid_tokens_do_not_invalidate_fresh_token():
    calls, barrier = [], Barrier(2)
    def transport(method, path, payload, timeout):
        calls.append(path)
        if path == "/gettoken":
            return {"access_token": "first" if calls.count(path) == 1 else "second"}
        return {"errcode": 42001} if payload["__query__"]["access_token"] == "first" else PAGE
    source = client(transport)
    original = source._get_access_token
    def get():
        token = original()
        if token == "first":
            barrier.wait(timeout=3)
        return token
    source._get_access_token = get
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(source.fetch_attendance, DAY, DAY, ["u"]) for _ in range(2)]
        assert all(len(job.result(timeout=4)) == 1 for job in jobs)
    assert calls.count("/gettoken") == 2


@pytest.mark.parametrize("failure,kind", [
    ({"errcode": 88, "sub_code": 60011}, "permission"),
    ({"errcode": 60011}, "permission"), ({"errcode": 88}, "auth"),
    ({"errcode": 90020}, "quota"), ({"errcode": 123456}, "api"),
    ({"errcode": True}, "protocol"), ({"errcode": "private-code"}, "protocol"),
    ({"errcode": 88, "sub_code": "private-subcode"}, "auth"),
])
def test_nonretryable_errors_ignore_secret_or_rate_words_in_errmsg(failure, kind):
    calls = []
    def transport(*args):
        calls.append(args[1])
        return failure | {"errmsg": "SyntheticSecret 90018 limit busy 88 -1", "sub_msg": "private-user"}
    with pytest.raises(DingTalkApiError) as error:
        client(transport, access_token="synthetic").fetch_attendance(DAY, DAY, ["u"])
    assert error.value.kind == kind and len(calls) == 1
    assert "SyntheticSecret" not in str(error.value)
    assert "private" not in str(error.value.public())


@pytest.mark.parametrize("code", [45009, 90002, 90005, 90006, 90007, 90018])
def test_exact_rate_codes_retry_even_without_message_keywords(code):
    calls = []
    def transport(*args):
        calls.append(args[1])
        return {"errcode": code, "errmsg": "changed wording"} if len(calls) == 1 else PAGE
    assert len(client(transport, access_token="synthetic").fetch_attendance(DAY, DAY, ["u"])) == 1
    assert len(calls) == 2


@pytest.mark.parametrize("code,kind,limit", [(90018, "rate_limit", 2), (-1, "busy", 3)])
def test_retry_budget_is_finite(code, kind, limit):
    calls = []
    def transport(*args):
        calls.append(args[1])
        return {"errcode": code}
    with pytest.raises(DingTalkApiError) as error:
        client(transport, access_token="synthetic", max_retry=2 if code == 90018 else 10).fetch_attendance(DAY, DAY, ["u"])
    assert error.value.kind == kind and len(calls) == limit + 1


@pytest.mark.parametrize("body,kind", [
    ({"errcode": 40001, "errmsg": "SyntheticSecret"}, "credentials"),
    (None, "protocol"), ([], "protocol"), ({"access_token": 123}, "protocol"),
    ({"access_token": ""}, "protocol"), ({"access_token": "x", "expires_in": False}, "protocol"),
    ({"access_token": "x", "expires_in": 0}, "protocol"),
    ({"access_token": "x", "expires_in": "NaN"}, "protocol"),
])
def test_bad_token_response_does_not_dispatch_data_request(body, kind):
    calls = []
    def transport(*args):
        calls.append(args[1])
        return body
    with pytest.raises(DingTalkApiError) as error:
        client(transport).fetch_attendance(DAY, DAY, ["u"])
    assert error.value.kind == kind and calls == ["/gettoken"]
    assert "SyntheticSecret" not in str(error.value)


@pytest.mark.parametrize("page", [None, {}, False, 0, "", [None], [{"userId": "u"}, "bad"]])
def test_malformed_attendance_page_never_silently_drops_rows(page):
    with pytest.raises(DingTalkApiError) as error:
        client(lambda *a: {"recordresult": page}, access_token="synthetic").fetch_attendance(DAY, DAY, ["u"])
    assert error.value.kind == "protocol"


@pytest.mark.parametrize("response,kind", [
    ({}, "protocol"), ({"recordresult": [], "hasMore": "false"}, "protocol"),
    ({"recordresult": [], "hasMore": True}, "pagination"),
])
def test_missing_page_and_invalid_pagination_fail_closed(response, kind):
    with pytest.raises(DingTalkApiError) as error:
        client(lambda *a: response, access_token="synthetic").fetch_attendance(DAY, DAY, ["u"])
    assert error.value.kind == kind


@pytest.mark.parametrize("cursor", [None, True, "bad", -1, 0])
def test_personnel_cursor_missing_invalid_or_repeated_fails(cursor):
    with pytest.raises(DingTalkApiError) as error:
        client(lambda *a: {"result": {"list": [{"userid": "u"}], "has_more": True, "next_cursor": cursor}}, access_token="synthetic")._list_department_users("1")
    assert error.value.kind == "pagination"


def test_cancel_before_token_refresh_does_not_request_new_token():
    cancel, calls = Event(), []
    def transport(method, path, payload, timeout):
        calls.append(path)
        if path == "/gettoken":
            return {"access_token": "first"}
        cancel.set()
        return {"errcode": 42001}
    with pytest.raises(DingTalkCancelled):
        client(transport, cancel_event=cancel).fetch_attendance(DAY, DAY, ["u"])
    assert calls == ["/gettoken", "/attendance/list"]


def test_legacy_exception_text_cannot_leak_through_public_summary():
    error = DingTalkApiError("SyntheticSecret", code="secret-as-code", subcode=True)
    assert error.public() == {"error_code": "dingtalk_api", "message": response_error({"errcode": 999}).public()["message"], "provider_error": {"code": None, "subcode": None}}


@pytest.mark.parametrize("result", [None, [], {}, {"list": [None]}, {"list": [{"userid": ""}]}, {"list": [], "has_more": "false"}])
def test_malformed_personnel_never_silently_filters_people(result):
    with pytest.raises(DingTalkApiError) as error:
        client(lambda *a: {"result": result}, access_token="synthetic")._list_department_users("1")
    assert error.value.kind == "protocol"


@pytest.mark.parametrize("result", [None, {}, [None], [{}]])
def test_malformed_departments_are_not_silently_skipped(result):
    def transport(method, path, payload, timeout):
        return {"result": {"name": "Root"}} if path.endswith("/get") else {"result": result}
    with pytest.raises(DingTalkApiError) as error:
        client(transport, access_token="synthetic").fetch_people()
    assert error.value.kind == "protocol"


def test_successful_empty_window_is_distinct_from_malformed_response():
    assert client(lambda *a: {"recordResult": [], "hasMore": False}, access_token="synthetic").fetch_attendance(DAY, DAY, ["u"]) == []


@pytest.mark.parametrize("failure,kind", [("network", "network"), ("json", "protocol"), ("http", "http"), ("rate", "rate_limit")])
def test_transport_failures_are_sanitized(monkeypatch, failure, kind):
    import io
    from urllib.error import HTTPError, URLError

    import jev_workspace.core.integrations.dingtalk.basic as module
    def open_request(*args, **kwargs):
        if failure == "json":
            return io.BytesIO(b"SyntheticSecret is not JSON")
        if failure in {"http", "rate"}:
            raise HTTPError("https://invalid.example/?access_token=SyntheticSecret", 429 if failure == "rate" else 500, "SyntheticSecret", {}, None)
        raise URLError("SyntheticSecret")
    monkeypatch.setattr(module, "urlopen", open_request)
    source = DingTalkBasicClient(access_token="SyntheticSecret", qps_interval_seconds=0)
    with pytest.raises(DingTalkApiError) as error:
        source._request_json("POST", "/attendance/list", {}, 1)
    assert error.value.kind == kind
    assert "SyntheticSecret" not in str(error.value) + str(error.value.public())


def test_valid_large_personnel_cursor_is_not_restricted_to_error_code_width():
    seen = []
    def transport(method, path, payload, timeout):
        seen.append(payload["cursor"])
        return {"result": {"list": [{"userid": "u"}], "has_more": len(seen) == 1, "next_cursor": "1234567890123"}}
    people = client(transport, access_token="synthetic")._list_department_users("1")
    assert len(people) == 2
    assert seen == [0, 1234567890123]
