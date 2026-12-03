"""Finite DingTalk reader; explicit application, window and sink, no global cache."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from .contracts import DingTalkSource

CHINA = timezone(timedelta(hours=8))


class CollectionCancelled(Exception):
    pass


def window(source: DingTalkSource, now=None):
    instant = now or datetime.now(CHINA)
    if instant.tzinfo is None:
        raise ValueError("采集时间必须包含时区。")
    today = instant.astimezone(CHINA).date()
    if source.window == "fixed":
        return source.date_from, source.date_to
    if source.window == "previous_day":
        yesterday = today - timedelta(days=1)
        return yesterday, yesterday
    return today - timedelta(days=source.lookback_days - 1), today


def collect(source, client, sink, app_key, *, cancel, now=None):
    """Store only after validating the source response; no fallback to cache.db."""
    def checkpoint():
        if cancel.is_set():
            raise CollectionCancelled()
    checkpoint()
    if not sink.status().get("ready"):
        raise ValueError("采集目标未就绪，请先初始化并检查结构。")
    first, last = window(source, now)
    if source.people_scope == "selected":
        users = source.user_ids
    else:
        # Never reuse the legacy application's personnel cache for another app.
        people = client.fetch_people()
        users = sorted({str(p["ding_userid"]) for p in people if p.get("ding_userid") and p.get("active", True)})
    checkpoint()
    if not users:
        raise ValueError("应用授权范围内无人员，请核对通讯录权限和人员范围。")
    records = client.fetch_attendance(first, last, users)
    checkpoint()
    namespace = "dingtalk:" + sha256(app_key.strip().encode()).hexdigest()[:32]
    stored = sink.write_records(records, namespace)
    return {"collected": len(records), "stored": stored, "people": len(users),
            "date_from": first.isoformat(), "date_to": last.isoformat(), "target": sink.target}
