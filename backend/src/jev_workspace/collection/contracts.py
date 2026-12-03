"""Versioned, source-discriminated contracts. No network or storage side effects."""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)

from .target_schema import TableSchema

Ref = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")]
Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class VersionedSource(Contract):
    # Missing versions are the historical v1 contract, never "latest".
    adapter_version: Literal[1] = 1

    @field_validator("adapter_version", mode="before")
    @classmethod
    def strict_adapter_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError("不支持的来源适配器版本；不能自动升级或继承进度。")
        return value


class DingTalkSource(VersionedSource):
    kind: Literal["dingtalk.attendance"] = "dingtalk.attendance"
    application_ref: Ref
    people_scope: Literal["all", "selected"] = "all"
    user_ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(default_factory=list, max_length=5000)
    window: Literal["previous_day", "lookback", "fixed"] = "previous_day"
    lookback_days: int = Field(default=2, ge=1, le=7, strict=True)
    date_from: date | None = None
    date_to: date | None = None
    # DingTalk first release uses China standard time; no host tzdata dependency.
    timezone: Literal["Asia/Shanghai"] = "Asia/Shanghai"

    @model_validator(mode="after")
    def consistent(self):
        if self.people_scope == "selected" and not self.user_ids:
            raise ValueError("指定人员范围不能为空。")
        if self.people_scope == "all" and self.user_ids:
            raise ValueError("全部人员模式不接受指定人员。")
        if len(self.user_ids) != len(set(self.user_ids)):
            raise ValueError("人员标识重复。")
        if self.window == "fixed":
            if not self.date_from or not self.date_to or not 0 <= (self.date_to - self.date_from).days <= 6:
                raise ValueError("固定日期窗口须为一至七天。")
        elif self.date_from or self.date_to:
            raise ValueError("动态窗口不接受固定日期。")
        return self






class QueryParameter(Contract):
    name: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")]
    type: Literal["string", "integer", "number", "boolean", "date"] = "string"
    value: Annotated[str, StringConstraints(strict=True, max_length=4000, strip_whitespace=False)] | Annotated[int, Field(strict=True)] | Annotated[bool, Field(strict=True)] | None


class QueryColumn(Contract):
    name: Identifier
    type: Literal["integer", "decimal", "number", "boolean", "text", "date", "timestamp"]
    nullable: bool = Field(default=False, strict=True)
    max_length: int = Field(default=2048, ge=1, le=4000, strict=True)


class SourceQuery(Contract):
    sql: str = Field(min_length=1, max_length=32000)
    parameters: list[QueryParameter] = Field(default_factory=list, max_length=50)
    result_columns: list[QueryColumn] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def distinct_names(self):
        for items in (self.parameters, self.result_columns):
            if len(items) != len({item.name.casefold() for item in items}):
                raise ValueError("SQL参数名或结果字段名不能重复。")
        return self


class DatabaseSource(VersionedSource):
    kind: Literal["database.reader"] = "database.reader"
    connection_ref: Ref
    namespace: Identifier | None = None
    table: Identifier | None = None
    query: SourceQuery | None = None
    columns: list[Identifier] = Field(min_length=1, max_length=128)
    mode: Literal["full", "incremental"] = "full"
    key_fields: list[Identifier] = Field(min_length=1, max_length=8)
    cursor_fields: list[Identifier] = Field(default_factory=list, max_length=8)
    batch_size: int = Field(default=500, ge=1, le=1000, strict=True)
    schema_fingerprint: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    naive_utc_offset_minutes: int = Field(default=480, ge=-720, le=840, strict=True)
    acknowledge_polling_limits: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def cursor_contract(self):
        if self.query is None and self.table is None:
            raise ValueError("表读取必须选择来源表。")
        if self.query is not None:
            if self.table is not None or self.namespace is not None:
                raise ValueError("SQL读取不能混入表读取配置。")
            if not self.query.result_columns or not set(self.columns) <= {c.name for c in self.query.result_columns}:
                raise ValueError("SQL读取必须确认完整结果类型，且读取字段存在于结果中。")
        if any(len(v) != len({name.casefold() for name in v}) for v in (self.columns, self.key_fields, self.cursor_fields)):
            raise ValueError("字段重复。")
        if not set(self.key_fields + self.cursor_fields) <= set(self.columns):
            raise ValueError("唯一键与增量字段必须包含在读取字段中。")
        if self.mode == "incremental" and (not self.cursor_fields or not set(self.key_fields) <= set(self.cursor_fields)):
            raise ValueError("增量复合游标必须包含唯一键。")
        if self.mode == "full" and self.cursor_fields:
            raise ValueError("全量模式不使用增量游标。")
        return self

    @model_serializer(mode="wrap")
    def stable_query_contract(self, handler):
        value = handler(self)
        if self.query is None:
            value.pop("query", None)
        return value


Source = Annotated[DingTalkSource | DatabaseSource, Field(discriminator="kind")]


class Execution(Contract):
    lifecycle: Literal["finite"] = "finite"
    invocation: Literal["manual", "schedule"] = "manual"
    interval_seconds: int | None = Field(default=None, ge=60, le=604800, strict=True)
    daily_at: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")

    @model_serializer(mode="wrap")
    def stable_contract(self, handler):
        value = handler(self)
        if self.daily_at is None:
            value.pop("daily_at", None)
        return value

    @model_validator(mode="after")
    def consistent(self):
        if self.invocation == "schedule" and (self.interval_seconds is None) == (self.daily_at is None):
            raise ValueError("计划执行须选择间隔轮询或每日定时之一。")
        if self.invocation != "schedule" and (self.interval_seconds is not None or self.daily_at is not None):
            raise ValueError("非计划任务不接受间隔或每日时间。")
        return self


class Sink(Contract):
    connection_ref: Ref
    table: Identifier
    write_mode: Literal["preserve_existing", "upsert", "deduplicated_insert"] = "preserve_existing"
    table_schema: TableSchema | None = None


class TaskDefinition(Contract):
    name: str = Field(min_length=1, max_length=100)
    source: Source
    execution: Execution = Field(default_factory=Execution)
    sink: Sink

    @model_validator(mode="after")
    def adapter_contract(self):
        if self.execution.lifecycle != "finite":
            raise ValueError("采集来源仅支持有限读取。")
        if isinstance(self.source, DingTalkSource):
            if self.sink.table_schema is not None:
                raise ValueError("钉钉使用固定目标结构，不接受通用目标字段覆盖。")
            if self.sink.table != "DingDingAttendanceRecordTable" or self.sink.write_mode != "preserve_existing":
                raise ValueError("钉钉必须保留现有 NX 读表契约。")
            if self.source.window == "fixed" and self.execution.invocation == "schedule":
                raise ValueError("固定历史窗口只允许手动补采。")
        elif self.sink.write_mode == "preserve_existing":
            raise ValueError("该写入模式仅用于现有钉钉表契约。")
        if isinstance(self.source, DatabaseSource):
            if not self.sink.table_schema or self.sink.table_schema.table != self.sink.table or self.sink.write_mode != "upsert":
                raise ValueError("数据库读取须配置目标字段并使用按主键更新模式。")
            if not {c.source_field for c in self.sink.table_schema.columns if not c.default_enabled} <= set(self.source.columns):
                raise ValueError("目标映射引用了未选择的来源字段。")
            if not self.sink.table_schema.key_columns() and not set(self.source.key_fields) <= {c.source_field for c in self.sink.table_schema.columns}:
                raise ValueError("来源唯一键必须保留到目标字段。")
        return self


def normalized_definition(value):
    """Compare legacy v1 defaults without rewriting historical releases or runs."""
    return TaskDefinition.model_validate(value).model_dump(mode="json")


