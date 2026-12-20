"""Offline native-core retirement. Persisted intent fences MySQL DDL interruptions.

Only three legacy tables are dropped. Native whole-core backups are never used
for selective recovery. Unknown/interrupted state is visible and blocks startup.
"""
import json
import os
import re
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from .. import data_management as dm
from ..db_drivers import sqlite_connect
from ..module_settings import RECORD
from ..settings_api import configuration_lock, read_config
from ..storage_external import connect_external, verify_target_schema
from ..storage_portability import (
    CURRENT_PROFILE,
    CURRENT_PROFILE_KEY,
    valid_current_profile,
)
from ..storage_schema import PORTABLE_TABLES, StorageDialect
from . import storage_retirement as local
from . import storage_retirement_dialect as native
from .repository import KEY

FORMAT = 'jev-legacy-external-retirement-v1'
PREFIX = 'legacy-external-retirement-'
PENDING = 'storage-legacy-operation-v1'


def _hash(value): return local._hash(value)


def _hook(stage, table=None):
    """Fault-injection seam; no callbacks or callable names come from user data."""


@contextmanager
def _session(root):
    from ..runtime import service_guard
    root = Path(root).resolve(); guard = service_guard(root)
    if not guard.acquire(): raise dm.DataError('请先停止当前安装的JEV服务，再维护外部旧表。')
    try:
        with configuration_lock(dm.safe_path(root, 'jev.env')), dm.data_lock(root):
            _, saved = read_config(dm.safe_path(root, 'jev.env'))
            engine = saved.get('JEV_STORAGE_ENGINE')
            if engine not in {'mssql', 'mysql'} or saved.get('JEV_STORAGE_TARGET') != engine:
                raise dm.DataError('当前外部核心库配置不一致，未连接或回退本地副本。')
            with closing(connect_external(saved, autocommit=True)) as db:
                identity = native.identity(db, engine)
                mutex = 'JEV.Legacy.' + _hash(identity)[:40]
                sql = ("DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource=%s,@LockMode='Exclusive',@LockOwner='Session',@LockTimeout=0; SELECT @r"
                       if engine == 'mssql' else 'SELECT GET_LOCK(%s,0)')
                result = native.rows(db, sql, (mutex,))
                if not result or (result[0][0] < 0 if engine == 'mssql' else result[0][0] != 1):
                    raise dm.DataError('外部核心库正在执行另一项维护，请稍后核对。')
                try: yield root, db, engine, saved, identity
                finally:
                    native.execute(db, "EXEC sys.sp_releaseapplock @Resource=%s,@LockOwner='Session'" if engine == 'mssql' else 'DO RELEASE_LOCK(%s)', (mutex,))
    except (dm.DataError, HTTPException):
        raise
    except Exception:  # noqa: BLE001 - never expose driver credentials or SQL diagnostics
        raise dm.DataError('外部旧表维护未完成；请保留归档并重新核对维护记录，不要自动重投或恢复整库。') from None
    finally: guard.release()


def _pending(db, engine):
    value = native.setting(db, engine, PENDING)
    if value is not None and (not isinstance(value, dict) or set(value) != {'schema', 'id', 'phase'}
            or type(value['schema']) is not int or value['schema'] != 1
            or not isinstance(value['id'], str) or not re.fullmatch('[a-f0-9]{32}', value['id'])
            or value['phase'] not in {'retiring', 'restoring', 'aligning', 'unaligning'}):
        raise dm.DataError('外部核心库维护标记格式未知，禁止启动、清理或猜测恢复。')
    return value


def assert_ready(saved):
    """Read-only startup/migration fence; never opens an adjacent fallback database."""
    engine = saved.get('JEV_STORAGE_ENGINE', 'sqlite')
    if engine not in {'mssql', 'mysql'}: return
    try:
        with closing(connect_external(saved | {'JEV_STORAGE_TARGET': engine}, autocommit=True)) as db:
            if _pending(db, engine) is not None:
                raise dm.DataError('外部核心库旧表维护尚未闭合；请在桌面数据管理中核对并完成或恢复，禁止启动或切库。')
            marker = native.setting(db, engine, CURRENT_PROFILE_KEY)
            if marker is not None and not valid_current_profile(marker):
                raise dm.DataError('外部存储合同标记异常，禁止启动或切库。')
    except dm.DataError: raise
    except Exception:  # noqa: BLE001 - never expose driver credentials or SQL diagnostics
        raise dm.DataError('无法确认外部核心库维护状态，禁止启动或切库；未使用本地副本。') from None


def _protect_targets(db, engine, saved):
    state = native.setting(db, engine, KEY) or {}
    database = saved['JEV_STORAGE_DATABASE'].casefold()
    if database == 'jev_sc':
        raise dm.DataError('JEV_SC属于受保护的采集命名空间，禁止通过旧核心维护入口清理。')
    if any(t.get('engine') == engine and str(t.get('database', 'JEV_SC')).casefold() == database
           for t in state.get('targets', {}).values()):
        raise dm.DataError('采集目标与核心库同名，无法排除重叠；请先核对，维护不会连接或删除采集目标。')
    return state


def _inventory(db, engine, saved, identity, *, stages=()):
    names = native.objects(db, engine, stages=stages)
    if not verify_target_schema(db, engine, include_legacy=False)['contract_ok']:
        raise dm.DataError('当前核心字段合同不完整，禁止旧表维护。')
    tables = {}
    for table in native.TABLES:
        if table in names:
            columns = native.shape(db, engine, table)
            data = native.content(db, engine, table)
            tables[table] = {'shape': columns, 'object_identity': native.object_identity(db, engine, table), **{k: v for k, v in data.items() if k != 'values'}}
    state = _protect_targets(db, engine, saved)
    module = native.setting(db, engine, RECORD) or {}
    raw_identity = {k: v for k, v in saved.items() if k.startswith('JEV_STORAGE_')}
    return {'engine': engine, 'database_identity': identity, 'tables': tables, 'database': saved['JEV_STORAGE_DATABASE'],
            'configuration_digest': _hash({'host_storage': raw_identity, 'collection': state, 'modules': module}),
            'profile_marker': native.setting(db, engine, CURRENT_PROFILE_KEY)}


def _handover(db, engine, inventory):
    state = native.setting(db, engine, KEY) or {}; module = native.setting(db, engine, RECORD) or {}
    local.require_handover(state, module, sum(t['count'] for t in inventory['tables'].values()))


def _display(inventory):
    return {({'mssql': 'SQL Server', 'mysql': 'MySQL'}[inventory['engine']] + ' / ' + inventory['database']): {'tables': {name: {'rows': t['count']} for name, t in inventory['tables'].items()}}}


def _history(db, engine):
    found = native.rows(db, f'SELECT name,value_json FROM {native.q("kingdee_settings", engine)} WHERE name LIKE %s' , (PREFIX + '%',))
    result = []
    for key, raw in found:
        value = json.loads(raw)
        if value.get('format') == FORMAT:
            result.append({'id': key.removeprefix(PREFIX), 'status': value['phase'], 'created_at': value['created_at'], 'alignment': (value.get('alignment') or {}).get('phase')})
    return sorted(result, key=lambda x: x['created_at'], reverse=True)[:30]


def preview(root):
    with _session(root) as (_, db, engine, saved, identity):
        pending = _pending(db, engine)
        if pending:
            identifier = pending.get('id'); _load(Path(root).resolve(), db, engine, identity, identifier)
            return {'engine': engine, 'pending': pending, 'history': _history(db, engine), 'files': {},
                    'has_legacy_tables': False, 'requires_stopped_service': True,
                    'message': '上次旧表维护尚未完成；请选择继续完成或预览恢复。服务启动已阻断。'}
        inventory = _inventory(db, engine, saved, identity)
        if inventory['tables'] and set(inventory['tables']) != set(native.TABLES):
            raise dm.DataError('外部旧表合同不完整且没有受管维护记录，禁止猜测清理。')
        if inventory['tables'] and inventory['profile_marker'] is not None:
            raise dm.DataError('外部当前合同标记与旧表不一致，禁止清理。')
        _handover(db, engine, inventory)
        return {'engine': engine, 'fingerprint': _hash(inventory), 'files': _display(inventory),
                'has_legacy_tables': bool(inventory['tables']), 'history': _history(db, engine),
                'target_data_changed': False, 'requires_stopped_service': True,
                'scope': 'active-external-core-only', 'local_migration_copy_changed': False}


def _archive(root, db, engine, inventory, backup):
    identifier = uuid4().hex; base = dm.safe_path(root, 'backups/' + PREFIX + identifier)
    base.mkdir(parents=True, exist_ok=False); path = base / 'legacy-records.db'
    with closing(sqlite_connect(path)) as archive:
        archive.execute('CREATE TABLE legacy_rows(table_name TEXT NOT NULL,ordinal INTEGER NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(table_name,ordinal))')
        for table, expected in inventory['tables'].items():
            data = native.content(db, engine, table)
            if {k:v for k,v in data.items() if k != 'values'} != {k: expected[k] for k in ('count', 'digest', 'highwater')}:
                raise dm.DataError('外部旧表在归档时变化，未删除。')
            archive.executemany('INSERT INTO legacy_rows VALUES(?,?,?)', [(table, number, json.dumps(row, ensure_ascii=False)) for number, row in enumerate(data['values'])])
        archive.commit()
        if archive.execute('PRAGMA integrity_check').fetchall() != [('ok',)]: raise dm.DataError('旧表归档完整性检查失败。')
    with path.open('r+b') as stream: os.fsync(stream.fileno())
    manifest = {'format': FORMAT, 'id': identifier, 'root': str(root).casefold(), 'created_at': datetime.now(UTC).isoformat(),
                'inventory': inventory, 'archive_digest': dm.digest(path), 'native_backup_id': backup['id'],
                'native_backup_scope': 'whole-core-prior-snapshot-not-selective-restore'}
    local._write_manifest(base / 'manifest.json', manifest)
    _verify_archive(base, manifest)
    return manifest


def _verify_archive(base, manifest):
    file = dm.safe_path(base, 'legacy-records.db')
    if dm.digest(file) != manifest['archive_digest']: raise dm.DataError('旧表归档hash不一致，禁止维护。')
    result = {}
    with closing(dm.open_read(file)) as archive:
        if archive.execute('PRAGMA integrity_check').fetchall() != [('ok',)]: raise dm.DataError('旧表归档完整性检查失败。')
        if {r[0] for r in archive.execute('SELECT DISTINCT table_name FROM legacy_rows')} - set(native.TABLES):
            raise dm.DataError('旧表归档包含未知表。')
        for table, expected in manifest['inventory']['tables'].items():
            values = [tuple(json.loads(r[0])) for r in archive.execute('SELECT payload FROM legacy_rows WHERE table_name=? ORDER BY ordinal', (table,))]
            if len(values) != expected['count'] or dm._row_digest(values) != expected['digest']:
                raise dm.DataError('旧表归档内容指纹不一致。')
            result[table] = values
    return result


def _load(root, db, engine, identity, identifier):
    if not isinstance(identifier, str) or not re.fullmatch('[a-f0-9]{32}', identifier): raise dm.DataError('维护记录编号无效。')
    base = dm.safe_path(root, 'backups/' + PREFIX + identifier)
    manifest = json.loads(dm.safe_path(base, 'manifest.json').read_text('utf-8'))
    audit = native.setting(db, engine, PREFIX + identifier)
    if (not audit or audit.get('format') != FORMAT or audit.get('manifest_digest') != _hash(manifest)
            or manifest.get('format') != FORMAT or manifest.get('id') != identifier
            or manifest.get('root') != str(root).casefold() or manifest['inventory']['database_identity'] != identity
            or manifest['inventory']['engine'] != engine or set(manifest['inventory']['tables']) != set(native.TABLES)):
        raise dm.DataError('维护归档与安装、外部数据库身份或核心记录不符，禁止覆盖。')
    _verify_archive(base, manifest)
    dm.verify_backup(root, manifest['native_backup_id'])
    return base, manifest, audit


def _mark_pending(db, engine, manifest, audit, phase):
    pending = {'schema': 1, 'id': manifest['id'], 'phase': phase}
    native.put(db, engine, PENDING, pending)
    native.put(db, engine, CURRENT_PROFILE_KEY, {'schema': 1, 'profile': 'maintenance-required'})
    native.put(db, engine, PREFIX + manifest['id'], audit | {'phase': phase})


def _finish(db, engine, manifest, audit, phase):
    native.put(db, engine, CURRENT_PROFILE_KEY, CURRENT_PROFILE if phase == 'retired' else manifest['inventory']['profile_marker'])
    native.put(db, engine, PREFIX + manifest['id'], audit | {'phase': phase})
    native.put(db, engine, PENDING, None)


def apply(root, fingerprint, *, confirm=False):
    if confirm is not True: raise dm.DataError('请确认归档并清理外部核心库预览的旧表。')
    with _session(root) as (installation, db, engine, saved, identity):
        if _pending(db, engine): raise dm.DataError('上次维护尚未完成，请使用继续完成，不重复创建清理。')
        initial = _inventory(db, engine, saved, identity)
        if not initial['tables']: raise dm.DataError('没有可退役的旧表。')
        if set(initial['tables']) != set(native.TABLES) or initial['profile_marker'] is not None:
            raise dm.DataError('外部旧表合同或标记不一致。')
        _handover(db, engine, initial)
        if _hash(initial) != fingerprint: raise dm.DataError('旧表或配置已变化，请重新预览。')
        backup = dm._external_backup(installation, saved, 'before-legacy-retirement')
        dm.verify_backup(installation, backup['id'])
        with native.locked(db, engine, native.TABLES):
            current = _inventory(db, engine, saved, identity)
            if current != initial: raise dm.DataError('备份后旧表或配置发生变化，未清理。')
            manifest = _archive(installation, db, engine, initial, backup)
            audit = {'format': FORMAT, 'phase': 'retiring', 'manifest_digest': _hash(manifest), 'created_at': manifest['created_at']}
            _mark_pending(db, engine, manifest, audit, 'retiring')
        _hook('prepared')
        return _retire(installation, db, engine, saved, identity, manifest['id'])


def _retire(root, db, engine, saved, identity, identifier):
    _, manifest, audit = _load(root, db, engine, identity, identifier)
    if audit['phase'] != 'retiring' or _pending(db, engine) != {'schema': 1, 'id': identifier, 'phase': 'retiring'}:
        raise dm.DataError('本次清理状态不允许续办。')
    current = _inventory(db, engine, saved, identity)
    if current['configuration_digest'] != manifest['inventory']['configuration_digest']:
        raise dm.DataError('未完成清理期间配置已变化，禁止续办；请核对或预览恢复。')
    with native.locked(db, engine, current['tables']):
        current = _inventory(db, engine, saved, identity)
        if current['configuration_digest'] != manifest['inventory']['configuration_digest']:
            raise dm.DataError('配置在维护锁定前发生变化，未继续删除。')
        for table, actual in current['tables'].items():
            if _hash(actual) != _hash(manifest['inventory']['tables'][table]): raise dm.DataError('剩余旧表内容或结构变化，禁止续办。')
        for table in native.TABLES:
            if table in current['tables']:
                native.execute(db, 'DROP TABLE ' + native.q(table, engine)); _hook('after-drop', table)
        _finish(db, engine, manifest, audit, 'retired')
    return {'id': identifier, 'engine': engine, 'tables_retired': 3, 'restore_available': True,
            'local_migration_copy_changed': False, 'target_data_changed': False,
            'message': '外部旧表已归档清理。本机迁移副本与清单未改；回退SQLite前需核对合同范围，不能覆盖旧副本。'}


def _stages(identifier): return {table: '_jev_ret_' + identifier[:12] + '_' + table for table in native.TABLES}


def _restore_state(db, engine, saved, manifest, audit):
    if (audit.get('alignment') or {}).get('phase') not in {None, 'undone'}:
        raise dm.DataError('请先在副本对齐记录中恢复本机旧表与原迁移清单，再恢复外部旧表。')
    pending = _pending(db, engine)
    expected_pending = {'schema': 1, 'id': manifest['id'], 'phase': audit['phase']}
    if ((pending is not None and pending != expected_pending)
            or (audit['phase'] in {'retiring', 'restoring'} and pending != expected_pending)):
        raise dm.DataError('另一项维护未完成或状态标记不一致，禁止覆盖。')
    if audit['phase'] == 'retired' and native.setting(db, engine, CURRENT_PROFILE_KEY) != CURRENT_PROFILE:
        raise dm.DataError('外部当前存储合同标记异常，禁止恢复。')
    stages = _stages(manifest['id'])
    names = native.objects(db, engine, stages=stages.values()); _protect_targets(db, engine, saved)
    present = set(native.TABLES) & names
    if any(stages[table] in names for table in present):
        raise dm.DataError('旧表与同名恢复暂存对象同时存在，禁止猜测覆盖。')
    if audit['phase'] == 'retired' and (present or set(stages.values()) & names):
        raise dm.DataError('旧表或恢复暂存对象已存在，禁止覆盖。')
    if audit['phase'] == 'retiring':
        # MySQL can retain an exact subset after a DDL interruption; never overwrite it.
        for table in present:
            expected = manifest['inventory']['tables'][table]
            if native.object_identity(db, engine, table) != expected['object_identity'] or _hash(native.shape(db, engine, table)) != _hash(expected['shape']) or {k:v for k,v in native.content(db, engine, table).items() if k!='values'} != {k: expected[k] for k in ('count', 'digest', 'highwater')}:
                raise dm.DataError('中断后剩余旧表发生变化，禁止恢复覆盖。')
    if audit['phase'] not in {'retiring', 'retired', 'restoring'}: raise dm.DataError('该维护记录已恢复或不允许恢复。')
    return names, stages


def preview_restore(root, identifier):
    with _session(root) as (installation, db, engine, saved, identity):
        _, manifest, audit = _load(installation, db, engine, identity, identifier)
        _restore_state(db, engine, saved, manifest, audit)
        return {'id': identifier, 'engine': engine, 'files': _display(manifest['inventory']),
                'current_business_overwritten': False, 'legacy_executor_enabled': False, 'requires_stopped_service': True}


def _fill_stage(db, engine, table, stage, values, expected):
    actual = native.content(db, engine, table, stage)
    if actual['count'] and (actual['count'] != expected['count'] or actual['digest'] != expected['digest']):
        raise dm.DataError('恢复暂存表内容异常，禁止覆盖。')
    q = lambda name: native.q(name, engine)
    columns = PORTABLE_TABLES[table].columns
    if not actual['count']:
        with native.locked(db, engine, [stage]):
            if table == 'attendance_records' and engine == 'mssql': native.execute(db, 'SET IDENTITY_INSERT ' + q(stage) + ' ON')
            try:
                for offset in range(0, len(values), 500):
                    with closing(db.cursor()) as cursor:
                        cursor.executemany('INSERT INTO ' + q(stage) + '(' + ','.join(q(c.name) for c in columns) + ') VALUES(' + ','.join('%s' for _ in columns) + ')', values[offset:offset+500])
                if table == 'attendance_records' and engine == 'mssql' and not values and expected['highwater'] is not None:
                    dummy = [expected['highwater'] if c.name=='id' else None if c.nullable else 0 if c.kind in {'integer','boolean'} else '' for c in columns]
                    native.execute(db, 'INSERT INTO ' + q(stage) + '(' + ','.join(q(c.name) for c in columns) + ') VALUES(' + ','.join('%s' for _ in columns) + ')', tuple(dummy))
                    native.execute(db, 'DELETE FROM ' + q(stage))
            finally:
                if table == 'attendance_records' and engine == 'mssql': native.execute(db, 'SET IDENTITY_INSERT ' + q(stage) + ' OFF')
    if table == 'attendance_records' and expected['highwater'] is not None:
        high = expected['highwater']; actual = native.content(db, engine, table, stage)
        if actual['highwater'] is not None and actual['highwater'] > high:
            raise dm.DataError('恢复暂存表生成键水位异常，禁止回退。')
        if engine == 'mssql': native.execute(db, f"DBCC CHECKIDENT ('{stage}', RESEED, {int(high)}) WITH NO_INFOMSGS")
        else: native.execute(db, 'ALTER TABLE ' + q(stage) + ' AUTO_INCREMENT=' + str(int(high)+1))
    actual = native.content(db, engine, table, stage)
    if {k:v for k,v in actual.items() if k!='values'} != {k: expected[k] for k in ('count', 'digest', 'highwater')}:
        raise dm.DataError('恢复暂存表内容或生成键水位不一致，未切换。')


def _restore(root, db, engine, saved, identity, identifier):
    base, manifest, audit = _load(root, db, engine, identity, identifier)
    names, stages = _restore_state(db, engine, saved, manifest, audit)
    if audit['phase'] != 'restoring':
        with native.locked(db, engine, set(native.TABLES) & names):
            _restore_state(db, engine, saved, manifest, audit)
            # Persist which original tables survived an interrupted MySQL DROP.
            audit = audit | {'survivors': sorted(set(native.TABLES) & names)}
            _mark_pending(db, engine, manifest, audit, 'restoring')
        audit = audit | {'phase': 'restoring'}
    if _pending(db, engine) != {'schema': 1, 'id': identifier, 'phase': 'restoring'}:
        raise dm.DataError('恢复状态标记不一致，禁止续办。')
    survivors = set(audit.get('survivors', []))
    archive_rows = _verify_archive(base, manifest)
    missing = set(native.TABLES) - (set(native.TABLES) & names)
    if missing and missing != set(native.TABLES) - survivors:
        raise dm.DataError('恢复对象出现未知的部分切换，禁止覆盖。')
    dialect = StorageDialect(engine)
    for table in native.TABLES:
        if table not in missing: continue
        stage = stages[table]
        if stage not in names:
            native.execute(db, dialect.create_table(stage, PORTABLE_TABLES[table])); _hook('after-stage-create', table)
        info = native.shape(db, engine, table, stage, allow_missing_indexes=True)
        for index in PORTABLE_TABLES[table].indexes:
            if index.name in info['missing_indexes']: native.execute(db, dialect.create_index(stage, index))
        native.shape(db, engine, table, stage)
        _fill_stage(db, engine, table, stage, archive_rows[table], manifest['inventory']['tables'][table])
        _hook('after-stage-fill', table)
    active = [stages[t] if t in missing else t for t in native.TABLES]
    with native.locked(db, engine, active):
        for table in native.TABLES:
            actual_name = stages[table] if table in missing else table
            expected = manifest['inventory']['tables'][table]
            actual = native.content(db, engine, table, actual_name)
            if _hash(native.shape(db, engine, table, actual_name)) != _hash(expected['shape']) or {k:v for k,v in actual.items() if k!='values'} != {k: expected[k] for k in ('count', 'digest', 'highwater')}:
                raise dm.DataError('恢复切换前旧表或暂存表漂移，未覆盖。')
        if missing:
            if engine == 'mysql':
                native.execute(db, 'RENAME TABLE ' + ','.join(native.q(stages[t], engine) + ' TO ' + native.q(t, engine) for t in native.TABLES if t in missing))
            else:
                for table in native.TABLES:
                    if table in missing: native.execute(db, 'EXEC sys.sp_rename %s,%s', ('dbo.' + stages[table], native.physical(table)))
            _hook('after-rename')
        _finish(db, engine, manifest, audit, 'restored')
    return {'id': identifier, 'restored': True, 'current_business_overwritten': False, 'legacy_executor_enabled': False}


def restore(root, identifier, *, confirm=False):
    if confirm is not True: raise dm.DataError('请确认仅恢复归档旧表，保留当前业务数据。')
    with _session(root) as (installation, db, engine, saved, identity):
        return _restore(installation, db, engine, saved, identity, identifier)


def resume(root, identifier, *, confirm=False):
    if confirm is not True: raise dm.DataError('请核对上次维护记录并确认续办。')
    with _session(root) as (installation, db, engine, saved, identity):
        _, _, audit = _load(installation, db, engine, identity, identifier)
        if (audit.get('alignment') or {}).get('phase') in {'aligning','unaligning'}:
            from .storage_retirement_alignment import _resume
            return _resume(installation, db, engine, saved, identity, identifier)
        if audit['phase'] == 'retiring': return _retire(installation, db, engine, saved, identity, identifier)
        if audit['phase'] == 'restoring': return _restore(installation, db, engine, saved, identity, identifier)
        raise dm.DataError('该维护记录已结束，不重复执行。')
