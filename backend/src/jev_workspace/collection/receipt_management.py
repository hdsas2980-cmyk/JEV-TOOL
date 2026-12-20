"""Admin receipt inspection and non-destructive archival, never idempotency reset."""
import json
import re
from copy import deepcopy
from hashlib import sha256

from fastapi import HTTPException

from .domains import SOURCES, run_kind
from .principals import require_owner
from .public_runs import ACTIVE, PREFIX, snapshot
from .repository import CollectionConflict

TERMINAL = {'completed', 'cancelled', 'failed', 'rejected', 'interrupted'}
RETENTION = '永久保留；归档仅作整理标记，不删除回执、不释放防重键，也不自动重新执行。'


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{32}', value):
        raise ValueError('回执编号须为32位小写十六进制运行编号。')
    return value


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def load(service, run_id):
    value = service.store.setting(PREFIX + identifier(run_id))
    if value is None:
        raise HTTPException(404, '接口回执不存在。')
    return validate_receipt(value, run_id)


def validate_receipt(value, run_id):
    if (not isinstance(value, dict) or not isinstance(value.get('run'), dict)
            or value['run'].get('id') != run_id or value['run'].get('status') not in ACTIVE | TERMINAL
            or not isinstance(value.get('actor'), dict) or not isinstance(value.get('task_id'), str)
            or type(value.get('version')) is not int or value['version'] < 1):
        raise ValueError('回执完整性校验失败，不能维护。')
    return value


def present(service, value):
    run = snapshot(service, value)
    run = {k: deepcopy(v) for k, v in run.items() if k in {
        'id', 'task_id', 'version', 'trigger', 'status', 'created_at', 'started_at',
        'finished_at', 'result', 'message', 'provider_error'}}
    return {'run': run, 'task_id': value['task_id'], 'version': value['version'],
            'caller': {k: value.get('actor', {}).get(k) for k in ('username', 'role', 'principal_id')},
            'archive': deepcopy(value.get('archive')), 'fingerprint': fingerprint(value),
            'can_archive': not value.get('archive') and run['id'] not in service._jobs and run['status'] in TERMINAL,
            'target_review_required': run['status'] == 'interrupted'}


def page(service, actor, *, after=None, run_id=None, domain=None):
    require_owner(actor)
    if after and run_id:
        raise ValueError('精确查询不能同时指定分页游标。')
    with service._lock:
        if run_id:
            values = [load(service, run_id)]
            next_after = None
        else:
            rows = service.store.settings_page(PREFIX, after=PREFIX + identifier(after) if after else '', limit=51)
            values = [validate_receipt(row['value'], row['name'][len(PREFIX):]) for row in rows[:50]]
            next_after = rows[49]['name'][len(PREFIX):] if len(rows) > 50 else None
        if domain:
            tasks = service.resources.read()['tasks']
            values = [v for v in values if run_kind({**v['run'], 'task_id': v['task_id'],
                      'version': v['version']}, tasks) == SOURCES[domain]]
        return {'items': [present(service, v) for v in values], 'next_after': next_after,
                'retention': RETENTION, 'order': 'run_id_ascending', 'page_size': 50}


def detail(service, actor, run_id):
    require_owner(actor)
    with service._lock:
        return present(service, load(service, run_id)) | {'retention': RETENTION}


def archive(service, actor, run_id, expected, *, confirm, note, target_reviewed=False):
    require_owner(actor)
    if confirm is not True or not isinstance(note, str) or not 1 <= len(note.strip()) <= 200:
        raise ValueError('请填写1至200字归档备注并明确确认；不会删除回执或允许重投。')
    from .activity import activity
    from .service import timestamp
    with activity.work('collection'), service._lock:
        before = load(service, run_id)
        if expected != fingerprint(before):
            raise CollectionConflict('回执已变化，请刷新详情并重新确认。')
        shown = present(service, before)
        if before.get('archive'):
            raise CollectionConflict('该回执已归档，防重记录仍保留。')
        if not shown['can_archive']:
            raise CollectionConflict('回执仍在执行或状态无法确认，不能归档；请先停止并核对。')
        if shown['target_review_required'] and target_reviewed is not True:
            raise ValueError('中断回执必须先核对目标数据；归档不代表执行成功或未写入。')
        after = deepcopy(before)
        after['archive'] = {'at': timestamp(), 'actor': actor.username, 'note': note.strip(),
                            'target_reviewed': bool(target_reviewed), 'observed_status': shown['run']['status']}
        try:
            service.store.compare_and_put_setting(PREFIX + run_id, before, after)
        except ValueError:
            raise CollectionConflict('回执已被其他操作修改，归档未提交；请重新读取。') from None
        return present(service, after) | {'retention': RETENTION, 'history_deleted': False, 'new_dispatch_started': False}
