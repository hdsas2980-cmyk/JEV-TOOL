"""Typed destination metadata. It describes a sink, never a source protocol."""
import hashlib
import json
from typing import Annotated, Literal, Protocol

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)

from .field_values import project_scalar


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")]

Name = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z][A-Za-z0-9_]*$")]
RESERVED_TABLES = {"dingdingattendancerecordtable", "sysobjects", "syscolumns"}
INTERNAL = ("_jev_event_key", "_jev_payload_hash", "_jev_collected_at")


class Column(Contract):
    name: Name
    source_field: Identifier
    type: Literal["text", "integer", "decimal", "boolean", "timestamp"] = "text"
    nullable: bool = Field(default=False, strict=True)
    max_length: int | None = Field(default=None, ge=1, le=2048, strict=True)

    unique_key: bool = Field(default=False, strict=True)
    conversion: Literal["strict", "coerce"] = "strict"
    default_enabled: bool = Field(default=False, strict=True)
    default_value: Annotated[str, StringConstraints(strict=True, strip_whitespace=False, max_length=2048)] | StrictBool | StrictInt | StrictFloat | None = None

    @model_serializer(mode="wrap")
    def stable_contract(self, handler):
        value = handler(self)
        # Preserve old fingerprints/publications when new features are unused.
        if not self.unique_key:
            value.pop("unique_key", None)
        if self.conversion == "strict":
            value.pop("conversion", None)
        if not self.default_enabled:
            value.pop("default_enabled", None)
            value.pop("default_value", None)
        return value

    @model_validator(mode="after")
    def length(self):
        if self.type == "text":
            if self.max_length is None:
                self.max_length = 255
        elif self.max_length is not None:
            raise ValueError("只有文本字段接受长度设置。")
        if not self.default_enabled and self.default_value is not None:
            raise ValueError("填写默认值须显式启用默认值选项。")
        if self.default_enabled and self.default_value is None:
            raise ValueError("空值不需要默认值，请直接启用允许空值。")
        if self.default_enabled and type(self.default_value) is int and abs(self.default_value) > 2**53 - 1:
            raise ValueError("超大整数默认值须使用数字文本并启用显式转换，避免Web精度损失。")
        if self.unique_key and (self.nullable or self.default_enabled):
            raise ValueError("目标唯一键不能允许空值或使用默认值，避免不同来源被合并。")
        if self.default_enabled:
            project_scalar(self, None)
        return self


class ScalarTransform(Protocol):
    """Reserved code-only hook. No plugin resolution or task-configured callables."""

    def __call__(self, target_name: str, value: object, /) -> object: ...


class TableSchema(Contract):
    table: Name
    columns: list[Column] = Field(min_length=1, max_length=64)

    @field_validator("table")
    @classmethod
    def isolated_table(cls, value):
        if value.casefold() in RESERVED_TABLES or value.casefold().startswith(("jev_", "sqlite_", "sys")):
            raise ValueError("通用采集不能占用系统表或现有钉钉表。")
        return value

    @model_validator(mode="after")
    def unique_columns(self):
        names = [c.name.casefold() for c in self.columns]
        if len(set(names)) != len(names):
            raise ValueError("目标字段名称重复（忽略大小写）。")
        if sum(c.max_length or 0 for c in self.columns) > 8192:
            raise ValueError("单表文本字段声明总长度最多8192字符。")
        keys = self.key_columns()
        if len(keys) > 8:
            raise ValueError("目标唯一键最多8个字段。")
        # SQL Server 2012 uses 900 bytes; utf8mb4 needs up to 4 bytes per char.
        # A portable bound prevents accepting a mapping that cannot be indexed.
        size = sum(c.max_length * 4 if c.type == "text" else 40 if c.type == "timestamp"
                   else 13 if c.type == "decimal" else 8 for c in keys)
        if size > 900:
            raise ValueError("目标唯一键最大声明长度超过跨数据库900字节上限，请缩短文本键或改用数值键。")
        return self

    def key_columns(self):
        return [column for column in self.columns if column.unique_key]

    def fingerprint(self):
        return hashlib.sha256(json.dumps(self.model_dump(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def project(self, row, *, transform: ScalarTransform | None = None):
        if transform is None:
            return [project_scalar(column, row.get(column.source_field)) for column in self.columns]
        # Future deterministic transforms must still pass all final type/length checks.
        return [project_scalar(c, transform(c.name, row.get(c.source_field))) for c in self.columns]
