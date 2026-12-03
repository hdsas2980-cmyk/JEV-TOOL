"""Explicit coordination of retired native core, local migration copy and manifest.

SQLite files and a JSON migration manifest are not a distributed transaction.
Each committed boundary has a durable native audit, content checks and resume.
Only the bound local copy is modified; active native business rows are not copied
back or overwritten by alignment/undo.
"""
import hashlib
import json
import os
import re
from contextlib import closing
from copy import deepcopy
from uuid import uuid4

from .. import data_management as dm
from ..storage_portability import CURRENT_PROFILE, CURRENT_PROFILE_KEY, inspect_source
from ..storage_schema import CREATE_ORDER, CURRENT_CREATE_ORDER, PORTABLE_TABLES
from . import storage_retirement as local
from . import storage_retirement_dialect as native
from . import storage_retirement_external as external

FORMAT = 'jev-retirement-alignment-v1'
KEY = 'storage-migration-alignment-v1'
MIGRATION = '.jev-external-migration.json'


def _hash(value): return local._hash(value)


def _raw(root): return dm.safe_path(root, MIGRATION).read_bytes()


def _digest(raw): return hashlib.sha256(raw).hexdigest()


def _encode(value): return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode('utf-8')


def _hook(stage):
    """Only tests inject process-boundary failures, never user-provided callbacks."""


def _manifest(root, engine, identity):
    raw = _raw(root); value = json.loads(raw)
    if (value.get('format') != 'jev-external-migration-v1' or value.get('engine') != engine
            or value.get('database_identity') != identity):
        raise dm.DataError('迁移清单没有匹配当前外库的物理身份；禁止猜测绑定或改写旧清单。')
    if set(value.get('tables', {})) != set(CREATE_ORDER):
        raise dm.DataError('本次对齐要求已核验的旧14表迁移清单，不覆盖未知范围。')
    return raw, value


def _snapshot(db, aliases, names=CURRENT_CREATE_ORDER, exclude=()):
    result = {}
    for name in names:
        table = PORTABLE_TABLES[name]; alias = aliases['sqlite.db' if table.database == 'core' else 'cache.db']
        q = dm.quote; columns = ','.join(q(c.name) for c in table.columns)
        values = db.execute(f'SELECT {columns} FROM {q(alias)}.{q(name)} ORDER BY '+','.join(q(c) for c in table.primary_key)).fetchall()
        if name == 'kingdee_settings':values = [row for row in values if row[0] not in exclude]
        result[name] = {'rows': len(values), 'digest': dm._row_digest(values)}
    return result


def _business(db, aliases, exclude):
    result = _snapshot(db, aliases, exclude=exclude)
    counters = db.execute('SELECT name,value FROM main._jev_sequence_counters ORDER BY name').fetchall()
    result['_jev_sequence_counters'] = {'rows':len(counters),'digest':dm._row_digest(counters)}
    return result


def _load(root, db, engine, identity, identifier):
    _, manifest, audit = external._load(root, db, engine, identity, identifier)
    alignment = audit.get('alignment')
    if (not isinstance(alignment,dict) or alignment.get('phase') not in {'aligning','aligned','unaligning','undone'}
            or not isinstance(alignment.get('id'),str) or not re.fullmatch('[a-f0-9]{32}',alignment['id'])):
        raise dm.DataError('副本对齐记录不存在或格式未知。')
    base = dm.safe_path(root,'backups/'+local.PREFIX+alignment['id'])
    plan = json.loads(dm.safe_path(base,'alignment.json').read_text('utf-8'))
    local_manifest = json.loads(dm.safe_path(base,'manifest.json').read_text('utf-8'))
    if (plan.get('format') != FORMAT or _hash(plan) != alignment.get('digest')
            or plan.get('external_id') != identifier or plan.get('external_manifest_digest') != _hash(manifest)
            or plan.get('root') != str(root).casefold() or plan.get('local_manifest_digest') != _hash(local_manifest)
            or local_manifest.get('id') != alignment['id']):
        raise dm.DataError('副本对齐归档与外库、安装或旧表归档不一致。')
    old = dm.safe_path(base,'migration-before.json').read_bytes()
    new = dm.safe_path(base,'migration-after.json').read_bytes()
    if _digest(old) != plan['before_manifest_hash'] or _digest(new) != plan['after_manifest_hash']:
        raise dm.DataError('副本对齐的迁移清单归档损坏，禁止覆盖。')
    for name,digest in local_manifest['archives'].items():
        if name not in local.FILES or dm.digest(dm.safe_path(base,name)) != digest:
            raise dm.DataError('本机旧表归档损坏，禁止对齐或恢复。')
    dm.verify_backup(root,plan['local_backup_id'])
    return base, plan, local_manifest, audit


def _excluded(plan):return {KEY,CURRENT_PROFILE_KEY,local.PREFIX+plan['local_id']}


def _check_identity(root, db, aliases, plan, local_manifest):
    inventory = local._inspect(root,db,aliases)
    original = local_manifest['inventory']
    if set(inventory['files']) != set(original['files']):raise dm.DataError('本机迁移副本文件范围已变化。')
    for name,item in original['files'].items():
        if inventory['files'][name]['identity'] != item['identity']:raise dm.DataError('本机迁移副本文件已替换，禁止覆盖。')
    if _business(db,aliases,_excluded(plan)) != plan['business']:
        raise dm.DataError('本机迁移副本已有其他业务修改，禁止覆盖或自动修复。')
    return inventory


def _local_stage(root, db, aliases, plan, manifest, *, desired):
    current = _check_identity(root,db,aliases,plan,manifest)
    state = local._setting(db,KEY)
    if state is not None and (state.get('format') != FORMAT or state.get('id') != plan['local_id']
                              or state.get('plan_digest') != _hash(plan)):
        raise dm.DataError('本机副本对齐日志不属于当前维护，禁止覆盖。')
    wanted = 'aligned' if desired=='aligning' else 'undone'
    expected_hash = plan['after_manifest_hash'] if wanted=='aligned' else plan['before_manifest_hash']
    if state and state.get('state')==wanted:
        if state.get('manifest_hash') != expected_hash:raise dm.DataError('本机对齐日志的清单指纹异常。')
        if wanted=='aligned':
            if any(f['tables'] for f in current['files'].values()) or current['profile_marker'] != CURRENT_PROFILE:
                raise dm.DataError('已对齐日志与本机旧表/合同标记不一致。')
        else:
            if current['files'] != manifest['inventory']['files'] or current['profile_marker'] != manifest['inventory']['profile_marker']:
                raise dm.DataError('已恢复日志与本机旧表范围不一致。')
        return
    if desired=='aligning':
        if current['files'] != manifest['inventory']['files'] or current['profile_marker'] != manifest['inventory']['profile_marker']:
            raise dm.DataError('清理前本机旧表内容或结构已漂移，禁止对齐。')
        if state and state.get('state')!='undone':raise dm.DataError('本机对齐日志状态未知。')
        for name,item in current['files'].items():
            for table in item['tables']:local._drop(db,aliases[name],table)
        local._put(db,CURRENT_PROFILE_KEY,CURRENT_PROFILE)
        local._put(db,local.PREFIX+plan['local_id'],{'format':local.FORMAT,'manifest_digest':_hash(manifest),
                   'status':'retired','created_at':manifest['created_at']})
    else:
        if not state or state.get('state')!='aligned':raise dm.DataError('本机副本尚未完成对齐，不能恢复。')
        local._check_restore(root,db,aliases,manifest)
        base = dm.safe_path(root,'backups/'+local.PREFIX+plan['local_id'])
        for name in manifest['archives']:
            with closing(dm.open_read(dm.safe_path(base,name))) as source:
                for table,expected in manifest['inventory']['files'][name]['tables'].items():
                    local._restore_table(source,db,aliases[name],table)
                    if local._table_state(db,table,aliases[name])!=expected:raise dm.DataError('本机旧表恢复内容校验失败。')
        if manifest['inventory']['profile_marker'] is None:
            db.execute('DELETE FROM main.kingdee_settings WHERE name=?',(CURRENT_PROFILE_KEY,))
        else:local._put(db,CURRENT_PROFILE_KEY,manifest['inventory']['profile_marker'])
        local._put(db,local.PREFIX+plan['local_id'],{'format':local.FORMAT,'manifest_digest':_hash(manifest),
                   'status':'restored','created_at':manifest['created_at']})
    if _business(db,aliases,_excluded(plan)) != plan['business']:raise dm.DataError('本机其他业务内容变化，事务回滚。')
    local._put(db,KEY,{'format':FORMAT,'id':plan['local_id'],'plan_digest':_hash(plan),'state':wanted,'manifest_hash':expected_hash})
    _hook('before-local-commit')


def assert_local_ready(root):
    """A half-written file/SQLite pair must not start even after manual env edits."""
    path = dm.safe_path(root,'sqlite.db')
    if not path.is_file():return
    with closing(dm.open_read(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='kingdee_settings'").fetchone():return
        state = local._setting(db,KEY)
        if state is None:return
        if (not isinstance(state,dict) or state.get('format')!=FORMAT or state.get('state') not in {'aligned','undone'}
                or not isinstance(state.get('manifest_hash'),str) or not re.fullmatch('[a-f0-9]{64}',state['manifest_hash'])):
            raise dm.DataError('本机迁移副本对齐日志异常，禁止启动或切库。')
        if _digest(_raw(root)) != state['manifest_hash']:
            raise dm.DataError('本机迁移副本与清单尚未对齐，请在桌面继续完成或恢复，禁止启动或切库。')


def _initial(root, db, engine, saved, identity, identifier):
    _, native_manifest, audit = external._load(root,db,engine,identity,identifier)
    if audit['phase']!='retired' or external._pending(db,engine) is not None:
        raise dm.DataError('请先完成活动外库旧表清理，再对齐本机迁移副本。')
    if audit.get('alignment') is not None:raise dm.DataError('该维护已有副本对齐记录，请核对后继续或撤销，不重复创建。')
    actual = external._inventory(db,engine,saved,identity)
    if actual['tables'] or actual['profile_marker']!=CURRENT_PROFILE:raise dm.DataError('活动外库不是当前11表合同。')
    raw,migration = _manifest(root,engine,identity)
    if str(migration.get('database','')).casefold()!=str(saved['JEV_STORAGE_DATABASE']).casefold():raise dm.DataError('迁移清单库名不一致。')
    with local.database_session(root) as (_,sqlite,aliases):
        report=inspect_source(root,'unified')
        if not report['contract_ok'] or report['profile']!='legacy-14':raise dm.DataError('本机副本不是完整旧14表合同，禁止猜测对齐。')
        inventory=local._inspect(root,sqlite,aliases)
        actual_local=_snapshot(sqlite,aliases,CREATE_ORDER)
        if any(actual_local[name] != {'rows':row['rows'],'digest':row['digest']} for name,row in migration['tables'].items()):
            raise dm.DataError('本机副本内容不符合原迁移清单，禁止覆盖本机业务。')
        if local._setting(sqlite,KEY) is not None:raise dm.DataError('本机已存在其他副本对齐日志，请核对原维护记录。')
        business=_business(sqlite,aliases,{KEY,CURRENT_PROFILE_KEY})
    descriptor={'native_id':identifier,'identity':identity,'native_archive':_hash(native_manifest),
                'local_inventory':inventory,'migration_hash':_digest(raw),'business':business}
    return descriptor,raw,migration,audit


def preview(root,identifier):
    with external._session(root) as (installation,db,engine,saved,identity):
        descriptor,_,_,_=_initial(installation,db,engine,saved,identity,identifier)
        return {'id':identifier,'fingerprint':_hash(descriptor),'files':descriptor['local_inventory']['files'],
                'before_tables':14,'after_tables':11,'native_business_changed':False,
                'message':'只清理已绑定本机迁移副本的旧表并更新迁移清单；先备份，不回写或覆盖活动外库业务。'}


def _write_bytes(path,raw):
    with path.open('xb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())


def _replace_manifest(root,before_hash,after_hash,target):
    current=_digest(_raw(root))
    if current==after_hash:return
    if current!=before_hash:raise dm.DataError('迁移清单已被其他操作修改，禁止覆盖。')
    path=dm.safe_path(root,'.jev-alignment-'+uuid4().hex+'.tmp')
    try:
        _write_bytes(path,target)
        if _digest(_raw(root))!=before_hash:raise dm.DataError('迁移清单在写入前变化，未覆盖。')
        os.replace(path,dm.safe_path(root,MIGRATION))
    finally:path.unlink(missing_ok=True)


def _mark(db,engine,identifier,audit,alignment,phase):
    native.put(db,engine,external.PENDING,{'schema':1,'id':identifier,'phase':phase})
    native.put(db,engine,CURRENT_PROFILE_KEY,{'schema':1,'profile':'maintenance-required'})
    native.put(db,engine,external.PREFIX+identifier,audit|{'alignment':alignment|{'phase':phase}})


def apply(root,identifier,fingerprint,*,confirm=False):
    if confirm is not True:raise dm.DataError('请确认备份并对齐预览的本机迁移副本及清单。')
    with external._session(root) as (installation,db,engine,saved,identity):
        descriptor,raw,migration,audit=_initial(installation,db,engine,saved,identity,identifier)
        if _hash(descriptor)!=fingerprint:raise dm.DataError('副本或迁移清单已变化，请重新预览。')
        backup=dm._backup(installation,True,'before-migration-copy-alignment',only_files=tuple(descriptor['local_inventory']['files']))
        dm.verify_backup(installation,backup['id'])
        with local.database_session(installation,write=True) as (_,sqlite,aliases):
            if local._inspect(installation,sqlite,aliases)!=descriptor['local_inventory'] or _digest(_raw(installation))!=descriptor['migration_hash']:
                raise dm.DataError('备份后副本或清单发生变化，未对齐。')
            archived=local._archive(installation,descriptor['local_inventory'])
        base=dm.safe_path(installation,'backups/'+local.PREFIX+archived['id'])
        updated=deepcopy(migration)
        updated['tables']={name:updated['tables'][name] for name in CURRENT_CREATE_ORDER}
        updated['schema']={'contract_ok':True,'business_tables':11,'profile':'current-11','engine':engine,'retirement_id':identifier}
        updated['retirement_alignment']={'native_id':identifier,'local_id':archived['id'],'original_manifest_hash':_digest(raw)}
        new=_encode(updated)
        plan={'format':FORMAT,'root':str(installation).casefold(),'external_id':identifier,'external_manifest_digest':descriptor['native_archive'],
              'local_id':archived['id'],'local_manifest_digest':_hash(archived),'local_backup_id':backup['id'],
              'before_manifest_hash':_digest(raw),'after_manifest_hash':_digest(new),'business':descriptor['business']}
        _write_bytes(dm.safe_path(base,'migration-before.json'),raw);_write_bytes(dm.safe_path(base,'migration-after.json'),new)
        local._write_manifest(dm.safe_path(base,'alignment.json'),plan)
        alignment={'id':archived['id'],'digest':_hash(plan),'phase':'aligning'}
        with native.locked(db,engine,[]):
            if external._pending(db,engine) is not None or native.setting(db,engine,external.PREFIX+identifier)!=audit:
                raise dm.DataError('外库维护记录已变化，未开始副本对齐。')
            _mark(db,engine,identifier,audit,alignment,'aligning')
        _hook('after-intent')
        return _resume(installation,db,engine,saved,identity,identifier)


def _resume(root,db,engine,saved,identity,identifier):
    base,plan,manifest,audit=_load(root,db,engine,identity,identifier)
    phase=audit['alignment']['phase']
    if phase not in {'aligning','unaligning'} or external._pending(db,engine)!={'schema':1,'id':identifier,'phase':phase}:
        raise dm.DataError('没有匹配的待完成副本对齐操作。')
    # Active native tables must remain retired; no switch or restoration is guessed.
    if set(native.TABLES)&native.objects(db,engine):raise dm.DataError('活动外库旧表已变化，禁止续办副本对齐。')
    external._protect_targets(db,engine,saved)
    before=plan['before_manifest_hash'] if phase=='aligning' else plan['after_manifest_hash']
    after=plan['after_manifest_hash'] if phase=='aligning' else plan['before_manifest_hash']
    if _digest(_raw(root)) not in {before,after}:raise dm.DataError('迁移清单漂移，禁止续办覆盖。')
    with local.database_session(root,write=True) as (_,sqlite,aliases):
        _local_stage(root,sqlite,aliases,plan,manifest,desired=phase)
    _hook('after-local-commit')
    target=dm.safe_path(base,'migration-after.json' if phase=='aligning' else 'migration-before.json').read_bytes()
    _replace_manifest(root,before,after,target)
    _hook('after-manifest-replace')
    assert_local_ready(root)
    with native.locked(db,engine,[]):
        if external._pending(db,engine)!={'schema':1,'id':identifier,'phase':phase}:raise dm.DataError('外库维护状态已变化，禁止关闭门禁。')
        native.put(db,engine,external.PREFIX+identifier,audit|{'alignment':audit['alignment']|{'phase':'aligned' if phase=='aligning' else 'undone'}})
        native.put(db,engine,CURRENT_PROFILE_KEY,CURRENT_PROFILE);native.put(db,engine,external.PENDING,None)
    return {'id':identifier,'aligned':phase=='aligning','undone':phase=='unaligning','local_tables':11 if phase=='aligning' else 14,
            'native_business_changed':False,'message':'本机迁移副本和清单已对齐，可执行安全反迁移。' if phase=='aligning' else '本机副本与原迁移清单已恢复；可独立恢复外部旧表，再执行旧合同反迁移。'}


def preview_undo(root,identifier):
    with external._session(root) as (installation,db,engine,_saved,identity):
        _,plan,manifest,audit=_load(installation,db,engine,identity,identifier)
        if audit['alignment']['phase']!='aligned' or external._pending(db,engine) is not None:raise dm.DataError('请先完成当前副本对齐，再预览撤销。')
        with local.database_session(installation) as (_,sqlite,aliases):
            _check_identity(installation,sqlite,aliases,plan,manifest);local._check_restore(installation,sqlite,aliases,manifest)
            state=local._setting(sqlite,KEY)
            if not state or state.get('plan_digest')!=_hash(plan) or state.get('state')!='aligned':raise dm.DataError('本机对齐日志不一致。')
        if _digest(_raw(installation))!=plan['after_manifest_hash']:raise dm.DataError('当前迁移清单已变化，禁止撤销覆盖。')
        return {'id':identifier,'files':manifest['inventory']['files'],'before_tables':11,'after_tables':14,
                'native_business_changed':False,'message':'只恢复本机旧表和原迁移清单，保留活动外库业务；之后需独立恢复外部旧表。'}


def undo(root,identifier,*,confirm=False):
    if confirm is not True:raise dm.DataError('请确认恢复已归档的本机旧表和原迁移清单。')
    with external._session(root) as (installation,db,engine,saved,identity):
        _,plan,manifest,audit=_load(installation,db,engine,identity,identifier)
        if audit['alignment']['phase']!='aligned' or external._pending(db,engine) is not None:raise dm.DataError('当前副本对齐状态不允许撤销。')
        with local.database_session(installation) as (_,sqlite,aliases):
            _check_identity(installation,sqlite,aliases,plan,manifest);local._check_restore(installation,sqlite,aliases,manifest)
        if _digest(_raw(installation))!=plan['after_manifest_hash']:raise dm.DataError('当前迁移清单已变化，禁止撤销覆盖。')
        with native.locked(db,engine,[]):_mark(db,engine,identifier,audit,audit['alignment'],'unaligning')
        _hook('after-intent')
        return _resume(installation,db,engine,saved,identity,identifier)
