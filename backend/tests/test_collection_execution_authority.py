"""Execution actor/revocation checks; real isolated stores, synthetic DingTalk."""
import json
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from threading import Event, Thread

import pytest

from jev_workspace.collection.execution_authority import (
    AuthorizedCancellation,
    CollectionAuthorizationError,
    actor_binding,
    resolve_binding,
)
from jev_workspace.collection.principals import Principals
from jev_workspace.collection.resources import Resources
from jev_workspace.collection.service import CollectionService
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.releases.data_compatibility import (
    collection_capabilities,
    required_capabilities,
)
from jev_workspace.security import Session

ADMIN = Session("unused", time.time() + 1800, "admin", "admin")
PASSWORD = "SyntheticExecuteAa1!"


class Source:
    app_key = "synthetic"
    def __init__(self):
        self.calls = 0
        self.on_read = lambda: None
    def fetch_attendance(self, *args):
        self.calls += 1; self.on_read()
        return [{"payload": {"userId": "u1", "recordId": 17, "workDate": 1796054400000, "userCheckTime": 1796083200000}}]


@pytest.fixture
def domain(tmp_path, monkeypatch):
    store = KingdeeStore(tmp_path / "sqlite.db")
    resources = Resources(store)
    resources.save_resource(0, "applications", "app", {"name": "app", "app_key": "synthetic", "app_secret": "synthetic"})
    resources.save_resource(1, "targets", "target", {"name": "target", "engine": "sqlite"})
    definition = {"name": "Synthetic", "source": {"kind": "dingtalk.attendance", "application_ref": "app", "people_scope": "selected", "user_ids": ["u1"]},
                  "execution": {"lifecycle": "finite", "invocation": "schedule", "interval_seconds": 60},
                  "sink": {"connection_ref": "target", "table": "DingDingAttendanceRecordTable"}}
    task = resources.save(2, definition)["item"]["id"]
    source = Source()
    monkeypatch.setattr(Resources, "application_client", lambda *a, **k: source)
    sink = resources.target_store(tmp_path, "target"); sink.initialize()
    service = CollectionService(store, tmp_path)
    service.publish(3, task)
    principals = Principals(store)
    rights = [{"permission": p, "kind": "tasks", "ids": [task]} for p in ("task.execute", "task.publish")]
    rights += [{"permission": "source.use", "kind": "applications", "ids": ["app"]}, {"permission": "target.use", "kind": "targets", "ids": ["target"]}]
    principals.save(0, "operator", {"name": "operator", "enabled": True, "grants": rights,
                    "password": PASSWORD, "password_confirmation": PASSWORD}, ADMIN, create=True)
    actor = Session("unused", time.time() + 1800, "collection:operator", "collection", principal_id="operator")
    monkeypatch.setattr(service, "_ensure_scheduler", lambda: None)
    yield service, resources, principals, task, actor, source, sink
    service.close(); store.close()


def revoke(principals, *, enabled=True):
    principals.save(principals.read()["revision"], "operator", {"name": "operator", "enabled": enabled, "grants": []}, ADMIN)


def test_start_refuses_revoked_actor_before_source_preflight(domain, monkeypatch):
    service, _, principals, task, actor, source, _ = domain
    revoke(principals)
    monkeypatch.setattr(service, "_preflight", lambda *a, **k: pytest.fail("source opened before authorization"))
    with pytest.raises(CollectionAuthorizationError):
        service.start(task, 1, actor=actor)
    assert service.runs() == [] and source.calls == 0


def test_permission_revoked_during_preflight_cannot_enqueue(domain, monkeypatch):
    service, _, principals, task, actor, source, _ = domain
    original = service._preflight
    def preflight(*args, **kwargs):
        result = original(*args, **kwargs); revoke(principals); return result
    monkeypatch.setattr(service, "_preflight", preflight)
    with pytest.raises(CollectionAuthorizationError):
        service.start(task, 1, actor=actor)
    assert not service.runs() and not service._jobs and source.calls == 0


def test_revocation_during_source_read_stops_before_target_commit(domain):
    service, _, principals, task, actor, source, sink = domain
    source.on_read = lambda: revoke(principals)
    service.start(task, 1, actor=actor)
    service._pool.shutdown(wait=True)
    run = service.runs()[0]
    assert run["status"] == "cancelled" and run["error_code"] == "collection_permission_revoked"
    assert run["actor"] == {"role": "collection", "username": "collection:operator", "principal_id": "operator"}
    assert sink.status()["rows"] == 0 and source.calls == 1
    assert PASSWORD not in str(run) and "unused" not in str(run)


def test_authorization_change_after_commit_preserves_completed_write(domain, monkeypatch):
    service, _, principals, task, actor, _, sink = domain
    original = type(sink).write_records
    def committed_then_revoke(self, *args):
        result = original(self, *args); revoke(principals); return result
    monkeypatch.setattr(type(sink), "write_records", committed_then_revoke)
    service.start(task, 1, actor=actor); service._pool.shutdown(wait=True)
    assert service.runs()[0]["status"] == "completed"
    assert sink.status()["rows"] == 1


def test_publish_checks_authority_again_after_preflight(domain, monkeypatch):
    service, resources, principals, task, actor, _, _ = domain
    definition = resources.read()["tasks"][task]["draft"] | {"name": "new revision"}
    resources.save(4, definition, task)
    original = service._preflight
    def preflight(*args, **kwargs):
        result = original(*args, **kwargs); revoke(principals); return result
    monkeypatch.setattr(service, "_preflight", preflight)
    with pytest.raises(CollectionAuthorizationError):
        service.publish(5, task, actor=actor)
    assert len(resources.read()["tasks"][task]["releases"]) == 1


def test_schedule_stores_identity_not_jwt_and_rechecks_current_permissions(domain):
    service, resources, principals, task, actor, source, _ = domain
    service.set_schedule(4, task, 1, True, actor=actor)
    saved = resources.read()
    assert saved["tasks"][task]["schedule_principal"] == actor_binding(actor)
    assert "collection_object_authorization_v1" in collection_capabilities(json.dumps(saved))
    now = datetime.now(UTC)
    service.tick(now)
    revoke(principals)
    service.tick(now + timedelta(seconds=61))
    assert service.runs() == [] and source.calls == 0
    assert "授权已失效" in service.schedule_status()["errors"][task]
    # Restore task.execute only: stopping requires no source/target-use grants.
    principals.save(principals.read()["revision"], "operator", {"name": "operator", "enabled": True,
        "grants": [{"permission": "task.execute", "kind": "tasks", "ids": [task]}]}, ADMIN)
    service.set_schedule(saved["revision"], task, 1, False, actor=actor)
    assert not resources.read()["tasks"][task]["schedule_enabled"]


def test_schedule_binding_survives_service_restart_and_never_becomes_admin(domain):
    service, resources, principals, task, actor, source, _ = domain
    service.set_schedule(4, task, 1, True, actor=actor)
    service.close(); revoke(principals, enabled=False)
    resumed = CollectionService(service.store, service.root)
    try:
        now = datetime.now(UTC); resumed.tick(now); resumed.tick(now + timedelta(seconds=61))
        assert resumed.runs() == [] and source.calls == 0
        assert "授权已失效" in resumed.schedule_status()["errors"][task]
        assert resources.read()["tasks"][task]["schedule_principal"]["role"] == "collection"
    finally:
        resumed.close()


@pytest.mark.parametrize("binding", [{}, {"role": "unknown", "username": "x"},
    {"role": "collection", "username": "collection:x", "principal_id": "other"},
    {"role": "collection", "username": "collection:x", "principal_id": "x", "permissions": ["*"]}])
def test_invalid_persisted_subject_never_falls_back_to_administrator(binding):
    with pytest.raises(CollectionAuthorizationError):
        resolve_binding(binding)


def test_revocation_wait_is_bounded_and_preserves_manual_cancel():
    revoked, started = Event(), Event()
    def check():
        started.set()
        if revoked.is_set(): raise CollectionAuthorizationError()
    cancel = AuthorizedCancellation(check)
    results = []
    worker = Thread(target=lambda: results.append(cancel.wait(30)))
    worker.start()
    try:
        assert started.wait(2); revoked.set(); worker.join(2)
        assert not worker.is_alive() and results == [True] and cancel.revoked
    finally:
        cancel.set(); worker.join(2)
    normal = AuthorizedCancellation(lambda: None)
    assert not normal.wait(0)
    normal.set()
    assert normal.wait(0) and not normal.revoked


def test_authority_store_failure_cancels_instead_of_granting():
    def unavailable(): raise RuntimeError("Synthetic offline authority")
    cancel = AuthorizedCancellation(unavailable)
    assert cancel.is_set() and cancel.revoked


def test_principal_metadata_requires_compatible_managed_rollback(domain):
    service, _, _, _, _, _, _ = domain
    assert "collection_object_authorization_v1" in required_capabilities(service.root, {})


def test_database_revocation_before_next_commit_retains_prior_checkpoint(tmp_path):
    from test_collection_database_job import Reader, definition

    from jev_workspace.collection.database_job import ProgressStore, collect_database
    from jev_workspace.collection.dingtalk import CollectionCancelled
    from jev_workspace.collection.record_store import RecordStore
    from jev_workspace.db_drivers import sqlite_connect
    store = KingdeeStore(tmp_path / "sqlite.db")
    try:
        spec = definition(); sink = RecordStore(tmp_path, {}, spec.sink.table_schema); sink.initialize()
        reader = Reader(); revoked = Event()
        original = reader.read_page; calls = []
        def page(*args, **kwargs):
            rows = original(*args, **kwargs); calls.append(1)
            if len(calls) == 2: revoked.set()
            return rows
        reader.read_page = page
        def allowed():
            if revoked.is_set(): raise CollectionAuthorizationError()
        cancel = AuthorizedCancellation(allowed)
        progress = ProgressStore(store)
        with pytest.raises(CollectionCancelled):
            collect_database("task", spec, reader, sink, progress, cancel=cancel)
        assert cancel.revoked and len(calls) == 2
        with closing(sqlite_connect(tmp_path / "JEV_SC.db")) as db:
            assert db.execute('SELECT COUNT(*) FROM "FactsCopy"').fetchone()[0] == 2
        assert progress.public("task")["has_watermark"]
        from jev_workspace.collection.database_source import checkpoint_decode
        assert checkpoint_decode(progress.read("task")["after"]) == [100, 2]
    finally:
        store.close()


def test_null_schedule_principal_is_not_a_legacy_admin_schedule(domain):
    service, resources, _, task, actor, source, _ = domain
    service.set_schedule(4, task, 1, True, actor=actor)
    state = resources.read(); state["tasks"][task]["schedule_principal"] = None
    resources.store.put_setting("collection-workspace-v1", state)
    now = datetime.now(UTC); service.tick(now); service.tick(now + timedelta(seconds=61))
    assert not service.runs() and source.calls == 0
    assert "授权已失效" in service.schedule_status()["errors"][task]


def test_database_already_revoked_does_not_read_source_or_create_scan(tmp_path):
    from test_collection_database_job import definition

    from jev_workspace.collection.database_job import ProgressStore, collect_database
    from jev_workspace.collection.dingtalk import CollectionCancelled
    store = KingdeeStore(tmp_path / "sqlite.db")
    class Denied:
        def __getattr__(self, name):
            pytest.fail("revoked operation reached " + name)
    def revoked(): raise CollectionAuthorizationError()
    try:
        progress = ProgressStore(store)
        with pytest.raises(CollectionCancelled):
            collect_database("task", definition(), Denied(), Denied(), progress, cancel=AuthorizedCancellation(revoked))
        assert progress.read("task")["revision"] == 0
    finally:
        store.close()
