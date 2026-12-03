"""Explicit retirement of obsolete MQTT metadata; never opens a source or target.

Only this offline migration understands the retired protocol. No subscriber,
network client or message decoder is retained. Archived settings are not live
configuration and are never replayed automatically.
"""
from copy import deepcopy
from datetime import UTC, datetime
import hashlib
import json
from uuid import uuid4

from .activity import activity
from .repository import CollectionConflict, KEY
from .retirement_inventory import metadata_inventory, _mqtt_task

SESSIONS_KEY = 'collection-mqtt-sessions-v1'
RUNS_KEY = 'collection-runs-v1'
PRINCIPALS_KEY = 'collection-principals-v1'
PROGRESS_KEY = 'collection-database-progress-v1'
PREFIX = 'collection-retired-mqtt-'
KEYS = (KEY, RUNS_KEY, SESSIONS_KEY, PRINCIPALS_KEY, PROGRESS_KEY)


def digest(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode()).hexdigest()


class MqttRetirement:
    def __init__(self, store):
        self.store = store

    def snapshot(self):
        return {key: self.store.setting(key) for key in KEYS}

    def preview(self):
        snapshot = self.snapshot()
        state = snapshot[KEY] or {'revision': 0, 'tasks': {}}
        inventory = metadata_inventory(state, runs=snapshot[RUNS_KEY] or [],
                                       sessions=snapshot[SESSIONS_KEY])['mqtt']
        count = sum(1 for item in (snapshot[PRINCIPALS_KEY] or {}).get('accounts', {}).values()
                    if any(g.get('kind') == 'brokers' or
                           g.get('kind') == 'tasks' and set(g.get('ids', ())) & set(inventory['tasks'])
                           for g in item.get('grants', ())))
        return {'fingerprint': digest(snapshot), 'mqtt': inventory,
                'affected_accounts': count,
                'has_retired_data': bool('brokers' in state or inventory['tasks'] or
                                         inventory['checkpoints'] or inventory['run_count'] or
                                         snapshot[SESSIONS_KEY] is not None or count or
                                         any(v.get('kind') == 'brokers' for v in state.get('credential_audit', [])) or
                                         any(k.startswith('brokers:') for k in state.get('resource_archive', {}))),
                'target_rows_deleted': False, 'credentials_revealed': False,
                'backup_mode': 'immutable_core_archive_same_transaction'}

    def apply(self, fingerprint, *, confirm, actor):
        if confirm is not True:
            raise ValueError('请确认退役范围与核心数据库内的不可变归档。')
        with activity.maintenance():
            before = self.snapshot()
            if digest(before) != fingerprint:
                raise CollectionConflict('退役范围已变化，请重新预览。')
            after = deepcopy(before)
            state = after[KEY] or {'schema': 1, 'revision': 0, 'tasks': {}}
            removed = {key for key, task in state.get('tasks', {}).items() if _mqtt_task(task)}
            state['tasks'] = {k: v for k, v in state.get('tasks', {}).items() if k not in removed}
            state.pop('brokers', None)
            if 'resource_archive' in state:
                state['resource_archive'] = {k: v for k, v in state['resource_archive'].items()
                                             if not k.startswith('brokers:')}
            if 'checkpoints' in state:
                state['checkpoints'] = {k: v for k, v in state['checkpoints'].items()
                    if v.get('editor', {}).get('kind') != 'mqtt.subscription'
                    and v.get('editor', {}).get('task_id') not in removed}
            if 'credential_audit' in state:
                state['credential_audit'] = [v for v in state['credential_audit'] if v.get('kind') != 'brokers']
            state['revision'] += 1
            state['mqtt_retirement_contract'] = 1
            after[KEY] = state
            if after[RUNS_KEY] is not None:
                after[RUNS_KEY] = [run for run in after[RUNS_KEY] if run.get('task_id') not in removed
                                 and run.get('adapter', {}).get('id') != 'mqtt.subscription']
            after[SESSIONS_KEY] = None
            if after[PROGRESS_KEY] is not None:
                after[PROGRESS_KEY] = {k: v for k, v in after[PROGRESS_KEY].items() if k not in removed}
            principals = after[PRINCIPALS_KEY]
            affected = []
            if principals is not None:
                for identifier, account in principals.get('accounts', {}).items():
                    grants = []
                    for grant in account.get('grants', []):
                        if grant.get('kind') == 'brokers':
                            continue
                        value = deepcopy(grant)
                        if value.get('kind') == 'tasks':
                            value['ids'] = [i for i in value.get('ids', []) if i not in removed]
                        if value.get('ids'):
                            grants.append(value)
                    if grants != account.get('grants', []):
                        account['grants'] = grants
                        account['version'] += 1
                        affected.append(identifier)
                if affected:
                    principals['revision'] += 1
                    audit = principals.setdefault('audit', [])
                    if len(audit) >= 10000:
                        raise CollectionConflict('授权审计达到容量限制，请先归档审计后清理。')
                    audit.append({'at': datetime.now(UTC).isoformat(), 'actor': actor,
                                  'action': 'retire_protocol', 'principal_id': ','.join(affected),
                                  'revision': principals['revision']})
            # No silent no-op archives or artificial configuration revisions.
            if not self.preview()['has_retired_data']:
                raise ValueError('没有需要退役的MQTT配置。')
            identifier = uuid4().hex
            evidence = {'schema': 1, 'at': datetime.now(UTC).isoformat(), 'actor': actor,
                        'fingerprint': fingerprint, 'settings': before,
                        'removed_task_ids': sorted(removed), 'revoked_account_ids': affected,
                        'target_rows_deleted': False}
            try:
                self.store.compare_and_archive_settings(before, after, PREFIX + identifier, evidence)
            except ValueError as error:
                raise CollectionConflict(str(error)) from None
            return {'archive_id': identifier, 'revision': state['revision'],
                    'removed_task_count': len(removed), 'revoked_account_count': len(affected),
                    'target_rows_deleted': False, 'automatic_restore': False}
