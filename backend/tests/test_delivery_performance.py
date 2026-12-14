"""Isolated delivery regressions: no real MSSQL or Kingdee writes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier, BoundedSemaphore, Event
from types import SimpleNamespace

import pytest

from jev_workspace.core.integrations.execution_scope import (
    ConfigurationGate,
    KeyedLocks,
    execution_slot,
    traced_trigger,
)
from jev_workspace.core.integrations.kingdee.client import (
    KingdeeClient,
    KingdeeClientError,
    KingdeeConnection,
)
from jev_workspace.core.integrations.targets import TargetProfiles
from jev_workspace.core.kingdee.source_reader import SqlServerReader
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.services.kingdee import KingdeeService


def request(record="1"):
    return {"request_id": "test-" + record, "source_system": "nx-task:test",
            "document_type": "purchase_order", "form_id": "PUR_PurchaseOrder",
            "source_document_id": record, "source_version": "1",
            "data": {"Model": {"FBillNo": "test-" + record}}}


def test_independent_submit_reaches_dispatch_concurrently(monkeypatch):
    service = KingdeeService.in_memory()
    barrier = Barrier(2)

    def dispatch(outbox_id, **kwargs):
        barrier.wait(timeout=3)
        return service.store.get(outbox_id)

    monkeypatch.setattr(service, "dispatch", dispatch)
    client = SimpleNamespace(configured=True)
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(service.submit, request(str(i)) | {"dispatch_mode": "sync"},
                            client=client) for i in range(2)]
        assert len({job.result(timeout=5)["outbox_id"] for job in jobs}) == 2
    assert not service._submit_locks._items
    service.close()


def test_same_submission_is_created_once():
    service = KingdeeService.in_memory()
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: service.submit(request()), range(16)))
    assert len({item["outbox_id"] for item in results}) == 1
    assert sum(not item["deduplicated"] for item in results) == 1
    assert service.store.stats()["total"] == 1
    assert not service._submit_locks._items
    service.close()


def test_configuration_writer_waits_for_execution_and_reader_reentry():
    gate = ConfigurationGate()
    entered, writer_started, written = Event(), Event(), Event()

    def writer():
        writer_started.set()
        with gate:
            written.set()
            with gate, gate.reader():
                pass

    with ThreadPoolExecutor(1) as pool:
        with gate.reader():
            job = pool.submit(writer)
            assert writer_started.wait(2)
            assert not written.wait(.05)
            with gate.reader():  # nested submit/dispatch must not deadlock
                entered.set()
        job.result(timeout=3)
    assert written.is_set() and entered.is_set()


def test_keyed_lock_cleanup_and_execution_capacity():
    locks, gate, slots = KeyedLocks(), ConfigurationGate(), BoundedSemaphore(1)
    with pytest.raises(ValueError), locks.hold("record"), execution_slot(slots, gate):
        raise ValueError("abort")
    assert locks._items == {} and gate._readers == {}
    assert slots.acquire(blocking=False)
    slots.release()


def test_scoped_sql_transport_reused_but_transactions_rolled_back():
    opened, closed, rollbacks = [], [], []

    class Reader(SqlServerReader):
        @contextmanager
        def _open_connection(self, source):
            connection = SimpleNamespace(rollback=lambda: rollbacks.append(1))
            opened.append(connection)
            try:
                yield connection
            finally:
                closed.append(connection)

    reader = Reader()
    with reader.execution_scope():
        for _ in range(4):
            with reader.connection({"database": "YP"}) as connection:
                assert connection is opened[0]
        with reader.connection({"database": "OTHER"}):
            pass
    assert len(opened) == len(closed) == 2 and len(rollbacks) == 5
    with pytest.raises(ValueError), reader.execution_scope(), reader.connection({"database": "YP"}):
        raise ValueError("failure")
    assert len(opened) == len(closed) == 3


def test_source_metadata_is_cached_only_inside_one_execution():
    service = KingdeeService.in_memory()
    calls = []
    service.sources.reader = SimpleNamespace(columns=lambda *args: calls.append(args) or [])
    for _ in range(2):
        with service.sources.execution_scope():
            for _ in range(4):
                service.sources._execution_columns({"database": "YP"}, "dbo", "UNITTABLE")
    assert len(calls) == 2
    service.close()


def test_target_clients_isolated_by_profile_thread_and_ttl(monkeypatch):
    profiles = TargetProfiles(None, protector=lambda value, **_: value,
                              client_factory=lambda **kw: SimpleNamespace(**kw))
    value = {"id": "test", "base_url": "http://127.0.0.1", "account_id": "a",
             "username": "user", "password_encrypted": "secret"}
    monkeypatch.setattr("jev_workspace.core.integrations.targets.monotonic", lambda: 1)
    first = profiles._profile_client(value)
    assert profiles._profile_client(value) is first
    assert profiles._profile_client(value | {"password_encrypted": "changed"}) is not first
    with ThreadPoolExecutor(1) as pool:
        assert pool.submit(profiles._profile_client, value).result() is not first
    monkeypatch.setattr("jev_workspace.core.integrations.targets.monotonic", lambda: 302)
    assert profiles._profile_client(value) is not first
    for i in range(20):
        profiles._profile_client(value | {"account_id": str(i)})
    assert len(profiles._clients.cache) == 8


@pytest.mark.parametrize("code", ["kingdee_http_error", "kingdee_timeout", "kingdee_network_error"])
def test_ambiguous_write_error_never_replays(code, monkeypatch):
    client = KingdeeClient(connection=KingdeeConnection(
        base_url="http://127.0.0.1", account_id="a", username="u", password="p"))
    client._session_id = "test-session"
    calls = []

    def fail(*args, **kwargs):
        calls.append(1)
        raise KingdeeClientError(code, "test")

    monkeypatch.setattr(client, "_post", fail)
    monkeypatch.setattr(client, "_login", lambda: pytest.fail("must not replay write"))
    with pytest.raises(KingdeeClientError):
        client.save(form_id="BD_UNIT", data={"Model": {}})
    assert calls == [1]


def test_task_history_is_indexed_without_loading_command_payload(monkeypatch):
    service = KingdeeService.in_memory()
    for i in range(5):
        item = service.submit(request() | {"source_version": str(i)})
    service.store._connection.execute("UPDATE kingdee_outbox SET source_record_id='' ")
    service.store._connection.commit()
    monkeypatch.setattr(service.store, "_row", lambda *_: pytest.fail("no payload decoding"))
    rows = service.store.integration_execution_records("test", 2)
    assert len(rows) == 2 and rows[0]["command_id"] == item["outbox_id"]
    assert rows[0]["source_record_id"] == "1"
    assert service.store.integration_execution_records("absent") == []
    plan = service.store._connection.execute(
        "EXPLAIN QUERY PLAN SELECT outbox_id FROM kingdee_outbox WHERE source_system=? "
        "ORDER BY created_at DESC,sequence DESC LIMIT 2", ("nx-task:test",)).fetchall()
    assert any("idx_kingdee_outbox_task_created" in str(tuple(row)) for row in plan)
    service.close()


def test_trace_persists_without_payload_or_secret_and_does_not_break_result():
    service = KingdeeService.in_memory()
    item = service.submit(request())

    @traced_trigger
    def run(self, task_id, **kwargs):
        return dict(item, deduplicated=False)

    result = run(service, "test")
    assert "total" in result["performance"]
    assert service.store.get(item["outbox_id"])["performance"] == result["performance"]
    service.store.update = lambda *a, **kw: (_ for _ in ()).throw(ValueError("failure"))
    assert run(service, "test")["outbox_id"] == item["outbox_id"]
    service.close()


def test_legacy_database_migrates_without_losing_commands(tmp_path):
    path = tmp_path / "legacy.db"
    service = KingdeeService(KingdeeStore(path))
    item = service.submit(request())
    service.store._connection.execute("ALTER TABLE kingdee_outbox DROP COLUMN performance_json")
    service.store._connection.commit()
    service.close()
    store = KingdeeStore(path)
    assert store.get(item["outbox_id"])["performance"] == {}
    assert store.integration_execution_records("test")[0]["command_id"] == item["outbox_id"]
    store.close()


def test_configuration_upgrade_fails_instead_of_deadlocking():
    gate = ConfigurationGate()
    with gate.reader(), pytest.raises(RuntimeError), gate:
        pytest.fail("delivery may not edit its own configuration")


def test_definite_auth_failure_renews_once(monkeypatch):
    client = KingdeeClient(connection=KingdeeConnection(
        base_url="http://127.0.0.1", account_id="a", username="u", password="p"))
    client._session_id = "expired"
    sessions, logins = [], []

    def post(path, payload, session):
        sessions.append(session)
        if session == "expired":
            raise KingdeeClientError("kingdee_auth_failed", "test")
        return {"Result": {"Id": "1", "Number": "unit", "ResponseStatus": {"IsSuccess": True}}}

    monkeypatch.setattr(client, "_post", post)
    monkeypatch.setattr(client, "_login", lambda: logins.append(1) or "renewed")
    assert client.save(form_id="BD_UNIT", data={"Model": {}}).success
    assert sessions == ["expired", "renewed"] and logins == [1]
