"""Pure trigger rules. No timer threads, source reads, or target dispatch."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

_INTERVAL = re.compile(r"每隔\s*([0-9]{1,5})\s*(分钟|小时)")
_DAILY = re.compile(r"每天\s*([0-9]{2}):([0-9]{2})(?:\s+UTC([+-])([0-9]{2}):([0-9]{2}))?")
RULE_HELP = "例如：每隔 15 分钟、每隔 2 小时、每天 08:30（默认 UTC+08:00），或每天 08:30 UTC+00:00。"


def _aware(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("触发时间必须包含时区，不能使用无时区的本机时间。")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class ScheduleRule:
    kind: str
    interval_minutes: int = 0
    hour: int = 0
    minute: int = 0
    offset_minutes: int = 480

    def __post_init__(self):
        if self.kind not in {"interval", "daily"}:
            raise ValueError("不支持的定时规则类型。")
        for value in (self.interval_minutes, self.hour, self.minute, self.offset_minutes):
            if type(value) is not int:
                raise ValueError("定时规则参数必须为整数。")
        if self.kind == "interval" and not 1 <= self.interval_minutes <= 10080:
            raise ValueError("定时间隔范围为 1 分钟至 7 天。")
        if not (0 <= self.hour <= 23 and 0 <= self.minute <= 59 and -840 <= self.offset_minutes <= 840):
            raise ValueError("每日时间或 UTC 时区偏移无效。")

    @property
    def canonical(self) -> str:
        if self.kind == "interval":
            return f"每隔 {self.interval_minutes} 分钟"
        sign = "+" if self.offset_minutes >= 0 else "-"
        hours, minutes = divmod(abs(self.offset_minutes), 60)
        return f"每天 {self.hour:02}:{self.minute:02} UTC{sign}{hours:02}:{minutes:02}"

    def next_times(self, *, after: datetime, anchor: datetime, count: int = 5) -> list[datetime]:
        """Strictly after both bounds; interval phase is anchored, never reset by polling."""
        if type(count) is not int or not 1 <= count <= 20:
            raise ValueError("触发时间试算数量必须为 1~20。")
        anchor = _aware(anchor)
        after = max(_aware(after), anchor)
        try:
            if self.kind == "interval":
                step = timedelta(minutes=self.interval_minutes)
                first = anchor + (max(0, (after - anchor) // step) + 1) * step
            else:
                zone = timezone(timedelta(minutes=self.offset_minutes))
                first = after.astimezone(zone).replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
                if first <= after:
                    first += timedelta(days=1)
                step = timedelta(days=1)
            return [first + index * step for index in range(count)]
        except (OverflowError, ValueError):
            raise ValueError("试算时间超出可表示范围。") from None

    def due_time(self, *, after: datetime, now: datetime, anchor: datetime) -> datetime | None:
        """Pure scheduler skeleton: coalesce missed slots to the latest, never replay a backlog.

        `after` is the previous successful scheduler checkpoint, not a business
        record watermark. Persisting/claiming that checkpoint is the consumer's job.
        """
        after, now, anchor = _aware(after), _aware(now), _aware(anchor)
        if now < after:
            raise ValueError("当前时间早于调度检查点；需要先处理系统时间回拨。")
        if now <= anchor:
            return None
        try:
            if self.kind == "interval":
                step = timedelta(minutes=self.interval_minutes)
                candidate = anchor + ((now - anchor) // step) * step
            else:
                zone = timezone(timedelta(minutes=self.offset_minutes))
                candidate = now.astimezone(zone).replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
                if candidate > now:
                    candidate -= timedelta(days=1)
        except (OverflowError, ValueError):
            raise ValueError("调度时间超出可表示范围。") from None
        return candidate if candidate > max(after, anchor) else None


def parse_schedule(text: str) -> ScheduleRule:
    if not isinstance(text, str) or len(text) > 128:
        raise ValueError("定时规则必须为不超过 128 字符的文字。")
    text = text.strip()
    match = _INTERVAL.fullmatch(text)
    if match:
        minutes = int(match[1]) * (60 if match[2] == "小时" else 1)
        return ScheduleRule("interval", interval_minutes=minutes)
    match = _DAILY.fullmatch(text)
    if match:
        offset = 480
        if match[3]:
            hours, minutes = int(match[4]), int(match[5])
            if minutes > 59 or hours > 14 or (hours == 14 and minutes):
                raise ValueError("UTC 时区偏移范围为 -14:00 至 +14:00，分钟须为 00~59。")
            offset = (hours * 60 + minutes) * (1 if match[3] == "+" else -1)
        return ScheduleRule("daily", hour=int(match[1]), minute=int(match[2]), offset_minutes=offset)
    raise ValueError("定时规则不符合内置语法。" + RULE_HELP)


def preview_trigger(mode: str, text: str, *, now: datetime) -> dict:
    """UI planning output intentionally has no run ID or scheduled/queued status."""
    now = _aware(now)
    result = {"mode": "trigger_preview_only", "execution_mode": mode, "dispatch_allowed": False,
              "target_written": False, "scheduler_started": False, "calculated_at": now.isoformat()}
    if mode == "manual":
        return {**result, "next_times": [], "message": "手动模式没有定时触发时间；保存不执行。"}
    if mode != "schedule":
        raise ValueError("执行方式仅支持 manual 或 schedule。")
    rule = parse_schedule(text)
    return {**result, "rule": rule.canonical, "preview_anchor": now.isoformat(),
            "next_times": [value.isoformat() for value in rule.next_times(after=now, anchor=now)],
            "message": "仅试算，不注册定时任务。间隔规则以本次试算时刻为临时起点；正式调度需持久化启用起点和检查点。"}
