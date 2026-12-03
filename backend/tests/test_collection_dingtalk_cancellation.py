"""Cancellation on real adapter paths with synthetic transport; no live DingTalk."""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event

import pytest

from jev_workspace.collection.resources import Resources
from jev_workspace.core.integrations.dingtalk.basic import (
    DingTalkBasicClient,
    DingTalkCancelled,
)
from jev_workspace.core.kingdee.storage import KingdeeStore

DAY = date(2026, 12, 1)


def client(event=None, **kwargs):
    return DingTalkBasicClient(access_token="synthetic", qps_interval_seconds=0,
                              cancel_event=event, **kwargs)


@pytest.mark.parametrize("method", ["people", "attendance"])
def test_cancelled_before_first_request(method):
    cancel = Event()
    cancel.set()
    calls = []
    source = client(cancel, transport=lambda *args: calls.append(args))
    with pytest.raises(DingTalkCancelled):
        if method == "people":
            source.fetch_people()
        else:
            source.fetch_attendance(DAY, DAY, ["user"])
    assert calls == []


@pytest.mark.parametrize("phase", ["token", "department", "person_page", "attendance_page", "person_batch"])
def test_cancel_inflight_stops_before_next_page_or_request(phase):
    cancel, calls = Event(), []
    def transport(method, path, payload, timeout):
        calls.append(path)
        if path == "/gettoken":
            if phase == "token":
                cancel.set()
            return {"access_token": "synthetic", "expires_in": 7200}
        if path == "/topapi/v2/department/get":
            if phase == "department":
                cancel.set()
            return {"result": {"name": "test"}}
        if path == "/topapi/v2/department/listsub":
            return {"result": []}
        if path == "/topapi/v2/user/list":
            cancel.set()
            return {"result": {"list": [{"userid": "user"}], "has_more": True, "next_cursor": 50}}
        assert path == "/attendance/list"
        cancel.set()
        return {"recordresult": [], "hasMore": phase == "attendance_page"}
    source = DingTalkBasicClient(app_key="synthetic", app_secret="synthetic",
        transport=transport, cancel_event=cancel, qps_interval_seconds=0)
    with pytest.raises(DingTalkCancelled):
        if phase in {"department", "person_page"}:
            source.fetch_people()
        else:
            source.fetch_attendance(DAY, DAY, [f"user{i}" for i in range(51)])
    expected = {
        "token": ["/gettoken"],
        "department": ["/gettoken", "/topapi/v2/department/get"],
        "person_page": ["/gettoken", "/topapi/v2/department/get", "/topapi/v2/department/listsub", "/topapi/v2/user/list"],
        "attendance_page": ["/gettoken", "/attendance/list"],
        "person_batch": ["/gettoken", "/attendance/list"],
    }
    assert calls == expected[phase]


@pytest.mark.parametrize("waiting", ["qps", "backoff"])
def test_cancel_interrupts_wait_without_another_request(waiting):
    class ObservedEvent(Event):
        def wait(self, timeout=None):
            entered.set()
            return super().wait(timeout)
    entered, cancel, calls = Event(), ObservedEvent(), []
    def transport(*args):
        calls.append(args[1])
        return {"errcode": 90018, "errmsg": "rate limit"}
    source = client(cancel, transport=transport, backoff_base_seconds=60, max_retry=5)
    if waiting == "qps":
        source.qps_interval_seconds = 60
        source._last_request_at = time.monotonic()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(source.fetch_attendance, DAY, DAY, ["user"])
        try:
            assert entered.wait(3)
        finally:
            cancel.set()
        with pytest.raises(DingTalkCancelled):
            future.result(timeout=2)
    assert len(calls) == (1 if waiting == "backoff" else 0)


def test_no_event_keeps_legacy_pagination():
    calls = []
    def transport(method, path, payload, timeout):
        calls.append(payload["offset"])
        return {"recordresult": [{"userId": "user", "recordId": len(calls)}], "hasMore": len(calls) == 1}
    records = client(transport=transport).fetch_attendance(DAY, DAY, ["user"])
    assert calls == [0, 50]
    assert [r["source_record_id"] for r in records] == ["1", "2"]


def test_resources_passes_run_event_without_persisting_it(tmp_path):
    store = KingdeeStore(tmp_path / "sqlite.db")
    try:
        resources = Resources(store)
        resources.save_resource(0, "applications", "app", {"name": "test", "app_key": "test", "app_secret": "test"})
        before = resources.read()
        cancel = Event()
        cancel.set()
        source = resources.application_client("app", cancel_event=cancel, transport=lambda *a: pytest.fail("network"))
        with pytest.raises(DingTalkCancelled):
            source.fetch_people()
        assert resources.read() == before
    finally:
        store.close()


def test_cancel_during_failed_request_is_not_reported_as_api_failure():
    from jev_workspace.core.integrations.dingtalk.basic import DingTalkApiError
    cancel, calls = Event(), []
    def transport(*args):
        calls.append(args[1])
        cancel.set()
        raise DingTalkApiError("synthetic network failure")
    with pytest.raises(DingTalkCancelled):
        client(cancel, transport=transport).fetch_attendance(DAY, DAY, ["user"])
    assert calls == ["/attendance/list"]
