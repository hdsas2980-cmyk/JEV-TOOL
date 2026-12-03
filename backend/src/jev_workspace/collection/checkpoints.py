"""Bounded editor checkpoints, deliberately not executable TaskDefinitions."""
import json
from typing import Annotated, Literal

from pydantic import (
    Field,
    StringConstraints,
    TypeAdapter,
    model_serializer,
    model_validator,
)

from .contracts import Contract, Ref

Text = Annotated[str, StringConstraints(strict=True, max_length=32000)]
COMMON = {'name', 'connection_ref'}
FIELDS = {
    'dingtalk.attendance': COMMON | {'application_ref', 'people_scope', 'user_ids', 'window',
        'lookback_days', 'date_from', 'date_to', 'invocation', 'interval_seconds', 'schedule_kind', 'daily_at', 'target_table'},
    'database.reader': {'name', 'source_ref', 'namespace', 'source_table', 'key_fields', 'mode',
        'watermark', 'batch_size', 'naive_utc_offset_minutes', 'invocation', 'interval_seconds', 'schedule_kind', 'daily_at',
        'target_ref', 'target_table', 'acknowledge_polling_limits', 'read_method', 'sql', 'sql_parameters', 'sql_result_columns'},
}


class EditorColumn(Contract):
    name: Text = ''
    source_field: Text = ''
    type: Literal['text', 'integer', 'decimal', 'boolean', 'timestamp'] = 'text'
    max_length: Text = ''
    nullable: bool = Field(default=False, strict=True)
    unique_key: bool = Field(default=False, strict=True)
    conversion: Literal['strict', 'coerce'] = 'strict'
    default_enabled: bool = Field(default=False, strict=True)
    default_value: Annotated[str, StringConstraints(strict=True, strip_whitespace=False, max_length=8192)] = ''


    @model_serializer(mode="wrap")
    def legacy_keys(self, handler):
        value = handler(self)
        if not self.unique_key:
            value.pop("unique_key", None)
        return value


class EditorCheckpoint(Contract):
    kind: Literal['dingtalk.attendance', 'database.reader']
    values: dict[str, Text | bool] = Field(default_factory=dict, max_length=28)
    columns: list[EditorColumn] = Field(default_factory=list, max_length=64)
    source_columns: list[Annotated[str, StringConstraints(max_length=128)]] = Field(default_factory=list, max_length=128)
    task_id: Ref | None = None
    base_draft_revision: int | None = Field(default=None, ge=1, strict=True)

    @model_validator(mode='after')
    def bounded_editor_state(self):
        if set(self.values) - FIELDS[self.kind]:
            raise ValueError('暂存只允许该来源的编辑字段，不接受连接凭据或原始业务消息。')
        query_editor = self.values.get('read_method') == 'sql'
        if any(key in self.values for key in ('sql','sql_parameters','sql_result_columns')) and not query_editor:
            raise ValueError('SQL编辑暂存须明确选择SQL读取方式。')
        if query_editor and (self.kind != 'database.reader' or self.values.get('source_table') or self.values.get('namespace')):
            raise ValueError('SQL编辑暂存不能混用表读取或其他来源配置。')
        if not query_editor and len(self.source_columns)>64:
            raise ValueError('表读取暂存最多64个字段。')
        for name, value in self.values.items():
            if name == 'acknowledge_polling_limits':
                if not isinstance(value, bool):
                    raise ValueError('轮询确认必须为布尔值。')
            elif not isinstance(value, str):
                raise ValueError('编辑字段必须为文本。')
            if isinstance(value,str) and name != 'sql' and len(value)>16384:
                raise ValueError('非SQL编辑字段不能超过16384字符。')
            if name.endswith('_ref') and value:
                TypeAdapter(Ref).validate_python(value)
        if len(self.values.get('name', '')) > 100:
            raise ValueError('任务名称不能超过100字。')
        if bool(self.task_id) != (self.base_draft_revision is not None):
            raise ValueError('编辑既有任务必须携带草稿修订。')
        if self.kind == 'dingtalk.attendance' and (self.columns or self.source_columns):
            raise ValueError('钉钉使用固定字段契约。')
        if len(json.dumps(self.model_dump(), ensure_ascii=False).encode('utf-8')) > 65536:
            raise ValueError('编辑暂存不能超过64KiB。')
        return self


def checkpoint_reference(checkpoint, resource_kind):
    values = checkpoint['values']
    field = {'applications': 'application_ref',
             'databases': 'source_ref', 'targets': 'target_ref' if checkpoint['kind'] == 'database.reader' else 'connection_ref'}[resource_kind]
    return values.get(field)
