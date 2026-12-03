"""Durable idempotency on real isolated SQLite, without external DingTalk I/O."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

from test_collection_service import setup, Source  # noqa: F401 - fixture reuse
from jev_workspace.collection.public_runs import PREFIX, identity
from jev_workspace.collection.repository import CollectionConflict
from jev_workspace.collection.service import CollectionService, RUNS_KEY
from jev_workspace.collection_store import CollectionStore
from jev_workspace.security import Session

ADMIN = Session("", 0, "admin", "admin")
REQUEST = "sample-request-0001"


def prepare(setup):
    service, resources, task, root = setup
    CollectionStore(root, {}).initialize()
    service.publish(resources.read()["revision"], task)
    return service, resources, task, root


def test_replay_and_status_survive_recent_history_eviction_and_restart(setup):
    service, resources, task, root = prepare(setup)
    first = service.start_public(task, 1, REQUEST, actor=ADMIN)
    assert first["replayed"] is False
    service._pool.shutdown(wait=True)
    run_id = first["run"]["id"]
    assert service.public_run(run_id, actor=ADMIN)["status"] == "completed"
    service.store.put_setting(RUNS_KEY, [])
    service.close()
    reopened = CollectionService(service.store, root)
    try:
        replay = reopened.start_public(task, 1, REQUEST, actor=ADMIN)
        assert replay["replayed"] is True
        assert replay["run"]["id"] == run_id
        assert replay["run"]["status"] == "completed"
        assert not reopened._jobs and not reopened.runs()
        assert CollectionStore(root, {}).status()["rows"] == 1
        assert "Synthetic" not in str(replay) and "TEST_SECRET" not in str(replay)
    finally:
        reopened.close()


def test_concurrent_duplicate_requests_reserve_one_run(setup):
    service, _, task, _ = prepare(setup)
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: service.start_public(task, 1, REQUEST, actor=ADMIN), range(5)))
    assert len({r["run"]["id"] for r in results}) == 1
    assert sum(not r["replayed"] for r in results) == 1
    service._pool.shutdown(wait=True)
    assert len(service.runs()) == 1


def test_same_key_cannot_change_published_version(setup):
    service, resources, task, _ = prepare(setup)
    service.start_public(task, 1, REQUEST, actor=ADMIN)
    service._pool.shutdown(wait=True)
    resources.save(resources.read()["revision"], resources.read()["tasks"][task]["draft"] | {"name": "new publication"}, task)
    service.publish(resources.read()["revision"], task)
    with pytest.raises(CollectionConflict, match="request_id"):
        service.start_public(task, 2, REQUEST, actor=ADMIN)
    # A transport retry still resolves the original version instead of the latest draft.
    assert service.start_public(task, 1, REQUEST, actor=ADMIN)["replayed"]


def test_crash_after_reservation_never_requeues(setup):
    service, _, task, _ = prepare(setup)
    run_id, binding = identity(ADMIN, REQUEST)
    service.store.compare_and_put_setting(PREFIX + run_id, None, {
        "actor": binding, "task_id": task, "version": 1,
        "run": {"id": run_id, "task_id": task, "version": 1, "status": "reserved"}})
    result = service.start_public(task, 1, REQUEST, actor=ADMIN)
    assert result["run"]["status"] == "interrupted" and result["replayed"]
    assert not service.runs() and not service._jobs


def test_rejected_receipt_never_retries_preflight(setup, monkeypatch):
    service, _, task, _ = prepare(setup)
    def fail(*a, **k):
        raise ValueError("do-not-leak-secret")
    monkeypatch.setattr(service, "_preflight", fail)
    with pytest.raises(ValueError):
        service.start_public(task, 1, REQUEST, actor=ADMIN)
    result = service.start_public(task, 1, REQUEST, actor=ADMIN)
    assert result["run"]["status"] == "rejected" and result["replayed"]
    assert "do-not-leak" not in str(result)


@pytest.mark.parametrize("request_id", ["short", "x"*81, "space not allowed!", "../"*10, None])
def test_invalid_key_creates_no_receipt(setup, request_id):
    service, _, task, _ = prepare(setup)
    with pytest.raises(ValueError):
        service.start_public(task, 1, request_id, actor=ADMIN)
    assert not service.runs()


def test_unauthenticated_or_gateway_actor_cannot_dispatch(setup):
    service, _, task, _ = prepare(setup)
    for actor in [None, Session("", 0, "gateway:app", "gateway", app_id="app")]:
        with pytest.raises((HTTPException, ValueError)):
            service.start_public(task, 1, REQUEST, actor=actor)
    assert not service.runs()


def test_public_receipts_pin_rollback_compatibility(setup):
    import json
    from jev_workspace.releases.data_compatibility import collection_capabilities
    service, resources, task, _ = prepare(setup)
    service.start_public(task, 1, REQUEST, actor=ADMIN)
    assert resources.read()["public_invocation_contract"] == 1
    assert "collection_public_invocation_v1" in collection_capabilities(json.dumps(resources.read()))
    for value in [True, "1", 0, 2, None]:
        with pytest.raises(ValueError):
            collection_capabilities(json.dumps(resources.read() | {"public_invocation_contract":value}))
