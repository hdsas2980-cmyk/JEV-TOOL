"""Read a bounded first page with no progress, target or task mutations."""
from datetime import date, datetime
from decimal import Decimal
from threading import Lock

from pydantic import Field

from .activity import activity
from .contracts import Contract, DatabaseSource
from .database_source import DatabaseReadError, normalize_row
from .dingtalk_preview import masked_fields
from .repository import CollectionConflict
from .target_schema import TableSchema

_preview_lock = Lock()
FIXED_TYPES = {"int", "bigint", "smallint", "tinyint", "mediumint", "decimal", "numeric", "money", "smallmoney", "float", "double", "real", "bit", "date", "datetime", "datetime2", "smalldatetime", "datetimeoffset", "timestamp", "uniqueidentifier", "bool", "boolean"}
TEXT_TYPES = {"char", "varchar", "nchar", "nvarchar"}


class DatabasePreviewRequest(Contract):
    expected_revision: int = Field(ge=0, strict=True)
    source: DatabaseSource
    table_schema: TableSchema | None = None
    confirm: bool = Field(default=False, strict=True)


def masked_row(row):
    result = masked_fields(row)
    for key, value in row.items():
        if isinstance(value, Decimal):
            result[key] = "<已脱敏:decimal>"
        elif isinstance(value, datetime):
            result[key] = "<已脱敏:datetime>"
        elif isinstance(value, date):
            result[key] = "<已脱敏:date>"
    return result


def preview(resources, body):
    if not body.confirm:
        raise ValueError("请确认读取来源首批最多5条记录；预览不写入目标或推进任务水位。")
    if body.source.mode != "full" or len(body.source.columns) > 64:
        raise ValueError("预览仅按唯一键读取首批，最多64个字段；不接受任务增量水位。")
    if not _preview_lock.acquire(blocking=False):
        raise CollectionConflict("已有数据库来源预览，请稍后重试。")
    try:
        with activity.work("collection"):
            state = resources.read()
            if state["revision"] != body.expected_revision:
                raise CollectionConflict("来源配置已变化，请重新打开预览。")
            reader = resources.database_reader(body.source.connection_ref, state=state)
            spec = body.source.model_copy(update={"batch_size": 5})
            try:
                metadata = reader.validate(spec)
                for column in metadata["columns"]:
                    if column["name"] not in spec.columns:
                        continue
                    kind, length = column["type"], column.get("length")
                    bounded_sqlite_text = getattr(reader, "engine", None) == "sqlite" and kind in TEXT_TYPES
                    if kind not in FIXED_TYPES and not bounded_sqlite_text and not (kind in TEXT_TYPES and isinstance(length, int) and 1 <= length <= 2048):
                        raise DatabaseReadError("预览不读取无限长文本、大字段或未支持类型；请选择固定类型或长度不超过2048的文本字段。")
                rows = reader.read_page(spec)
                if len(rows) > 5 or any(set(row) != set(spec.columns) for row in rows):
                    raise DatabaseReadError("来源返回记录数量或字段超出预览契约，结果已丢弃。")
                if getattr(reader, "engine", None) == "sqlite" and any(isinstance(value, str) and len(value.encode("utf-16-le")) // 2 > 2048 for row in rows for value in row.values()):
                    raise DatabaseReadError("预览文本实际长度超过2048；未截断或返回来源数据，请减少预览字段。")
                reader.validate(spec)
                normalized = [normalize_row(row, metadata, spec.naive_utc_offset_minutes) for row in rows]
            except DatabaseReadError:
                raise
            except Exception:  # noqa: BLE001 - drivers/values must not enter the error response
                raise ValueError("来源读取或记录转换失败；未写入目标、未推进水位。") from None
            if resources.read()["revision"] != body.expected_revision:
                raise CollectionConflict("来源配置已变化，预览结果已丢弃。")
            samples = []
            for raw, parsed in zip(rows, normalized, strict=True):
                target = None
                if body.table_schema:
                    try:
                        values = body.table_schema.project(parsed)
                    except ValueError:
                        raise ValueError("来源已读取，但目标字段类型/长度/空值不符合契约；未连接或写入目标。") from None
                    target = masked_row(dict(zip([c.name for c in body.table_schema.columns], values, strict=True)))
                samples.append({"source": masked_row(raw), "parsed": masked_row(parsed), "target": target})
            return {"record_count": len(rows), "samples": samples, "mapping_checked": body.table_schema is not None,
                    "persisted": False, "target_verified": False, "network_used": True, "progress_changed": False,
                    "message": "按唯一键读取首批最多5条，全部值脱敏；未连接目标、未推进水位。样例不证明增量无遗漏或跨页快照一致；空结果不证明后续没有数据。"}
    finally:
        _preview_lock.release()
