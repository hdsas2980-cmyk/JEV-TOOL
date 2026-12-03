import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from jev_workspace.collection.contracts import Execution
from jev_workspace.collection.scheduling import next_due
from jev_workspace.releases.data_compatibility import collection_capabilities


def test_old_interval_serialization_remains_identical():
    assert Execution(invocation="schedule", interval_seconds=60).model_dump() == {
        "lifecycle":"finite", "invocation":"schedule", "interval_seconds":60}
    assert "daily_at" not in Execution().model_dump()


@pytest.mark.parametrize("value", ["24:00", "1:00", "12:60", "02:00:00", "", "x"])
def test_invalid_daily_time_rejected(value):
    with pytest.raises(ValidationError):
        Execution(invocation="schedule", daily_at=value)


@pytest.mark.parametrize("value", [{"invocation":"schedule"}, {"daily_at":"02:00"},
    {"invocation":"schedule", "daily_at":"02:00", "interval_seconds":60}])
def test_only_one_schedule_kind(value):
    with pytest.raises(ValidationError):
        Execution.model_validate(value)


def test_daily_next_slot_china_not_host_timezone_and_no_backfill():
    plan={"invocation":"schedule", "daily_at":"02:00"}
    before=datetime(2026,12,2,17,59,tzinfo=UTC)
    due=datetime(2026,12,2,18,tzinfo=UTC)
    assert next_due(plan,before)==due
    assert next_due(plan,due)==due+timedelta(days=1)
    assert next_due(plan,before.astimezone(timezone(timedelta(hours=-5))))==due
    assert next_due(plan,datetime(2026,12,5,21,tzinfo=UTC))==datetime(2026,12,6,18,tzinfo=UTC)
    with pytest.raises(ValueError):
        next_due(plan,datetime(2026,12,3))


def test_daily_rollover_year():
    assert next_due({"invocation":"schedule", "daily_at":"00:00"},datetime(2026,12,31,16,tzinfo=UTC))==datetime(2027,1,1,16,tzinfo=UTC)


def test_daily_schedule_requires_new_release_capability():
    state={"schema":1,"tasks":{"a":{"draft":{"source":{"kind":"dingtalk.attendance"},"execution":{"invocation":"schedule","daily_at":"02:00"}},"releases":[]}}}
    assert "collection_daily_schedule_v1" in collection_capabilities(json.dumps(state))


def test_calendar_checkpoint_requires_new_runtime():
    from jev_workspace.collection.checkpoints import EditorCheckpoint
    editor={"kind":"dingtalk.attendance", "values":{"name":"daily", "invocation":"schedule", "schedule_kind":"daily", "daily_at":"02:00"}}
    EditorCheckpoint.model_validate(editor)
    state={"schema":1,"checkpoints":{"c":{"editor":editor}},"tasks":{}}
    assert "collection_daily_schedule_v1" in collection_capabilities(json.dumps(state))
