"""Backup-first, CAS-guarded removal of strictly redundant integration drafts."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from .core.integrations.configuration import (
    IntegrationConfig,
    IntegrationConfigurations,
    execution_setting,
)
from .core.integrations.task_storage import compact_task_setting
from .core.persistence import json_dumps
from .db_drivers import sqlite_connect


def _fingerprints(db):
    result = {}
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
        quoted = '"' + name.replace('"', '""') + '"'
        rows = sorted(repr(row) for row in db.execute('SELECT * FROM ' + quoted))
        result[name] = {"rows": len(rows), "sha256": hashlib.sha256('\n'.join(rows).encode()).hexdigest()}
    return result


def _old_reader_view(value):
    # The running old program may not yet restore editor_state from _release.
    # Online cleanup must also be safe with that original missing-draft reader.
    release = value.get('_release', {})
    old = deepcopy(value)
    if not release.get('draft'):
        old['_release']['draft'] = IntegrationConfig.from_dict(value).to_dict()
    return IntegrationConfigurations._draft_view(old)


def _plan(db):
    items = []
    for name, raw in db.execute("SELECT name,value_json FROM kingdee_settings WHERE name LIKE 'integration-config:%' ORDER BY name"):
        old = json.loads(raw)
        new = compact_task_setting(name, old)
        if new == old:
            continue
        if _old_reader_view(old) != _old_reader_view(new):
            # Keep UI progress too when an older runtime still owns the database.
            continue
        assert IntegrationConfigurations._draft_view(old) == IntegrationConfigurations._draft_view(new)
        assert execution_setting(name, old) == execution_setting(name, new)
        encoded = json_dumps(new)
        if len(encoded.encode()) < len(raw.encode()):
            items.append((name, raw, encoded))
    return items


def compact_database(database, *, apply=False, backup=None, vacuum=False):
    """No business execution, automatic publication, schema change or cache deletion.

    Defaults to preview. The online path uses the older reader compatibility
    check, a full backup, a whole-database race check and one atomic transaction.
    """
    path = Path(database).resolve(strict=True)
    if not path.is_file():
        raise ValueError('必须指定已有SQLite数据库文件。')
    with closing(sqlite_connect(':memory:')) as snapshot:
        with closing(sqlite_connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)) as source:
            source.backup(snapshot)
        if snapshot.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            raise ValueError('数据库完整性检查失败，拒绝清理。')
        before = _fingerprints(snapshot)
        changes = _plan(snapshot)
        report = {'database': str(path), 'apply': apply, 'file_bytes_before': path.stat().st_size,
                  'tasks_scanned': snapshot.execute("SELECT count(*) FROM kingdee_settings WHERE name LIKE 'integration-config:%'").fetchone()[0],
                  'tasks_compacted': len(changes), 'removed_json_bytes': sum(len(a.encode()) - len(b.encode()) for _, a, b in changes),
                  'changed_settings': [name for name, _, _ in changes], 'before_tables': before,
                  'backup': None, 'committed': False, 'vacuum_completed': False, 'integrity': 'ok'}
        if not apply or not changes:
            report['file_bytes_after'] = path.stat().st_size
            return report
        if backup is None:
            raise ValueError('执行清理必须指定新的备份文件。')
        backup_path = Path(backup).resolve()
        if backup_path == path or backup_path.exists():
            raise ValueError('备份必须使用新的独立文件，不能覆盖数据库或已有备份。')
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        with backup_path.open('xb'):
            pass
        with closing(sqlite_connect(backup_path)) as saved:
            snapshot.backup(saved)
            if saved.execute('PRAGMA integrity_check').fetchone() != ('ok',) or _fingerprints(saved) != before:
                raise ValueError('备份校验失败，拒绝清理。')
        report['backup'] = str(backup_path)
        with closing(sqlite_connect(path.as_uri() + '?mode=rw', uri=True, timeout=5)) as target:
            try:
                target.execute('BEGIN IMMEDIATE')
                if _fingerprints(target) != before:
                    raise ValueError('备份后数据库发生变化，请重新预览并使用新备份重试。')
                for name, old, new in changes:
                    result = target.execute('UPDATE kingdee_settings SET value_json=? WHERE name=? AND value_json=?', (new, name, old))
                    if result.rowcount != 1:
                        raise ValueError('任务配置并发变化，已取消整批清理。')
                expected = dict(snapshot.execute('SELECT name,value_json FROM kingdee_settings'))
                expected.update({name: new for name, _, new in changes})
                if dict(target.execute('SELECT name,value_json FROM kingdee_settings')) != expected:
                    raise ValueError('设置对比异常，已取消整批清理。')
                after = _fingerprints(target)
                if {k: v for k, v in after.items() if k != 'kingdee_settings'} != {k: v for k, v in before.items() if k != 'kingdee_settings'}:
                    raise ValueError('非任务数据出现变化，已取消整批清理。')
                if target.execute('PRAGMA integrity_check').fetchone() != ('ok',):
                    raise ValueError('清理后完整性检查失败，已取消清理。')
                target.commit()
            except Exception:
                target.rollback()
                raise
            report.update(committed=True, after_tables=after, task_views_unchanged=True,
                          published_execution_unchanged=True, non_task_data_unchanged=True,
                          old_reader_compatible=True)
            if vacuum:
                try:
                    target.execute('VACUUM')
                    checkpoint = target.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
                    report['vacuum_completed'] = True
                    report['checkpoint_busy'] = bool(checkpoint[0])
                except sqlite3.OperationalError as error:
                    # Logical cleanup is already committed; never pretend it rolled back.
                    report['vacuum_error'] = str(error)
            if target.execute('PRAGMA integrity_check').fetchone() != ('ok',):
                raise ValueError('最终完整性检查失败，请保留备份并停止后续操作。')
            report['file_bytes_after'] = path.stat().st_size
            report['logical_bytes_after'] = target.execute('PRAGMA page_count').fetchone()[0] * target.execute('PRAGMA page_size').fetchone()[0]
            report['free_pages_after'] = target.execute('PRAGMA freelist_count').fetchone()[0]
        return report
