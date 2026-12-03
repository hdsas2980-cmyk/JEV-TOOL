"""Finite collection schedules; calendar slots are fixed China standard time.

No startup catch-up or backlog replay. A missed slot is skipped after one attempt.
This deliberately avoids cron/DST interpretation or the host local timezone.
"""
from datetime import UTC, datetime, timedelta, timezone

from .contracts import Execution

CHINA = timezone(timedelta(hours=8))


def next_due(execution, now):
    plan = Execution.model_validate(execution)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("计划时间必须包含时区。")
    if plan.invocation != "schedule":
        raise ValueError("非计划任务不能计算下次执行。")
    if plan.daily_at is None:
        return now + timedelta(seconds=plan.interval_seconds)
    hour, minute = map(int, plan.daily_at.split(":"))
    local = now.astimezone(CHINA)
    due = datetime(local.year, local.month, local.day, hour, minute, tzinfo=CHINA)
    if due <= local:
        due += timedelta(days=1)
    return due.astimezone(UTC)
