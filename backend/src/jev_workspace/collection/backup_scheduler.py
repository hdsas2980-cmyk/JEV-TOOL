"""Web-owned collection backup policy and bounded single-job scheduler."""
import os
import re
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, RLock, Thread
from uuid import uuid4

from pydantic import Field, model_validator

from .activity import CollectionBusy
from .backup_pairs import create_pair, require_binding, target_bindings, verify_pair
from .contracts import Contract, Ref
from .principals import require_owner
from .repository import CollectionConflict
from .resources import Resources
from .scheduling import next_due

RUNS_KEY = 'collection-backup-runs-v1'
SCOPE_NOTICE = ('每组包含核心库、选定目标库全部表、加密主机配置与账户身份。备份期间暂停接受JEV采集写入；'
                '不冻结其他模块或外部写入，不是跨库同一事务快照。其他目标与缓存不包含，恢复必须停服并逐库配对核对。')


class BackupDefinition(Contract):
    target_ids: list[Ref] = Field(default_factory=list, max_length=20)
    interval_hours: int | None = Field(default=24, ge=1, le=168, strict=True)
    daily_at: str | None = Field(default=None, pattern=r'^(?:[01][0-9]|2[0-3]):[0-5][0-9]$')

    @model_validator(mode='after')
    def valid(self):
        if len(set(self.target_ids)) != len(self.target_ids):
            raise ValueError('备份目标不能重复。')
        if (self.interval_hours is None) == (self.daily_at is None):
            raise ValueError('选择间隔或每日备份时刻之一。')
        return self

    def execution(self):
        return {'invocation': 'schedule', 'daily_at': self.daily_at} if self.daily_at else {
            'invocation': 'schedule', 'interval_seconds': self.interval_hours * 3600}


def policy(state):
    value = state.get('backup_policy')
    if value is None:
        return {'revision': 0, 'enabled': False, 'definition': BackupDefinition().model_dump(), 'target_bindings': {}}
    if (not isinstance(value, dict) or type(value.get('revision')) is not int or value['revision'] < 1
            or type(value.get('enabled')) is not bool or not isinstance(value.get('target_bindings'), dict)):
        raise ValueError('备份计划合同无效，请核对核心库，未启用自动备份。')
    checked = BackupDefinition.model_validate(value['definition'])
    if (set(checked.target_ids) != set(value['target_bindings'])
            or any(not isinstance(v, str) or not re.fullmatch(r'[a-f0-9]{64}', v) for v in value['target_bindings'].values())):
        raise ValueError('备份计划目标与绑定不一致。')
    return deepcopy(value)


class CollectionBackups:
    def __init__(self, store, root):
        self.store, self.root = store, Path(root).resolve()
        self.resources = Resources(store)
        self._lock = RLock()
        self._stop = Event()
        self._thread = None
        self._job = None
        self._closed = False
        self._due = None
        self._revision = None
        self._error = ''
        rows = store.setting(RUNS_KEY) or []
        changed = False
        for row in rows:
            if row.get('status') in {'queued', 'running'}:
                row.update(status='interrupted', message='上次服务退出时备份未确认完成，请检查备份组；不会自动重试。')
                changed = True
        if changed:
            store.put_setting(RUNS_KEY, rows)
        try:
            if policy(self.resources.read())['enabled']:
                self._ensure_scheduler()
        except ValueError:
            self._error = '备份计划无法读取，未启用；请核对核心库配置。'

    def read(self, actor):
        require_owner(actor)
        with self._lock:
            self._flush_pending()
            state = self.resources.read()
            saved = policy(state)
            binding_error = ''
            try:
                require_binding(state, saved)
            except ValueError as error:
                binding_error = str(error)
            return {'revision': state['revision'], 'policy': saved,
                    'targets': [{'id': v['id'], 'name': v['name'], 'engine': v['engine'], 'database': v.get('database', 'JEV_SC')}
                                for v in state.get('targets', {}).values()],
                    'next_due': self._due.isoformat() if self._due else None,
                    'running': self._job is not None and self._job.is_alive(),
                    'runs': list(reversed(self.store.setting(RUNS_KEY) or [])),
                    'binding_error': binding_error, 'scheduler_error': self._error,
                    'supported': os.name == 'nt', 'scope': SCOPE_NOTICE,
                    'requirements': 'MySQL需要本机mysqldump工具；SQL Server需要本机可读取服务器原生备份路径，当前不自动拉取远程服务器备份文件。',
                    'retention': '备份文件长期保留，不自动删除；显示最近50次运行。配置封套仅支持原Windows账户解密。'}

    def save(self, revision, definition, actor):
        require_owner(actor)
        checked = BackupDefinition.model_validate(definition)
        with self._lock:
            self._available()
            def change(state):
                previous = policy(state)
                item = {'revision': previous['revision'] + 1, 'enabled': False,
                        'definition': checked.model_dump(), 'target_bindings': target_bindings(state, checked.target_ids)}
                state['backup_policy'] = item
                state['target_backup_contract'] = 1
                return item
            result = self.resources._change(revision, change)
            self._due = self._revision = None
            self._error = ''
            return result

    def enable(self, revision, enabled, confirm, actor):
        require_owner(actor)
        if type(enabled) is not bool or confirm is not True:
            raise ValueError('请明确确认备份计划启停。')
        with self._lock:
            self._available()
            def change(state):
                saved = policy(state)
                if saved['revision'] == 0:
                    raise ValueError('请先保存备份范围。')
                if enabled:
                    if os.name != 'nt':
                        raise ValueError('当前平台不支持安全配置封套，不能启用配对备份。')
                    require_binding(state, saved)
                saved['enabled'] = enabled
                saved['revision'] += 1
                state['backup_policy'] = saved
                state['target_backup_contract'] = 1
                return saved
            result = self.resources._change(revision, change)
            self._revision = result['item']['revision']
            self._due = next_due(BackupDefinition.model_validate(result['item']['definition']).execution(), datetime.now(UTC)) if enabled else None
            self._error = ''
            if enabled:
                self._ensure_scheduler()
            return result

    def _available(self):
        self._flush_pending()
        if getattr(self, '_pending_run', None) is not None:
            raise CollectionConflict('上次备份结果尚未写入核心库，请恢复核心库后刷新，禁止重复启动。')
        if self._closed or self._stop.is_set():
            raise CollectionConflict('服务正在停止，不能开始备份或修改计划。')
        if self._job is not None and self._job.is_alive():
            raise CollectionConflict('已有配对备份执行中，请等待结果后再修改或启动。')

    def _flush_pending(self):
        pending = getattr(self, '_pending_run', None)
        if pending is not None:
            try:
                self._write_run(pending)
            except Exception:  # noqa: BLE001 - preserve result and block duplicate work during storage outage
                self._error = '备份结果尚未写入核心库，已阻止后续备份；恢复核心库后刷新重试登记，不重做备份。'
            else:
                self._pending_run = None
                self._error = ''

    def _write_run(self, item):
        rows = self.store.setting(RUNS_KEY) or []
        rows = [r for r in rows if r['id'] != item['id']]
        rows.append(deepcopy(item))
        self.store.put_setting(RUNS_KEY, rows[-50:])

    def start(self, revision, confirm, actor, *, trigger='manual'):
        require_owner(actor)
        if confirm is not True:
            raise ValueError('请确认整组备份范围和恢复限制。')
        with self._lock:
            return self._start(revision, trigger)

    def _start(self, revision, trigger):
        self._available()
        if os.name != 'nt':
            raise ValueError('当前平台不支持安全配置封套，未创建备份。')
        state = self.resources.read()
        if state['revision'] != revision:
            raise CollectionConflict('备份配置已变化，请刷新后开始。')
        saved = policy(state)
        require_binding(state, saved)
        if saved['revision'] == 0:
            raise ValueError('请先保存备份计划。')
        run = {'id': uuid4().hex, 'trigger': trigger, 'policy_revision': saved['revision'],
               'target_ids': saved['definition']['target_ids'], 'status': 'queued',
               'created_at': datetime.now(UTC).isoformat()}
        self._write_run(run)
        self._job = Thread(target=self._execute, args=(deepcopy(run), revision, saved), name='jev-collection-backup-work', daemon=True)
        try:
            self._job.start()
        except Exception:  # noqa: BLE001 - native failures must not leak credentials or stop business service
            run.update(status='failed', message='备份无法启动，未排队重试。')
            self._write_run(run)
            raise ValueError('备份无法启动，请稍后重试。') from None
        return deepcopy(run)

    def _execute(self, run, revision, saved):
        try:
            with self._lock:
                run['status'] = 'running'
                self._write_run(run)
            result = create_pair(self.store, self.root, revision, saved, reason='collection-pair-' + run['trigger'])
            run.update(status='completed', result=result, message='整组备份已校验；未执行恢复。')
        except CollectionBusy:
            run.update(status='skipped', message='存在采集或配置操作，本次未取得维护时段；下个计划时刻再检查，不强停任务。')
        except CollectionConflict as error:
            run.update(status='failed', message=str(error))
        except Exception:  # noqa: BLE001 - native failures must not leak credentials or stop business service
            run.update(status='failed', message='配对备份未完成或校验失败；请检查配置身份、所选目标、权限、磁盘及备份工具。有效单库文件保留，不回退本地库。')
        run['finished_at'] = datetime.now(UTC).isoformat()
        with self._lock:
            self._pending_run = deepcopy(run)
            self._flush_pending()

    def tick(self, now=None):
        now = now or datetime.now(UTC)
        with self._lock:
            if self._closed:
                return
            state = self.resources.read()
            saved = policy(state)
            if not saved['enabled']:
                self._due = None
                return
            execution = BackupDefinition.model_validate(saved['definition']).execution()
            if self._revision != saved['revision'] or self._due is None:
                self._revision = saved['revision']
                self._due = next_due(execution, now)
                return
            if now < self._due:
                return
            self._due = next_due(execution, now)
            try:
                self._start(state['revision'], 'schedule')
                self._error = ''
            except ValueError:
                self._error = '本次计划未启动：备份忙、目标绑定失效或配置不可用；请核对备份计划，下个周期再检查。'

    def _ensure_scheduler(self):
        if self._thread is None or not self._thread.is_alive():
            self._thread = Thread(target=self._loop, name='jev-collection-backup-schedule', daemon=True)
            self._thread.start()

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - native failures must not leak credentials or stop business service
                self._error = '备份计划读取失败，请核对核心库；业务服务保持可用。'
            self._stop.wait(30)

    def verify(self, identifier, actor):
        require_owner(actor)
        return verify_pair(self.root, identifier)

    def close(self):
        with self._lock:
            self._closed = True
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        if self._job is not None:
            self._job.join()  # Never close the shared core while backup finalization is still writing.
