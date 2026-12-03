"""Secret-only rotation: immutable connection identity, atomic audit, no network I/O."""
import hmac
from copy import deepcopy
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import ConfigDict, Field, SecretStr, model_validator

from ..core.kingdee.source_reader import protect_secret
from .activity import activity
from .contracts import Contract, Ref
from .repository import CollectionConflict

Kind = Literal['applications', 'targets', 'databases']
POLICY = 'collection-resource-secret-v1'
REASONS = {'scheduled': '定期轮换', 'expired': '凭据失效', 'revoked': '凭据撤销或泄露', 'operator': '管理员更换'}


class Rotation(Contract):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=False)
    expected_revision: int = Field(ge=0, strict=True)
    resource_revision: int = Field(ge=1, strict=True)
    secret: SecretStr = Field(min_length=1, max_length=2048)
    secret_confirmation: SecretStr = Field(min_length=1, max_length=2048)
    reason: Literal['scheduled', 'expired', 'revoked', 'operator']
    confirm: bool = Field(default=False, strict=True)
    acknowledged_run_ids: list[Ref] = Field(default_factory=list, max_length=200)

    @model_validator(mode='after')
    def valid_secret(self):
        value = self.secret.get_secret_value()
        if not value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError('新凭据不能为空或包含控制字符。')
        if not hmac.compare_digest(value.encode(), self.secret_confirmation.get_secret_value().encode()):
            raise ValueError('两次输入的新凭据不一致。')
        if len(set(self.acknowledged_run_ids)) != len(self.acknowledged_run_ids):
            raise ValueError('中断记录确认不能重复。')
        return self


def secret_revision(item):
    return item.get('credential_revision', item.get('revision', 1) if item.get('protected_secret') else 0)


def rotatable(kind, item):
    return kind == 'applications' or kind in {'databases', 'targets'} and item.get('engine') != 'sqlite'


def resource_item(state, kind, identifier):
    if kind not in {'applications', 'targets', 'databases'}:
        raise ValueError('采集配置类型无效。')
    item = state.get(kind, {}).get(identifier)
    if not item:
        raise ValueError('采集配置不存在。')
    return item


def resource_identity(kind, item):
    fields = ('app_key', 'root_department_id') if kind == 'applications' else ('engine', 'host', 'port', 'username', 'database', 'file_path', 'tls', 'tls_ca', 'tls_mode', 'tls_server_name', 'ca_file')
    return {k: item[k] for k in fields if k in item}


def rotation_view(resources, state, kind, identifier, runs, *, history_offset=0):
    item = resource_item(state, kind, identifier)
    references = resources.references(state, kind, identifier)
    task_ids = [r for r in references if not r.startswith('checkpoint:')]
    tasks = [{'id': i, 'name': state['tasks'][i]['draft']['name'],
              'schedule_enabled': bool(state['tasks'][i].get('schedule_enabled')),
              'archived': bool(state['tasks'][i].get('archived'))} for i in task_ids]
    interrupted = [{'id': r['id'], 'task_id': r['task_id'], 'created_at': r.get('created_at')}
                   for r in runs if r['task_id'] in task_ids and r['status'] == 'interrupted']
    blockers = []
    if not rotatable(kind, item):
        blockers.append('SQLite不使用可轮换凭据。')
    if any(t['schedule_enabled'] for t in tasks):
        blockers.append('请先停用引用任务的采集计划。')
    if any(r['task_id'] in task_ids and r['status'] in {'queued', 'running', 'cancelling'} for r in runs):
        blockers.append('引用任务仍在排队、运行或停止中，请确认结束。')
    imported = state.get('legacy_import') or {}
    if imported.get('task_id') in task_ids and not imported.get('ownership_transferred'):
        blockers.append('导入的旧考勤配置尚未交接，不能更换复制的凭据。')
    history = [event for event in state.get('credential_audit', []) if event['kind'] == kind and event['resource_id'] == identifier]
    if len(state.get('credential_audit', [])) >= 10000:
        blockers.append('凭据审计已达10000项保留上限；需先制定审计归档方案，不自动删除历史。')
    return {'revision': state['revision'], 'resource_revision': item['revision'],
            'credential_revision': secret_revision(item), 'kind': kind, 'id': identifier,
            'name': item['name'], 'identity': resource_identity(kind, item), 'tasks': tasks,
            'checkpoint_count': sum(r.startswith('checkpoint:') for r in references),
            'interrupted_runs': interrupted, 'blockers': blockers, 'can_rotate': not blockers,
            'history_count': len(history), 'history': deepcopy(history[::-1][history_offset:history_offset+50]),
            'history_offset': history_offset, 'next_offset': history_offset+50 if history_offset+50 < len(history) else None, 'policy': POLICY}


def commit_rotation(resources, kind, identifier, body, actor, runs):
    activity.require_maintenance()
    body = Rotation.model_validate(body)
    if not body.confirm:
        raise ValueError('请明确确认替换凭据；不会自动恢复计划或重新采集。')
    def change(state):
        item = resource_item(state, kind, identifier)
        if item['revision'] != body.resource_revision:
            raise CollectionConflict('资源修订已变化，请重新打开轮换窗口。')
        view = rotation_view(resources, state, kind, identifier, runs)
        if view['blockers']:
            raise CollectionConflict('；'.join(view['blockers']))
        expected = {r['id'] for r in view['interrupted_runs']}
        if set(body.acknowledged_run_ids) != expected:
            raise CollectionConflict('请核对列出的中断执行及目标记录，再明确确认；不会自动重投。')
        value = body.secret.get_secret_value()
        try:
            old = protect_secret(item['protected_secret'], decrypt=True) if item.get('protected_secret') else ''
            if hmac.compare_digest(old.encode(), value.encode()):
                raise CollectionConflict('新凭据与当前凭据相同，无需轮换。')
            protected = protect_secret(value)
        except CollectionConflict:
            raise
        except Exception:  # noqa: BLE001 - sanitize secret-provider diagnostics
            raise ValueError('凭据保护不可用，未替换；请核对本机身份与配置。') from None
        event = {'id': uuid4().hex, 'kind': kind, 'resource_id': identifier, 'actor': actor,
                 'at': datetime.now(UTC).isoformat(), 'reason': body.reason,
                 'previous_resource_revision': item['revision'], 'resource_revision': item['revision'] + 1,
                 'previous_credential_revision': secret_revision(item), 'credential_revision': secret_revision(item) + 1,
                 'task_ids': [t['id'] for t in view['tasks']], 'acknowledged_run_ids': sorted(expected), 'policy': POLICY}
        item.update(protected_secret=protected, revision=event['resource_revision'], credential_revision=event['credential_revision'])
        state['credential_contract'] = 1
        state.setdefault('credential_audit', []).append(event)
        return {'event': event, 'network_verified': False, 'tasks_resumed': False, 'publications_changed': False}
    return resources._commit_maintenance(body.expected_revision, change)


def run_resource_snapshot(state, definition):
    source = definition.source
    kind, identifier = (('applications', source.application_ref) if source.kind == 'dingtalk.attendance'
                        else ('databases', source.connection_ref))
    def stamp(group, ref):
        item = resource_item(state, group, ref)
        return {'kind': group, 'id': ref, 'resource_revision': item['revision'],
                'credential_revision': secret_revision(item)}
    return {'policy': POLICY, 'configuration_revision': state['revision'],
            'source': stamp(kind, identifier), 'target': stamp('targets', definition.sink.connection_ref)}


def audit_page(state, kind=None, offset=0):
    events = [event for event in state.get('credential_audit', []) if kind is None or event['kind'] == kind]
    return {'revision': state['revision'], 'history_count': len(events),
            'history': deepcopy(events[::-1][offset:offset+50]), 'history_offset': offset,
            'next_offset': offset+50 if offset+50 < len(events) else None}
