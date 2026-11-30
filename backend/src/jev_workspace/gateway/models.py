"""Validated gateway configuration contracts; no DBAPI/Java runtime dependency."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SourceInput(Strict):
    name: str = Field(min_length=1, max_length=80)
    driver: Literal["sqlserver", "mysql", "sqlite"] = "sqlserver"
    host: str = Field(default="", max_length=200, pattern=r"^[A-Za-z0-9_.\\-]*$")
    port: int = Field(default=1433, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=128)
    username: str = Field(default="", max_length=128)
    password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(default="", max_length=512)
    tls_ca: str = Field(default="", max_length=500)
    allow_writes: bool = False
    description: str = Field(default="", max_length=500)
    version: int | None = None


class Parameter(Strict):
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
    type: Literal["string", "integer", "number", "boolean", "date", "array_string", "array_integer", "array_number", "array_date"] = "string"
    required: bool = True
    description: str = Field(default="", max_length=200)
    default: Annotated[str, StringConstraints(strip_whitespace=False)] | int | float | bool | list | None = None

    @model_validator(mode="after")
    def valid_default(self):
        if self.type.startswith("array_"):
            if self.default is None and not self.required:
                raise ValueError("可选数组必须配置非空默认值；否则请设为必填。")
            if self.default is not None:
                from .arrays import validate_array
                from .sql import GatewayError
                try:
                    validate_array(self.name, self.type, self.default)
                except GatewayError as exc:
                    raise ValueError(exc.message) from None
            return self
        if self.default is None:
            return self
        allowed = {"string": (str,), "integer": (int,), "number": (int, float), "boolean": (bool,), "date": (str,)}
        if type(self.default) not in allowed[self.type]:
            raise ValueError(f"参数 {self.name} 的默认值与类型不符。")
        if self.type == "integer" and abs(self.default) > 2**53 - 1:
            raise ValueError("整数默认值须在JavaScript安全整数范围内；超大整数请作为文本参数。")
        from .sql import GatewayError, parameter_values
        try:
            parameter_values([self.model_dump()], {}, (self.name,))
        except GatewayError as exc:
            raise ValueError(exc.message) from None
        return self


class DynamicCondition(Strict):
    parameter: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
    field: str = Field(
        min_length=1,
        max_length=260,
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*){0,2}$",
    )
    operator: Literal["=", "<>", ">", ">=", "<", "<=", "LIKE", "IN", "NOT IN"] = "="


class ResultField(Strict):
    source: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
    target: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


class EndpointInput(Strict):
    name: str = Field(min_length=1, max_length=80)
    path: str = Field(min_length=1, max_length=150, pattern=r"^[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+){0,5}$")
    method: Literal["GET", "POST"] = "GET"
    request_format: Literal["json", "form"] = "json"
    group_id: str = Field(default="default", max_length=64)
    source_id: str = Field(min_length=1, max_length=64)
    sql: str = Field(min_length=1, max_length=32000)
    mode: Literal["query", "command"] = "query"
    multiple_queries: bool = False
    private: bool = True
    max_rows: int = Field(default=200, ge=1, le=1000)
    parameters: list[Parameter] = Field(default_factory=list, max_length=50)
    conditions: list[DynamicCondition] = Field(default_factory=list, max_length=20)
    result_fields: list[ResultField] = Field(default_factory=list, max_length=100)
    cache_ttl_seconds: int = Field(default=0, ge=0, le=300)
    failure_alert_threshold: int = Field(default=0, ge=0, le=20)
    description: str = Field(default="", max_length=1000)
    version: int | None = None

    @model_validator(mode="after")
    def query_option_only(self):
        if self.multiple_queries and self.mode != "query":
            raise ValueError("同源多查询不能与写入事务混用。")
        if self.result_fields and self.multiple_queries:
            raise ValueError("结构化结果字段映射仅支持单查询。")
        if (self.result_fields or self.cache_ttl_seconds) and self.mode != "query":
            raise ValueError("结果字段映射和响应缓存仅支持只读查询。")
        if len({item.parameter for item in self.conditions}) != len(self.conditions):
            raise ValueError("每个参数只能配置一条动态条件。")
        if len({item.target for item in self.result_fields}) != len(self.result_fields):
            raise ValueError("结果字段映射的响应字段名不能重复。")
        return self


class GroupInput(Strict):
    name: str = Field(min_length=1, max_length=60)
    version: int | None = None


class AppInput(Strict):
    password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(default="", max_length=256)
    name: str = Field(min_length=1, max_length=80)
    groups: list[str] = Field(default_factory=list, max_length=100)
    enabled: bool = True
    rate_limit_per_minute: int = Field(default=0, ge=0, le=6000)
    rate_limit_burst: int = Field(default=10, ge=1, le=1000)
    description: str = Field(default="", max_length=500)
    version: int | None = None

    @model_validator(mode="after")
    def valid_login_password(self):
        if self.password:
            from jev_workspace.security import validate_password
            validate_password(self.password)
        return self


class AccessPolicyInput(Strict):
    enabled: bool = False
    allow_cidrs: list[str] = Field(default_factory=list, max_length=100)
    deny_cidrs: list[str] = Field(default_factory=list, max_length=100)
    version: int | None = None

    @model_validator(mode="after")
    def valid_networks(self):
        from .access import canonical_networks

        self.allow_cidrs = canonical_networks(self.allow_cidrs)
        self.deny_cidrs = canonical_networks(self.deny_cidrs)
        if self.enabled and not self.allow_cidrs and not self.deny_cidrs:
            raise ValueError("启用IP策略时至少填写一个允许或拒绝网段。")
        return self


class PreviewInput(Strict):
    endpoint: EndpointInput
    values: dict = Field(default_factory=dict)
    confirm_write: bool = False


class ParseInput(Strict):
    sql: str = Field(min_length=1, max_length=32000)
    mode: Literal["query", "command"] = "query"
    multiple_queries: bool = False
    conditions: list[DynamicCondition] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def query_option_only(self):
        if self.multiple_queries and self.mode != "query":
            raise ValueError("同源多查询不能与写入事务混用。")
        return self


class StateInput(Strict):
    enabled: bool
    version: int


class VersionInput(Strict):
    version: int


class ImportInput(Strict):
    format: Literal["jev-gateway-v1"]
    note: str = Field(default="", max_length=500)
    endpoints: list[EndpointInput] = Field(min_length=1, max_length=100)


class ImportMappingInput(Strict):
    payload: ImportInput
    source_map: dict[str, str] = Field(max_length=100)
    group_map: dict[str, str] = Field(max_length=100)
    preview_token: str = Field(default="", max_length=64)


class AppPasswordInput(Strict):
    version: int = Field(ge=1)
    password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(min_length=8, max_length=256)
    confirmation: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(min_length=8, max_length=256)

    @model_validator(mode="after")
    def valid_replacement_password(self):
        from jev_workspace.security import validate_password
        validate_password(self.password)
        return self
