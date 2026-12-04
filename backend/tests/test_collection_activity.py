"""Maintenance is atomic against queued, running, sync and configuration work."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event

import pytest

from jev_workspace.collection.activity import Activity, CollectionBusy, activity
from legacy_attendance_fixture import AttendanceService


def test_maintenance_excludes_work_and_releases_after_error():
    gate = Activity()
    with pytest.raises(RuntimeError), gate.maintenance():
        with pytest.raises(CollectionBusy):
            gate.reserve()
        with pytest.raises(CollectionBusy), gate.maintenance():
            pass
        raise RuntimeError("DDL failed")
    with gate.work(), pytest.raises(CollectionBusy), gate.maintenance():
        pass
    with gate.maintenance():
        pass


def test_queued_cancelled_and_failed_submissions_release_reservation():
    gate = Activity()
    started, stop = Event(), Event()
    def blocking():
        started.set()
        stop.wait(5)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = gate.submit(pool, blocking)
        assert started.wait(2)
        queued = gate.submit(pool, lambda: None)
        assert queued.cancel()
        with pytest.raises(CollectionBusy), gate.maintenance():
            pass
        stop.set()
        running.result(2)
    with gate.maintenance():
        pass
    with pytest.raises(RuntimeError):
        gate.submit(pool, lambda: None)
    with gate.maintenance():
        pass


def test_legacy_all_admissions_fail_before_creating_jobs_during_maintenance():
    service = AttendanceService.in_memory()
    try:
        with activity.maintenance():
            for call in (service.start_people_sync, service.sync_people_now,
                         lambda: service.start_records_sync(work_date_from=date.today(), work_date_to=date.today()),
                         lambda: service.sync_records_now(work_date_from=date.today(), work_date_to=date.today()),
                         service.start_scheduler):
                with pytest.raises(CollectionBusy):
                    call()
        assert service.store.latest_job("people") is None
        assert service.store.latest_job("records") is None
    finally:
        service.close()


def test_legacy_queued_jobs_block_maintenance_until_completion():
    started, stop = Event(), Event()
    class Source:
        def fetch_people(self):
            started.set()
            stop.wait(5)
            return []
    service = AttendanceService.in_memory(source=Source())
    try:
        service.start_people_sync()
        assert started.wait(2)
        with pytest.raises(CollectionBusy), activity.maintenance():
            pass
    finally:
        stop.set()
        service.close()
    with activity.maintenance():
        pass


def test_web_initialize_busy_revision_and_idempotent_guards(admin):
    body = {"expected_revision": 0, "definition": {"name": "本地库", "engine": "sqlite"}}
    assert admin.put("/v1/collection/targets/item?identifier=local", json=body).status_code == 200
    url = "/v1/collection/targets/initialize?identifier=local"
    confirmed = {"expected_revision": 1, "confirm": True}
    with activity.work():
        assert admin.post(url, json=confirmed).status_code == 409
    assert admin.post(url, json=confirmed | {"expected_revision": 0}).status_code == 409
    first = admin.post(url, json=confirmed)
    assert first.status_code == 200, first.text
    assert first.json()["initialized"]
    assert first.json()["legacy_target_changed"] is False
    assert admin.post(url, json=confirmed).status_code == 200
    with activity.maintenance():
        assert admin.put("/v1/collection/targets/item?identifier=other", json=body | {"expected_revision": 1}).status_code == 409


def test_legacy_and_new_collectors_cannot_overlap_but_metadata_can_be_saved():
    gate = Activity()
    with gate.work("legacy"), gate.work():
        with pytest.raises(CollectionBusy), gate.work("collection"):
            pass
        with gate.work("legacy"):
            pass
    with gate.work("collection"), pytest.raises(CollectionBusy), gate.work("legacy"):
        pass
    with gate.maintenance():
        pass


def test_legacy_scheduler_survives_temporary_maintenance_refusal(monkeypatch):
    from threading import Thread
    service = AttendanceService.in_memory()
    calls = []
    def start():
        calls.append(True)
        if len(calls) == 1:
            raise CollectionBusy("maintenance")
        service._scheduler_stop.set()
    monkeypatch.setattr(service, "start_people_sync", start)
    service._scheduler_config["run_on_startup"] = True
    thread = Thread(target=service._scheduler_loop)
    try:
        thread.start()
        thread.join(timeout=4)
        assert not thread.is_alive()
        assert len(calls) == 2
    finally:
        service._scheduler_stop.set()
        thread.join(timeout=2)
        service.close()
