"""Local source double -> real isolated collection DB, never live DingTalk."""
from datetime import UTC, date, datetime
from threading import Event

import pytest

from jev_workspace.collection.contracts import DingTalkSource
from jev_workspace.collection.dingtalk import CollectionCancelled, collect, window
from jev_workspace.collection.repository import CollectionConflict
from jev_workspace.collection.resources import Resources
from jev_workspace.collection.service import RUNS_KEY, CollectionService
from jev_workspace.collection_store import CollectionStore
from jev_workspace.core.kingdee.storage import KingdeeStore


class Source:
    app_key = "synthetic-app"
    def fetch_people(self):
        return [{"ding_userid": "u1", "active": True}, {"ding_userid": "u2", "active": False}]

    def fetch_attendance(self, first, last, users):
        assert users == ["u1"]
        return [{"ding_userid": "u1", "payload": {"userId": "u1", "recordId": 123,
                "workDate": 1796054400000, "userCheckTime": 1796083200000}}]


def definition():
    return {"name": "隔离测试", "source": {"kind": "dingtalk.attendance", "application_ref": "app"},
            "sink": {"connection_ref": "local", "table": "DingDingAttendanceRecordTable"}}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    import jev_workspace.collection.catalog as catalog_module
    # Keep production gate closed until this runner and Web workflow are accepted.
    monkeypatch.setitem(catalog_module.CATALOG[0], "can_publish", True)
    store = KingdeeStore(tmp_path / "sqlite.db")
    resources = Resources(store)
    resources.save_resource(0, "applications", "app", {"name": "test", "app_key": Source.app_key, "app_secret": "TEST_SECRET"})
    resources.save_resource(1, "targets", "local", {"name": "local", "engine": "sqlite"})
    task = resources.save(2, definition())["item"]
    monkeypatch.setattr(Resources, "application_client", lambda *a, **k: Source())
    service = CollectionService(store, tmp_path)
    try:
        yield service, resources, task["id"], tmp_path
    finally:
        service.close()
        store.close()


def test_window_is_china_date_not_host_date():
    spec = DingTalkSource(application_ref="app")
    assert window(spec, datetime(2026, 12, 1, 17, tzinfo=UTC)) == (date(2026, 12, 1), date(2026, 12, 1))
    with pytest.raises(ValueError, match="时区"):
        window(spec, datetime(2026, 12, 1))


def test_publish_requires_initialized_target_then_run_exact_release(setup):
    service, resources, identifier, root = setup
    with pytest.raises(ValueError, match="未就绪"):
        service.publish(3, identifier)
    sink = resources.target_store(root, "local")
    sink.initialize()
    result = service.publish(3, identifier)
    assert len(result["item"]["releases"]) == 1
    assert not service.runs()  # publication never starts collection
    with pytest.raises(ValueError, match="引用"):
        resources.save_resource(4, "applications", "app", {"name": "changed", "app_key": "other", "app_secret": "x"})
    with pytest.raises(CollectionConflict, match="版本"):
        service.start(identifier, 2)
    draft = definition()
    draft["source"]["user_ids"] = ["wrong-draft-user"]
    draft["source"]["people_scope"] = "selected"
    resources.save(4, draft, identifier)
    service.start(identifier, 1)
    service._pool.shutdown(wait=True)
    run = service.runs()[0]
    assert run["status"] == "completed", run
    assert run["adapter"] == {"id": "dingtalk.attendance", "version": 1}
    assert run["result"]["people"] == 1
    assert sink.status()["rows"] == 1
    assert "TEST_SECRET" not in str(service.runs())
    assert not (root / "cache.db").exists()


def test_cancel_running_waits_and_writes_no_record(setup, monkeypatch):
    service, resources, identifier, root = setup
    resources.target_store(root, "local").initialize()
    service.publish(3, identifier)
    entered, finish = Event(), Event()
    class Blocking(Source):
        def fetch_people(self):
            entered.set()
            finish.wait(3)
            return super().fetch_people()
    monkeypatch.setattr(Resources, "application_client", lambda *a, **k: Blocking())
    try:
        run = service.start(identifier, 1)
        assert entered.wait(2)
        with pytest.raises(CollectionConflict, match="执行或排队"):
            service.start(identifier, 1)
        assert service.cancel(run["id"])["status"] == "cancelling"
    finally:
        finish.set()
    service._pool.shutdown(wait=True)
    assert service.runs()[0]["status"] == "cancelled"
    assert resources.target_store(root, "local").status()["rows"] == 0


def test_source_failure_is_sanitized_and_no_fallback(setup, monkeypatch):
    service, resources, identifier, root = setup
    resources.target_store(root, "local").initialize()
    service.publish(3, identifier)
    class Broken(Source):
        def fetch_people(self):
            raise RuntimeError("credential=DO_NOT_LOG")
    monkeypatch.setattr(Resources, "application_client", lambda *a, **k: Broken())
    service.start(identifier, 1)
    service._pool.shutdown(wait=True)
    assert service.runs()[0]["status"] == "failed"
    assert "DO_NOT_LOG" not in str(service.runs())
    assert not (root / "cache.db").exists()


def test_restart_marks_active_jobs_interrupted_without_replay(tmp_path):
    store = KingdeeStore(tmp_path / "sqlite.db")
    store.put_setting(RUNS_KEY, [{"id": "old", "task_id": "t", "version": 1, "status": "running"}])
    service = CollectionService(store, tmp_path)
    try:
        assert service.runs()[0]["status"] == "interrupted"
        assert not service._jobs
        assert not (tmp_path / "JEV_SC.db").exists()
    finally:
        service.close()
        store.close()


def test_cancelled_adapter_does_not_connect_or_create_database(tmp_path):
    cancel = Event()
    cancel.set()
    with pytest.raises(CollectionCancelled):
        collect(DingTalkSource(application_ref="app"), Source(), CollectionStore(tmp_path, {}), Source.app_key, cancel=cancel)
    assert not (tmp_path / "JEV_SC.db").exists()


def test_same_record_repeated_and_two_apps_do_not_collide(tmp_path):
    sink = CollectionStore(tmp_path, {})
    sink.initialize()
    spec = DingTalkSource(application_ref="app")
    for key in ("app1", "app1", "app2"):
        collect(spec, Source(), sink, key, cancel=Event())
    assert sink.status()["rows"] == 2


def test_auth_probe_does_not_fetch_data_or_return_token(setup, monkeypatch):
    _, resources, _, _ = setup
    class AuthOnly:
        def _get_access_token(self):
            return "SECRET_TOKEN"
    monkeypatch.setattr(Resources, "application_client", lambda *a, **k: AuthOnly())
    result = resources.test_application("app")
    assert result["authorized"] and not result["data_permissions_verified"]
    assert "SECRET_TOKEN" not in str(result)


def test_web_publish_and_manual_run_with_source_double(admin, monkeypatch):
    import time

    import jev_workspace.collection.catalog as catalog_module
    monkeypatch.setitem(catalog_module.CATALOG[0], "can_publish", True)
    monkeypatch.setattr(Resources, "application_client", lambda *a, **k: Source())
    assert admin.put("/v1/collection/applications/item?identifier=app", json={"expected_revision": 0,
        "definition": {"name": "fixture", "app_key": Source.app_key, "app_secret": "TEST_SECRET"}}).status_code == 200
    assert admin.put("/v1/collection/targets/item?identifier=local", json={"expected_revision": 1,
        "definition": {"name": "local", "engine": "sqlite"}}).status_code == 200
    created = admin.post("/v1/collection/tasks", json={"expected_revision": 2, "definition": definition()})
    assert created.status_code == 201, created.text
    identifier = created.json()["item"]["id"]
    assert admin.post("/v1/collection/targets/initialize?identifier=local", json={"expected_revision": 3, "confirm": True}).status_code == 200
    published = admin.post(f"/v1/collection/tasks/publish?identifier={identifier}", json={"expected_revision": 3})
    assert published.status_code == 200, published.text
    assert admin.get("/v1/collection/runs").json()["items"] == []
    started = admin.post(f"/v1/collection/tasks/run?identifier={identifier}", json={"version": 1})
    assert started.status_code == 202, started.text
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        run = admin.get("/v1/collection/runs").json()["items"][0]
        if run["status"] not in {"queued", "running"}:
            break
        time.sleep(0.01)
    assert run["status"] == "completed", run
    assert run["result"]["stored"] == 1
    assert "TEST_SECRET" not in str(run)


def test_schedule_is_explicit_no_publish_start_and_no_restart_backfill(setup, monkeypatch):
    from datetime import timedelta
    service, resources, identifier, root = setup
    task = definition()
    task["execution"] = {"lifecycle": "finite", "invocation": "schedule", "interval_seconds": 60}
    resources.save(3, task, identifier)
    resources.target_store(root, "local").initialize()
    service.publish(4, identifier)
    assert resources.read()["tasks"][identifier]["schedule_enabled"] is False
    assert service.runs() == []
    monkeypatch.setattr(service, "_ensure_scheduler", lambda: None)
    service.set_schedule(5, identifier, 1, True)
    now = datetime(2026, 12, 1, tzinfo=UTC)
    service.tick(now)
    service.tick(now + timedelta(seconds=59))
    assert service.runs() == []
    service.tick(now + timedelta(seconds=60))
    service._pool.shutdown(wait=True)
    assert service.runs()[0]["status"] == "completed"
    service.set_schedule(6, identifier, 1, False)
    service.tick(now + timedelta(days=1))
    assert len(service.runs()) == 1
    assert not service.schedule_status()["next_due"]


def test_new_release_disables_old_schedule_and_legacy_enabled_blocks_enable(setup, monkeypatch):
    from jev_workspace.module_settings import RECORD
    service, resources, identifier, root = setup
    task = definition()
    task["execution"] = {"lifecycle": "finite", "invocation": "schedule", "interval_seconds": 60}
    resources.save(3, task, identifier)
    resources.target_store(root, "local").initialize()
    service.publish(4, identifier)
    monkeypatch.setattr(service, "_ensure_scheduler", lambda: None)
    service.store.put_setting(RECORD, {"values": {"JEV_ATTENDANCE_SCHEDULER_ENABLED": "true"}})
    with pytest.raises(CollectionConflict, match="旧考勤计划"):
        service.set_schedule(5, identifier, 1, True)
    service.store.put_setting(RECORD, {"values": {"JEV_ATTENDANCE_SCHEDULER_ENABLED": "false"}})
    service.set_schedule(5, identifier, 1, True)
    task["name"] = "new draft"
    resources.save(6, task, identifier)
    assert resources.read()["tasks"][identifier]["schedule_enabled"] is True
    service.publish(7, identifier)
    assert resources.read()["tasks"][identifier]["schedule_enabled"] is False
    assert resources.read()["tasks"][identifier]["releases"][-1]["version"] == 2


def test_restarting_enabled_schedule_does_not_run_on_start(setup, monkeypatch):
    service, resources, identifier, root = setup
    task = definition()
    task["execution"] = {"lifecycle": "finite", "invocation": "schedule", "interval_seconds": 60}
    resources.save(3, task, identifier)
    resources.target_store(root, "local").initialize()
    service.publish(4, identifier)
    monkeypatch.setattr(CollectionService, "_ensure_scheduler", lambda self: None)
    service.set_schedule(5, identifier, 1, True)
    service.close()
    restarted = CollectionService(service.store, root)
    try:
        restarted.tick(datetime(2030, 1, 1, tzinfo=UTC))
        assert restarted.runs() == []
        assert identifier in restarted.schedule_status()["next_due"]
    finally:
        restarted.close()

def test_run_fixed_source_and_target_snapshot_after_rotation(setup,monkeypatch):
    from jev_workspace.collection.credentials import Rotation
    from jev_workspace.core.kingdee.source_reader import protect_secret
    service,resources,identifier,root=setup
    resources.target_store(root,'local').initialize()
    service.publish(3,identifier)
    service.rotate_credential('applications','app',Rotation(expected_revision=4,resource_revision=1,
        secret='SyntheticRotatedAa1!',secret_confirmation='SyntheticRotatedAa1!',reason='scheduled',confirm=True),'admin')
    states=[]
    def source(self,ref,*,state,cancel_event=None):
        states.append(state)
        assert protect_secret(state['applications'][ref]['protected_secret'],decrypt=True)=='SyntheticRotatedAa1!'
        return Source()
    original_target=Resources.target_store
    def target(self,path,ref,*,state):
        states.append(state)
        return original_target(self,path,ref,state=state)
    monkeypatch.setattr(Resources,'application_client',source)
    monkeypatch.setattr(Resources,'target_store',target)
    run=service.start(identifier,1)
    service._pool.shutdown(wait=True)
    assert len(states)==2 and states[0] is states[1]
    snapshot=run['resource_snapshot']
    assert snapshot['source']=={'kind':'applications','id':'app','resource_revision':2,'credential_revision':2}
    assert snapshot['target']=={'kind':'targets','id':'local','resource_revision':1,'credential_revision':0}
    assert snapshot['configuration_revision']==5
    assert service.runs()[0]['resource_snapshot']==snapshot
    assert service.runs()[0]['status']=='completed'
    assert 'SyntheticRotated' not in str(service.runs())
    assert len(resources.read()['tasks'][identifier]['releases'])==1


@pytest.mark.parametrize("stop_service", [False, True])
def test_real_adapter_cancel_stops_at_first_page_and_preserves_existing_rows(setup, monkeypatch, stop_service):
    from concurrent.futures import ThreadPoolExecutor

    from jev_workspace.core.integrations.dingtalk.basic import DingTalkBasicClient

    service, resources, identifier, root = setup
    sink = resources.target_store(root, "local")
    sink.initialize()
    collect(DingTalkSource(application_ref="app"), Source(), sink, Source.app_key, cancel=Event())
    draft = definition()
    draft["source"].update(people_scope="selected", user_ids=["u1"])
    resources.save(3, draft, identifier)
    entered, release, calls = Event(), Event(), []
    def transport(method, path, payload, timeout):
        calls.append(path)
        entered.set()
        assert release.wait(4)
        return {"recordresult": [{"userId": "u1", "recordId": 999}], "hasMore": True}
    def application(*args, **kwargs):
        return DingTalkBasicClient(app_key=Source.app_key, access_token="synthetic", transport=transport,
            qps_interval_seconds=0, cancel_event=kwargs.get("cancel_event"))
    monkeypatch.setattr(Resources, "application_client", application)
    service.publish(4, identifier)
    run = service.start(identifier, 1)
    try:
        assert entered.wait(2)
        if stop_service:
            cancel = service._jobs[run["id"]]["cancel"]
            with ThreadPoolExecutor(max_workers=1) as pool:
                closing = pool.submit(service.close)
                try:
                    assert cancel.wait(2)
                finally:
                    release.set()
                closing.result(timeout=3)
        else:
            assert service.cancel(run["id"])["status"] == "cancelling"
            release.set()
            service._pool.shutdown(wait=True)
    finally:
        release.set()
    saved = service.runs()[0]
    assert saved["status"] == "cancelled", saved
    assert "error_code" not in saved
    assert calls == ["/attendance/list"]
    assert sink.status()["rows"] == 1
    assert not (root / "cache.db").exists()


def test_cancel_after_successful_target_commit_remains_completed(setup, monkeypatch):
    service, resources, identifier, root = setup
    sink = resources.target_store(root, "local")
    sink.initialize()
    service.publish(3, identifier)
    entered, release = Event(), Event()
    class Controlled(Source):
        def fetch_people(self):
            entered.set()
            assert release.wait(4)
            return super().fetch_people()
    monkeypatch.setattr(Resources, "application_client", lambda *a, **k: Controlled())
    original_write = CollectionStore.write_records
    def commit_then_stop(self, *args, **kwargs):
        stored = original_write(self, *args, **kwargs)
        service.cancel(run["id"])
        return stored
    monkeypatch.setattr(CollectionStore, "write_records", commit_then_stop)
    run = service.start(identifier, 1)
    try:
        assert entered.wait(2)
    finally:
        release.set()
    service._pool.shutdown(wait=True)
    result = service.runs()[0]
    assert result["status"] == "completed", result
    assert result["message"] == ""
    assert result["result"]["stored"] == 1
    assert sink.status()["rows"] == 1


@pytest.mark.parametrize("reply,kind", [
    ({"errcode": 88, "sub_code": "60011", "errmsg": "SyntheticSecret 90018"}, "permission"),
    ({"errcode": 90018, "errmsg": "SyntheticSecret"}, "rate_limit"),
    ({"errcode": 90020, "errmsg": "SyntheticSecret"}, "quota"),
    ({"errcode": 42001, "errmsg": "SyntheticSecret"}, "token"),
    ({"recordresult": [{"userId": "u1", "recordId": 999}, "bad"]}, "protocol"),
    ({"recordresult": [], "hasMore": True}, "pagination"),
])
def test_failed_source_has_actionable_safe_summary_and_no_partial_write(setup, monkeypatch, reply, kind):
    from jev_workspace.core.integrations.dingtalk.basic import DingTalkBasicClient
    service, resources, identifier, root = setup
    sink = resources.target_store(root, "local")
    sink.initialize()
    collect(DingTalkSource(application_ref="app"), Source(), sink, Source.app_key, cancel=Event())
    draft = definition()
    draft["source"].update(people_scope="selected", user_ids=["u1"])
    resources.save(3, draft, identifier)
    calls = []
    def transport(method, path, payload, timeout):
        calls.append(path)
        return reply
    monkeypatch.setattr(Resources, "application_client", lambda *args, **kwargs: DingTalkBasicClient(
        app_key=Source.app_key, access_token="SyntheticSecret", transport=transport,
        qps_interval_seconds=0, backoff_base_seconds=0, backoff_max_seconds=0, max_retry=1,
        cancel_event=kwargs.get("cancel_event")))
    service.publish(4, identifier)
    service.start(identifier, 1)
    service._pool.shutdown(wait=True)
    run = service.runs()[0]
    assert run["status"] == "failed"
    assert run["error_code"] == "dingtalk_" + kind
    assert run["message"] and "SyntheticSecret" not in str(run)
    assert len(calls) == (2 if kind == "rate_limit" else 1)
    assert sink.status()["rows"] == 1
    assert not (root / "cache.db").exists()
    service.close()
    restarted = CollectionService(service.store, root)
    try:
        assert restarted.runs()[0] == run
        assert not restarted._jobs
    finally:
        restarted.close()


def test_daily_schedule_uses_published_config_and_skips_missed_slots(setup, monkeypatch):
    from datetime import timedelta
    service, resources, identifier, root = setup
    task = definition()
    task["execution"] = {"lifecycle":"finite", "invocation":"schedule", "daily_at":"02:00"}
    resources.save(3, task, identifier)
    resources.target_store(root, "local").initialize()
    service.publish(4, identifier)
    monkeypatch.setattr(service, "_ensure_scheduler", lambda: None)
    service.set_schedule(5, identifier, 1, True)
    # Further draft edits do not change the already published daily slot.
    task["execution"]["daily_at"] = "03:00"
    resources.save(6, task, identifier)
    now = datetime(2026,12,2,17,59,tzinfo=UTC)
    service.tick(now)
    assert service.schedule_status()["next_due"][identifier] == "2026-12-02T18:00:00+00:00"
    assert service.runs() == []
    service.tick(now + timedelta(minutes=1))
    service._pool.shutdown(wait=True)
    assert service.runs()[0]["status"] == "completed"
    assert service.schedule_status()["next_due"][identifier] == "2026-12-03T18:00:00+00:00"
    calls=[]
    monkeypatch.setattr(service,"start",lambda *args,**kwargs:calls.append((args,kwargs)))
    service.tick(now+timedelta(days=5))
    service.tick(now+timedelta(days=5))
    assert len(calls)==1
    assert service.schedule_status()["next_due"][identifier] == "2026-12-07T18:00:00+00:00"
