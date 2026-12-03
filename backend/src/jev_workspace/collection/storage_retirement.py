"""Offline, installation-bound legacy SQLite retirement with selective recovery.

Never opens collection targets or deletes files. Archives contain only legacy
rows. One disk-backed ATTACH transaction uses DELETE journals on every file;
this is not a transaction across external databases or collection destinations.
"""
import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from .. import data_management as dm
from ..db_drivers import sqlite_connect
from ..module_settings import RECORD
from ..settings_api import configuration_lock, read_config
from ..storage_portability import (
    CURRENT_PROFILE,
    CURRENT_PROFILE_KEY,
    inspect_source,
    valid_current_profile,
)
from .repository import KEY

FILES = {'sqlite.db': ('attendance_sync_jobs',),
         'cache.db': ('attendance_people', 'attendance_records'),
         'attendance.sqlite3': ('attendance_people', 'attendance_records', 'attendance_sync_jobs')}
TABLES = frozenset(name for names in FILES.values() for name in names)
PREFIX = 'legacy-storage-retirement-'
FORMAT = 'jev-legacy-sqlite-retirement-v1'


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode('utf-8')).hexdigest()


def _objects(db, alias='main'):
    return [tuple(row) for row in db.execute(
        f'SELECT type,name,tbl_name,sql FROM {dm.quote(alias)}.sqlite_master '
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name")]


def _shape(db, name, alias='main'):
    prefix = dm.quote(alias)
    columns = [tuple(r) for r in db.execute(f'PRAGMA {prefix}.table_xinfo({dm.quote(name)})')]
    indexes = []
    for row in db.execute(f'PRAGMA {prefix}.index_list({dm.quote(name)})'):
        parts = [tuple(r) for r in db.execute(f'PRAGMA {prefix}.index_xinfo({dm.quote(row[1])})')]
        indexes.append((row[1], row[2], row[3], row[4], parts))
    return {'columns': columns, 'indexes': sorted(indexes),
            'foreign_keys': [tuple(r) for r in db.execute(f'PRAGMA {prefix}.foreign_key_list({dm.quote(name)})')]}


def _canonical():
    # This compatibility store is used ONLY in memory by offline maintenance.
    from ..core.attendance.storage import AttendanceStore
    with closing(AttendanceStore(':memory:')) as store:
        return {name: {'shape': _shape(store._connection, name),
                       'objects': [r for r in _objects(store._connection) if r[2] == name]}
                for name in TABLES}


def _table_state(db, name, alias='main'):
    columns = [r[1] for r in db.execute(f'PRAGMA {dm.quote(alias)}.table_info({dm.quote(name)})')]
    rows = db.execute(f'SELECT rowid,{",".join(map(dm.quote, columns))} '
                      f'FROM {dm.quote(alias)}.{dm.quote(name)} ORDER BY rowid')
    hasher = hashlib.sha256(); count = 0
    for row in rows:
        encoded = json.dumps(list(row), ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        hasher.update(len(encoded).to_bytes(8, 'big')); hasher.update(encoded); count += 1
    exists = db.execute(f'SELECT 1 FROM {dm.quote(alias)}.sqlite_master WHERE name="sqlite_sequence"').fetchone()
    sequence = db.execute(f'SELECT seq FROM {dm.quote(alias)}.sqlite_sequence WHERE name=?', (name,)).fetchone() if exists else None
    return {'rows': count, 'digest': hasher.hexdigest(), 'sequence': sequence[0] if sequence else None}


def _identity(path):
    stat = path.stat()
    if stat.st_nlink != 1:
        raise dm.DataError('旧库存储文件含硬链接，拒绝维护。')
    return [stat.st_dev, stat.st_ino]


def _setting(db, key):
    row = db.execute('SELECT value_json FROM main.kingdee_settings WHERE name=?', (key,)).fetchone()
    return json.loads(row[0]) if row else None


def _put(db, key, value):
    db.execute('INSERT INTO main.kingdee_settings(name,value_json) VALUES(?,?) '
               'ON CONFLICT(name) DO UPDATE SET value_json=excluded.value_json',
               (key, json.dumps(value, ensure_ascii=False, sort_keys=True)))


@contextmanager
def _session(root, *, write=False):
    from ..runtime import service_guard
    root = Path(root).resolve()
    guard = service_guard(root)
    if not guard.acquire():
        raise dm.DataError('请先停止当前安装的JEV服务，再核对或维护旧考勤存储。')
    try:
        with configuration_lock(dm.safe_path(root, 'jev.env')), dm.data_lock(root):
            _, saved = read_config(dm.safe_path(root, 'jev.env'))
            if saved.get('JEV_STORAGE_ENGINE', 'sqlite') != 'sqlite':
                raise dm.DataError('当前为外部核心库；不能用SQLite维护入口清理，请先进行配对迁移核对。')
            with database_session(root, write=write) as session:
                yield session
    except HTTPException:
        raise dm.DataError('主机配置正在保存，未执行旧表维护；请稍后重新核对。') from None
    except (sqlite3.Error, OSError):
        raise dm.DataError('旧库存储被占用、不可读或维护未完成；请保留归档核对，不要删除或覆盖数据库。') from None
    finally:
        guard.release()


@contextmanager
def database_session(root, *, write=False):
    """Private primitive; callers must hold service, configuration and data locks."""
    core = dm.safe_path(root, 'sqlite.db')
    if not core.is_file() or not dm.unified(root):
        raise dm.DataError('仅支持已核验的统一核心库，请先完成存储整理。')
    paths = {name: dm.safe_path(root, name) for name in FILES if dm.safe_path(root, name).is_file()}
    ids = [_identity(path) for path in paths.values()]
    if len({tuple(value) for value in ids}) != len(ids):
        raise dm.DataError('旧库文件身份重复，拒绝维护。')
    mode = 'rw' if write else 'ro'
    with closing(sqlite_connect(core.as_uri() + '?mode=' + mode, uri=True, timeout=2)) as db:
        aliases = {'sqlite.db': 'main'}
        for name, path in paths.items():
            if name == 'sqlite.db': continue
            alias = 'old' + str(len(aliases)); aliases[name] = alias
            db.execute('ATTACH DATABASE ? AS ' + dm.quote(alias), (path.as_uri() + '?mode=' + mode,))
        if write:
            for alias in aliases.values():
                journal = db.execute('PRAGMA ' + dm.quote(alias) + '.journal_mode=DELETE').fetchone()[0]
                if journal.lower() != 'delete':
                    raise dm.DataError('旧库无法取得回滚日志模式，未执行维护。')
                db.execute('PRAGMA ' + dm.quote(alias) + '.synchronous=FULL')
        else:
            db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield root, db, aliases
            if write: db.commit()
        finally:
            db.rollback()

def _inspect(root, db, aliases):
    canonical = _canonical(); files = {}
    for name, alias in aliases.items():
        objects = _objects(db, alias)
        if db.execute('PRAGMA ' + dm.quote(alias) + '.quick_check').fetchall() != [('ok',)]:
            raise dm.DataError('旧库存储完整性核对失败。')
        found = {r[1] for r in objects if r[1] in TABLES}
        if found - set(FILES[name]):
            raise dm.DataError('旧表位于非约定库中，禁止按名称清理。')
        # Conservative dependency gate: do not parse or execute arbitrary views/triggers.
        if any(r[0] in {'view', 'trigger'} for r in objects):
            raise dm.DataError('旧库存在视图或触发器，需先人工核对依赖。')
        for kind, table, _, _ in objects:
            if kind == 'table' and table not in TABLES:
                for fk in db.execute(f'PRAGMA {dm.quote(alias)}.foreign_key_list({dm.quote(table)})'):
                    if fk[2] in TABLES:
                        raise dm.DataError('其他业务表依赖旧考勤表，禁止清理。')
        tables = {}
        for table in sorted(found):
            if not any(r[0] == 'table' and r[1] == table for r in objects):
                raise dm.DataError('同名对象不是旧表，禁止清理。')
            actual = {'shape': _shape(db, table, alias), 'objects': [r for r in objects if r[2] == table]}
            if _hash(actual) != _hash(canonical[table]):
                raise dm.DataError('旧表结构或索引发生漂移，禁止清理或恢复。')
            tables[table] = _table_state(db, table, alias)
        files[name] = {'identity': _identity(dm.safe_path(root, name)),
                       'schema_digest': _hash(objects), 'tables': tables}
    state = _setting(db, KEY) or {}
    module = _setting(db, RECORD) or {}
    if any(target.get('engine') == 'sqlite' and (target.get('database', 'JEV_SC') + '.db').casefold() in files
           for target in state.get('targets', {}).values()):
        raise dm.DataError('已配置采集目标与旧库重叠，禁止维护该文件。')
    raw, _ = read_config(dm.safe_path(root, 'jev.env'))
    return {'root': str(root).casefold(), 'files': files,
            'configuration_digest': _hash({'env': hashlib.sha256(raw).hexdigest(), 'collection': state, 'modules': module}),
            'profile_marker': _setting(db, CURRENT_PROFILE_KEY)}


def _handover(db, inventory):
    state = _setting(db, KEY) or {}
    module = _setting(db, RECORD) or {}
    rows = sum(t['rows'] for f in inventory['files'].values() for t in f['tables'].values())
    require_handover(state, module, rows)


def require_handover(state, module, rows):
    """Shared handover semantics for SQLite and native-core offline cleanup."""
    imported = state.get('legacy_import') or {}
    values = module.get('values', {})
    configured = bool(values.get('JEV_DINGTALK_APP_KEY') or values.get('JEV_DINGTALK_APP_SECRET'))
    if rows or configured:
        task = state.get('tasks', {}).get(imported.get('task_id')) or {}
        handover = imported.get('handover') or {}
        if (state.get('attendance_retirement_contract') != 1 or imported.get('ownership_transferred') is not True
                or not isinstance(handover.get('backup'), dict) or handover['backup'].get('verified') is not True
                or handover.get('task_id') != imported.get('task_id') or task.get('archived')
                or not any(r.get('version') == handover.get('version')
                           and r.get('definition', {}).get('source', {}).get('kind') == 'dingtalk.attendance'
                           for r in task.get('releases', []))):
            raise dm.DataError('有旧记录或应用配置尚未完成迁入确认；请先在Web发布并确认旧配置迁入。')


def _history(db):
    result = []
    for key, raw in db.execute('SELECT name,value_json FROM main.kingdee_settings WHERE name GLOB ?', (PREFIX + '*',)):
        value = json.loads(raw)
        if value.get('format') == FORMAT and value.get('status') in {'retired', 'restored'}:
            result.append({'id': key.removeprefix(PREFIX), 'status': value['status'], 'created_at': value.get('created_at', '')})
    return sorted(result, key=lambda item: item['created_at'], reverse=True)[:30]


def preview(root):
    with _session(root) as (installation, db, aliases):
        report = inspect_source(installation, 'unified')
        if not report['contract_ok']:
            raise dm.DataError('统一存储合同不完整，禁止旧表清理。')
        inventory = _inspect(installation, db, aliases)
        _handover(db, inventory)
        return {'fingerprint': _hash(inventory), 'files': inventory['files'],
                'has_legacy_tables': any(f['tables'] for f in inventory['files'].values()),
                'scope': 'legacy-core-cache-only', 'target_data_changed': False,
                'requires_stopped_service': True, 'restore_mode': 'legacy-tables-only', 'history': _history(db)}


def _write_manifest(path, manifest):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(manifest, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.flush(); os.fsync(stream.fileno())


def _archive(root, inventory):
    identifier = uuid4().hex
    relative = 'backups/' + PREFIX + identifier
    base = dm.safe_path(root, relative); base.mkdir(parents=True, exist_ok=False)
    archives = {}
    for name, item in inventory['files'].items():
        if not item['tables']: continue
        file = base / name
        with closing(dm.open_read(dm.safe_path(root, name))) as source, closing(sqlite_connect(file)) as target:
            for table in item['tables']: dm.copy_table(source, target, table)
            target.commit()
            if target.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise dm.DataError('旧表归档完整性核对失败，未删除。')
            if {table: _table_state(target, table) for table in item['tables']} != item['tables']:
                raise dm.DataError('旧表归档内容指纹不一致，未删除。')
        with file.open('r+b') as stream: os.fsync(stream.fileno())
        archives[name] = dm.digest(file)
    manifest = {'format': FORMAT, 'id': identifier, 'created_at': datetime.now(UTC).isoformat(),
                'inventory': inventory, 'archives': archives}
    _write_manifest(base / 'manifest.json', manifest)
    return manifest


def _drop(db, alias, table):
    db.execute('DROP TABLE ' + dm.quote(alias) + '.' + dm.quote(table))


def apply(root, fingerprint, *, confirm=False):
    if confirm is not True: raise dm.DataError('请明确确认只清理已预览的旧考勤表，并保留恢复归档。')
    with _session(root, write=True) as (installation, db, aliases):
        if not inspect_source(installation, 'unified')['contract_ok']:
            raise dm.DataError('统一存储合同不完整，禁止旧表清理。')
        inventory = _inspect(installation, db, aliases); _handover(db, inventory)
        if _hash(inventory) != fingerprint: raise dm.DataError('旧表或配置已变化，请重新预览。')
        if not any(f['tables'] for f in inventory['files'].values()):
            raise dm.DataError('没有可退役的旧考勤表，不重复归档。')
        manifest = _archive(installation, inventory)
        if _inspect(installation, db, aliases) != inventory: raise dm.DataError('备份后旧表范围已变化，未删除。')
        for name, item in inventory['files'].items():
            for table in item['tables']: _drop(db, aliases[name], table)
        _put(db, CURRENT_PROFILE_KEY, CURRENT_PROFILE)
        _put(db, PREFIX + manifest['id'], {'format': FORMAT, 'manifest_digest': _hash(manifest), 'status': 'retired', 'created_at': manifest['created_at']})
        return {'id': manifest['id'], 'tables_retired': sum(len(f['tables']) for f in inventory['files'].values()),
                'target_data_changed': False, 'archive': 'backups/' + PREFIX + manifest['id'], 'restore_available': True}


def _load(root, db, identifier):
    if not isinstance(identifier, str) or not re.fullmatch('[a-f0-9]{32}', identifier):
        raise dm.DataError('旧表归档编号无效。')
    base = dm.safe_path(root, 'backups/' + PREFIX + identifier)
    manifest = json.loads(dm.safe_path(root, str((base / 'manifest.json').relative_to(root))).read_text('utf-8'))
    audit = _setting(db, PREFIX + identifier)
    if (not audit or audit.get('format') != FORMAT or audit.get('status') != 'retired'
            or audit.get('manifest_digest') != _hash(manifest) or manifest.get('id') != identifier
            or manifest.get('format') != FORMAT or manifest.get('inventory', {}).get('root') != str(root).casefold()):
        raise dm.DataError('旧表归档与当前安装/维护记录不符，或已恢复；禁止覆盖。')
    for name, digest in manifest['archives'].items():
        if name not in FILES: raise dm.DataError('归档文件范围无效。')
        file = dm.safe_path(root, str((base / name).relative_to(root)))
        if dm.digest(file) != digest: raise dm.DataError('旧表归档校验失败，禁止恢复。')
    return base, manifest, audit


def _restore_table(source, db, alias, table):
    canonical = _canonical()[table]
    # Only canonical SQL from the in-memory historical contract is executable.
    objects = sorted(canonical['objects'], key=lambda r: r[0] != 'table')
    for kind, name, _, sql in objects:
        if kind == 'index': continue
        qualified = re.sub(r'\b' + re.escape(name) + r'\b', alias + '.' + name, sql, count=1)
        db.execute(qualified)
    columns = [r[1] for r in source.execute('PRAGMA table_info(' + dm.quote(table) + ')')]
    names = 'rowid,' + ','.join(map(dm.quote, columns))
    rows = source.execute('SELECT ' + names + ' FROM ' + dm.quote(table) + ' ORDER BY rowid')
    while batch := rows.fetchmany(500):
        db.executemany('INSERT INTO ' + dm.quote(alias) + '.' + dm.quote(table) + '(' + names + ') VALUES('
                       + ','.join('?' for _ in range(len(columns) + 1)) + ')', batch)
    for kind, name, _, sql in objects:
        if kind == 'index':
            db.execute(re.sub(r'\b' + re.escape(name) + r'\b', alias + '.' + name, sql, count=1))
    sequence = _table_state(source, table)['sequence']
    if sequence is not None:
        db.execute('DELETE FROM ' + dm.quote(alias) + '.sqlite_sequence WHERE name=?', (table,))
        db.execute('INSERT INTO ' + dm.quote(alias) + '.sqlite_sequence(name,seq) VALUES(?,?)', (table, sequence))


def _check_restore(root, db, aliases, manifest):
    if not inspect_source(root, 'unified')['contract_ok']:
        raise dm.DataError('当前核心存储合同不完整，禁止恢复旧表。')
    current = _inspect(root, db, aliases)
    if not valid_current_profile(current['profile_marker']):
        raise dm.DataError('当前存储合同标记异常，禁止恢复。')
    for name, previous in manifest['inventory']['files'].items():
        if name not in current['files'] or current['files'][name]['identity'] != previous['identity']:
            raise dm.DataError('原数据库文件缺失或身份已改变，禁止恢复到其他文件。')
        if current['files'][name]['tables']:
            raise dm.DataError('旧表已存在，禁止恢复覆盖。')

def preview_restore(root, identifier):
    with _session(root) as (installation, db, aliases):
        _, manifest, _ = _load(installation, db, identifier)
        _check_restore(installation, db, aliases, manifest)
        return {'id': identifier, 'files': manifest['inventory']['files'],
                'current_business_overwritten': False, 'legacy_executor_enabled': False,
                'requires_stopped_service': True}


def restore(root, identifier, *, confirm=False):
    if confirm is not True: raise dm.DataError('请确认仅恢复归档旧表，不覆盖当前业务数据，不恢复旧执行器。')
    with _session(root, write=True) as (installation, db, aliases):
        base, manifest, audit = _load(installation, db, identifier)
        _check_restore(installation, db, aliases, manifest)
        for name in manifest['archives']:
            with closing(dm.open_read(base / name)) as source:
                for table, expected in manifest['inventory']['files'][name]['tables'].items():
                    _restore_table(source, db, aliases[name], table)
                    if _table_state(db, table, aliases[name]) != expected:
                        raise dm.DataError('恢复内容校验失败，事务回滚。')
        original = manifest['inventory']['profile_marker']
        if original is None:
            db.execute('DELETE FROM main.kingdee_settings WHERE name=?', (CURRENT_PROFILE_KEY,))
        else: _put(db, CURRENT_PROFILE_KEY, original)
        _put(db, PREFIX + identifier, audit | {'status': 'restored', 'restored_at': datetime.now(UTC).isoformat()})
        return {'id': identifier, 'restored': True, 'current_business_overwritten': False,
                'legacy_executor_enabled': False}
