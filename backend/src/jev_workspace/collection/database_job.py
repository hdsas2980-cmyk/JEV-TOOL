"""Bounded full/incremental polling; commit sink before checkpoint, replay safely."""
import hashlib
import json
from copy import deepcopy
from datetime import UTC, datetime
from threading import RLock

from .database_source import (
    DatabaseReadError,
    checkpoint_decode,
    checkpoint_encode,
    row_normalizer,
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


def _contract_digest(definition, reader, sink):
    # Pin data semantics, not cadence, batch sizing, labels or rotated credentials.
    # Never persist SQL, parameter values, connection details or passwords here.
    profile = getattr(reader, "profile", None)
    source = profile.model_dump(include={"engine", "host", "port", "database", "file_path", "username"}) if profile else None
    if sink.engine == "sqlite":
        target = {"engine": "sqlite", "path": str(sink.path)}
    else:
        target = {key: sink.config.get("JEV_STORAGE_" + key)
                  for key in ("TARGET", "HOST", "PORT", "DATABASE", "USERNAME")}
    contract = {
        "source": definition.source.model_dump(mode="json", exclude={"batch_size"}),
        "sink": definition.sink.model_dump(mode="json"),
        "reader": source, "target": target,
    }
    return hashlib.sha256(json.dumps(contract, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _restore(encoded, fields, *, sqlite, optional=False):
    if optional and encoded is None:
        return None
    try:
        values = checkpoint_decode(encoded)
        if not values or len(values) != len(fields) or (sqlite and any(type(v) is not int for v in values)):
            raise ValueError()
        return values
    except (KeyError, TypeError, ValueError, ArithmeticError):
        raise DatabaseReadError("持久水位格式或维度无效，请核对后重置进度。") from None


def collect_database(task_id, definition, reader, sink, progress_store, *, cancel, max_pages=10000):
    def checkpoint():
        if cancel.is_set():
            raise CollectionCancelled()

    checkpoint()
    definition = definition.model_copy(deep=True)
    spec = definition.source
    incremental = spec.mode == "incremental"
    ordered = spec.cursor_fields if incremental else spec.key_fields
    expected_columns = set(spec.columns)
    sqlite = getattr(reader, "engine", None) == "sqlite"
    contract = _contract_digest(definition, reader, sink)
    progress = progress_store.read(task_id)
    scan = progress.get("scan")
    # A full reconciliation may run between increments. It never rebinds an
    # existing incremental cursor to a different source, mapping or destination.
    if incremental and progress.get("after") is not None and progress.get("watermark_contract") != contract:
        raise DatabaseReadError("增量水位缺少匹配的来源、目标或映射指纹，请核对后重置进度。")
    if scan is not None:
        if (not isinstance(scan, dict) or scan.get("contract") != contract
                or scan.get("schema_fingerprint") != spec.schema_fingerprint or "after" not in scan
                or (incremental and scan["after"] != progress.get("after"))):
            raise DatabaseReadError("未完成批次与当前任务或水位不一致，请核对后重置进度。")
        upper = _restore(scan.get("upper"), ordered, sqlite=sqlite)
        after = _restore(scan["after"], ordered, sqlite=sqlite, optional=True)
    else:
        after = _restore(progress.get("after"), ordered, sqlite=sqlite, optional=True) if incremental else None

    if definition.sink.table_schema != sink.schema:
        raise DatabaseReadError("目标字段与当前任务映射不一致，未开始读取。")
    metadata = reader.validate(spec)
    normalize = row_normalizer(metadata, spec.naive_utc_offset_minutes)
    checkpoint()
    sink.ready()
    result = {"collected": 0, "stored": 0, "updated": 0, "duplicates": 0, "pages": 0}
    if scan is None:
        checkpoint()
        upper = reader.upper_bound(spec)
        checkpoint()
        if upper is None or upper == after:
            if upper is None:
                result["empty_source"] = True
            if progress.get("last_result") != result:
                progress_store.save(task_id, progress["revision"], progress | {"last_result": result})
            return result
        scan = {"contract": contract, "schema_fingerprint": spec.schema_fingerprint,
                "upper": checkpoint_encode(upper), "after": checkpoint_encode(after)}
        progress = progress_store.save(task_id, progress["revision"], progress | {"scan": scan})

    for _ in range(max_pages):
        checkpoint()
        rows = reader.read_page(spec, after=after, through=upper)
        checkpoint()
        # Detect source schema/index/collation changes before committing a batch.
        reader.validate(spec)
        checkpoint()
        if not rows:
            progress_store.save(task_id, progress["revision"], progress | {"scan": None, "last_result": result})
            return result
        if len(rows) > spec.batch_size or any(row.keys() != expected_columns for row in rows):
            raise DatabaseReadError("来源批次行数或字段与契约不一致，未写入本批。")
        next_cursor = [rows[-1][field] for field in ordered]
        serialized = checkpoint_encode(next_cursor)
        if serialized == checkpoint_encode(after):
            raise DatabaseReadError("来源游标未前进，请核对唯一键；未写入本批。")
        # SQLite cursors are integers. Never emulate external text collations in Python.
        if sqlite:
            previous = after
            for row in rows:
                position = [row[field] for field in ordered]
                if (previous is not None and position <= previous) or position > upper:
                    raise DatabaseReadError("来源游标重复、倒退或超过上界，未写入本批。")
                previous = position
        normalized = [normalize(row) for row in rows]
        checkpoint()
        written = sink.write_rows("database:" + task_id, normalized, spec.key_fields)
        counts = [written.get(k) for k in ("inserted", "updated", "duplicates")]
        if any(type(n) is not int or n < 0 for n in counts) or sum(counts) != len(rows):
            raise DatabaseReadError("目标批次回执计数不完整，未推进水位；请核对并重放。")
        result["collected"] += len(rows)
        result["stored"] += written["inserted"]
        result["updated"] += written["updated"]
        result["duplicates"] += written["duplicates"]
        result["pages"] += 1
        # One CAS after the sink commit, including completion at the exact frozen
        # bound. A failed CAS leaves the previous cursor for idempotent replay.
        finished = serialized == scan["upper"]
        state = progress | {"scan": None if finished else scan | {"after": serialized}}
        if incremental:
            state.update(after=serialized, watermark_contract=contract)
        if finished:
            state["last_result"] = result
        progress = progress_store.save(task_id, progress["revision"], state)
        if finished:
            return result
        after = next_cursor
    raise DatabaseReadError("本次达到分页安全上限，进度已保留，请查看记录后继续；不是全量已完成。")
