import sqlite3

import pytest

from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.core.attendance.storage_dml import AttendanceDmlPlan
from jev_workspace.storage_dml import (
    SqlStatement,
    StorageExecutionBlocked,
    execute_sqlite_plan,
)


def person_values():
    return {
        "ding_userid": "u1",
        "name": "First",
        "mobile": None,
        "job_number": "001",
        "active": 1,
        "status_source": "dingtalk",
        "department_ids_json": "[]",
        "payload_json": "{}",
        "source_updated_at": None,
        "first_seen_at": "2026-11-27T00:00:00+00:00",
        "last_seen_at": "2026-11-27T00:00:00+00:00",
        "updated_at": "2026-11-27T00:00:00+00:00",
    }


def record_values():
    return {
        "record_key": "r1",
        "ding_userid": "u1",
        "work_date": "2026-11-27",
        "check_time": "2026-11-27T08:00:00+08:00",
        "source_record_id": "r1",
        "payload_json": "{}",
        "source_updated_at": None,
        "collected_at": "2026-11-27T00:00:00+00:00",
        "updated_at": "2026-11-27T00:00:00+00:00",
        "nx_status": "cached",
        "nx_imported_at": None,
        "nx_response_json": None,
    }


@pytest.mark.parametrize("engine", ("sqlite", "mssql", "mysql"))
def test_attendance_plans_cover_upsert_batch_status_and_jobs(engine):
    plan = AttendanceDmlPlan(engine)
    person = plan.upsert_person(person_values())
    record = plan.upsert_record(record_values())
    marked = plan.mark_records(
        ["r1", "r2"], status="imported", imported_at="now",
        response_json='{"ok":true}', updated_at="now",
    )
    job = plan.create_job("j1", "records", "{}", "now")
    changed = plan.update_job("j1", {"status": "completed", "updated_at": "later"})
    person_insert = person.params[-12:] if engine == "mssql" else person.params
    record_insert = record.params[-12:] if engine == "mssql" else record.params
    assert person_insert[0] == "u1" and record_insert[0] == "r1"
    assert marked.params == ("imported", "now", '{"ok":true}', "now", "r1", "r2")
    assert job.params[:5] == ("j1", "records", "queued", "{}", "{}")
    assert changed.params == ("completed", "later", "j1")
    transaction = plan.batch_transaction([person, record, job])
    assert transaction.engine == engine
    assert transaction.execution_allowed is (engine == "sqlite")


def test_external_attendance_plans_never_touch_connection():
    class Forbidden:
        def cursor(self):
            raise AssertionError("must not connect")

    for engine in ("mssql", "mysql"):
        planner = AttendanceDmlPlan(engine)
        transaction = planner.batch_transaction([planner.upsert_person(person_values())])
        with pytest.raises(StorageExecutionBlocked):
            execute_sqlite_plan(Forbidden(), transaction)


def test_attendance_pagination_sql_and_parameter_order():
    sqlite_plan = AttendanceDmlPlan("sqlite").people_page(
        updated_since="a", cursor="u1", limit=101, include_inactive=False
    )
    mssql_plan = AttendanceDmlPlan("mssql").records_page(
        work_date_from="2026-11-01", work_date_to="2026-11-30",
        ding_userid="u1", cursor=5, limit=101,
    )
    mysql_plan = AttendanceDmlPlan("mysql").latest_job("records")
    assert sqlite_plan.params == ("a", "u1", 101)
    assert "LIMIT ?" in sqlite_plan.sql
    assert mssql_plan.params == ("2026-11-01", "2026-11-30", "u1", 5, 101)
    assert "OFFSET 0 ROWS FETCH NEXT %s ROWS ONLY" in mssql_plan.sql
    assert mysql_plan.params == ("records", 1) and "LIMIT %s" in mysql_plan.sql


def test_attendance_sqlite_behavior_preserves_seen_and_nx_state(tmp_path):
    store = AttendanceStore(tmp_path / "cache.db", job_path=tmp_path / "core.db")
    try:
        assert store.upsert_people([{"ding_userid": "u1", "name": "First", "active": True}]) == 1
        with sqlite3.connect(tmp_path / "cache.db") as db:
            first_seen = db.execute(
                "SELECT first_seen_at FROM attendance_people WHERE ding_userid='u1'"
            ).fetchone()[0]
        assert store.upsert_people([{"ding_userid": "u1", "name": "Changed", "active": False}]) == 1
        all_people, _ = store.list_people(include_inactive=True)
        active_people, _ = store.list_people()
        assert all_people[0]["name"] == "Changed" and active_people == []
        with sqlite3.connect(tmp_path / "cache.db") as db:
            assert db.execute(
                "SELECT first_seen_at FROM attendance_people WHERE ding_userid='u1'"
            ).fetchone()[0] == first_seen

        assert store.upsert_records([{
            "ding_userid": "u1", "source_record_id": "r1", "work_date": "2026-11-27"
        }]) == (1, 0)
        store.mark_records_nx(["r1"], status="imported", response={"accepted": True})
        store.upsert_records([{
            "ding_userid": "u1", "source_record_id": "r1", "work_date": "2026-11-28"
        }])
        records, _ = store.list_records()
        assert records[0]["work_date"] == "2026-11-28"
        assert records[0]["nx_status"] == "imported"
        assert records[0]["nx_response"] == {"accepted": True}

        created = store.create_job("j1", "records", {"limit": 1})
        assert created["status"] == "queued"
        assert store.find_active_job("records", {"limit": 1})["job_id"] == "j1"
        completed = store.update_job("j1", status="completed", result_json={"rows": 1})
        assert completed["result"] == {"rows": 1}
        assert store.latest_job("records")["job_id"] == "j1"
    finally:
        store.close()


def test_attendance_rejects_external_engine_before_creating_files(tmp_path):
    with pytest.raises(StorageExecutionBlocked, match="attendance"):
        AttendanceStore(tmp_path / "cache.db", job_path=tmp_path / "core.db", engine="mssql")
    assert not (tmp_path / "cache.db").exists()
    assert not (tmp_path / "core.db").exists()


def test_attendance_batch_failure_rolls_back_earlier_rows(tmp_path, monkeypatch):
    store = AttendanceStore(tmp_path / "cache.db")
    original = store.dml.upsert_person
    calls = 0

    def fail_second(values):
        nonlocal calls
        calls += 1
        if calls == 2:
            return SqlStatement("INSERT INTO missing_attendance_table(value) VALUES(?)", (1,))
        return original(values)

    monkeypatch.setattr(store.dml, "upsert_person", fail_second)
    try:
        with pytest.raises(sqlite3.OperationalError):
            store.upsert_people([
                {"ding_userid": "u1", "name": "first"},
                {"ding_userid": "u2", "name": "second"},
            ])
        assert store.stats()["people"] == 0
    finally:
        store.close()
