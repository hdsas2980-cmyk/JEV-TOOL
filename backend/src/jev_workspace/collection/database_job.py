"""Bounded full/incremental polling; commit sink before checkpoint, replay safely."""
from copy import deepcopy
from datetime import UTC, datetime
from threading import RLock

from .database_source import (
    DatabaseReadError,
    checkpoint_decode,
    checkpoint_encode,
    normalize_row,
)
from .dingtalk import CollectionCancelled

PROGRESS_KEY = "collection-database-progress-v1"


class ProgressStore:
    def __init__(self, core):
        self.core = core
        self.lock = RLock()

    def read(self, task_id):
        return deepcopy((self.core.setting(PROGRESS_KEY) or {}).get(task_id, {"revision": 0, "after": None, "scan": None}))

    def save(self, task_id, revision, value):
        with self.lock:
            before = self.core.setting(PROGRESS_KEY)
            current = deepcopy(before or {})
            if current.get(task_id, {"revision": 0})["revision"] != revision:
                raise DatabaseReadError("来源进度已变化，请核对当前执行记录，不会继续推进水位。")
            updated = deepcopy(value) | {"revision": revision + 1, "updated_at": datetime.now(UTC).isoformat()}
            current[task_id] = updated
            try:
                self.core.compare_and_put_setting(PROGRESS_KEY, before, current)
            except ValueError:
                raise DatabaseReadError("来源进度并发冲突，当前批次可在恢复时幂等重读。") from None
            return updated

    def public(self, task_id):
        progress = self.read(task_id)
        return {"revision": progress["revision"], "has_watermark": progress.get("after") is not None,
                "unfinished_scan": bool(progress.get("scan")), "updated_at": progress.get("updated_at"),
                "last_result": progress.get("last_result"), "raw_cursor_returned": False}


def collect_database(task_id, definition, reader, sink, progress_store, *, cancel, max_pages=10000):
    def checkpoint():
        if cancel.is_set():
            raise CollectionCancelled()
    checkpoint()
    spec = definition.source
    metadata = reader.validate(spec)
    checkpoint()
    sink.ready()
    progress = progress_store.read(task_id)
    if progress.get("scan"):
        if progress["scan"]["schema_fingerprint"] != spec.schema_fingerprint:
            raise DatabaseReadError("未完成批次与来源结构不一致，请核对后重置进度。")
        upper = checkpoint_decode(progress["scan"]["upper"])
        after = checkpoint_decode(progress["scan"]["after"])
    else:
        checkpoint()
        upper = reader.upper_bound(spec)
        checkpoint()
        after = checkpoint_decode(progress.get("after")) if spec.mode == "incremental" else None
        if upper is None:
            return {"collected": 0, "stored": 0, "updated": 0, "duplicates": 0, "pages": 0, "empty_source": True}
        progress = progress_store.save(task_id, progress["revision"], progress | {"scan": {
            "schema_fingerprint": spec.schema_fingerprint, "upper": checkpoint_encode(upper), "after": checkpoint_encode(after)}})
    result = {"collected": 0, "stored": 0, "updated": 0, "duplicates": 0, "pages": 0}
    ordered = spec.cursor_fields if spec.mode == "incremental" else spec.key_fields
    for _ in range(max_pages):
        if cancel.is_set():
            raise CollectionCancelled()
        rows = reader.read_page(spec, after=after, through=upper)
        checkpoint()
        # Detect source schema/index/collation changes before committing a batch.
        reader.validate(spec)
        checkpoint()
        if not rows:
            progress_store.save(task_id, progress["revision"], progress | {"scan": None, "last_result": result})
            return result
        next_cursor = [rows[-1][field] for field in ordered]
        serialized = checkpoint_encode(next_cursor)
        if serialized == checkpoint_encode(after):
            raise DatabaseReadError("来源游标未前进，请核对唯一键；未写入本批。")
        normalized = [normalize_row(row, metadata, spec.naive_utc_offset_minutes) for row in rows]
        if cancel.is_set():
            raise CollectionCancelled()
        written = sink.write_rows("database:" + task_id, normalized, spec.key_fields)
        result["collected"] += len(rows)
        result["stored"] += written["inserted"]
        result["updated"] += written["updated"]
        result["duplicates"] += written["duplicates"]
        result["pages"] += 1
        # If core commit fails here, next start replays the last source page. Sink
        # upsert is idempotent, so no source row is skipped or silently duplicated.
        progress = progress_store.save(task_id, progress["revision"], progress | {
            "after": serialized if spec.mode == "incremental" else progress.get("after"),
            "scan": progress["scan"] | {"after": serialized}})
        after = next_cursor
    raise DatabaseReadError("本次达到分页安全上限，进度已保留，请查看记录后继续；不是全量已完成。")
