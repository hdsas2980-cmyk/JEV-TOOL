"""Read-only inventory for legacy attendance/MQTT removal.

This is evidence, not deletion authorization: counters are not content hashes,
files are not a cross-database snapshot, and no backup/deletion occurs here.
"""
from contextlib import closing

from ..data_management import open_read, safe_path
from ..storage_portability import TABLES

LEGACY_TABLES = ('attendance_people', 'attendance_records', 'attendance_sync_jobs')
LEGACY_FILES = ('sqlite.db', 'cache.db', 'attendance.sqlite3')
ACTIVE_STATUSES = {'queued', 'running', 'cancelling'}


def _mqtt_task(task):
    definitions = [task.get('draft', {})] + [r.get('definition', {}) for r in task.get('releases', [])]
    return any(d.get('source', {}).get('kind') == 'mqtt.subscription' for d in definitions)


def metadata_inventory(state, *, runs=(), sessions=None, module_record=None):
    """Only identifiers and counts escape; credentials/records are never echoed."""
    mqtt_tasks = {key for key, task in state.get('tasks', {}).items() if _mqtt_task(task)}
    mqtt_runs = [run for run in runs if run.get('task_id') in mqtt_tasks or run.get('adapter', {}).get('id') == 'mqtt.subscription']
    mqtt_checkpoints = sorted(key for key, value in state.get('checkpoints', {}).items()
                              if value.get('editor', {}).get('kind') == 'mqtt.subscription')
    values = (module_record or {}).get('values', {})
    return {
        'revision': state.get('revision', 0),
        'mqtt': {'tasks': sorted(mqtt_tasks), 'brokers': sorted(state.get('brokers', {})),
                 'checkpoints': mqtt_checkpoints, 'run_count': len(mqtt_runs),
                 'active_run_ids': sorted(run['id'] for run in mqtt_runs if run.get('status') in ACTIVE_STATUSES),
                 'session_ids': sorted(sessions or {})},
        'legacy_module_keys': sorted(key for key in values if key.startswith(('JEV_ATTENDANCE_', 'JEV_DINGTALK_'))),
        'legacy_import_present': bool(state.get('legacy_import')),
        'preserved_task_count': len(state.get('tasks', {})) - len(mqtt_tasks),
        'protected_targets': [{'id': key, 'engine': item.get('engine'), 'database': item.get('database', 'JEV_SC')}
                              for key, item in sorted(state.get('targets', {}).items())],
        'deletion_authorized': False,
    }


def local_inventory(root):
    """Read known legacy tables only; never inspect or count collection targets."""
    result = []
    for relative in LEGACY_FILES:
        path = safe_path(root, relative)
        if not path.is_file():
            continue
        with closing(open_read(path)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            for table in LEGACY_TABLES:
                existing = db.execute('SELECT type FROM sqlite_master WHERE name=?', (table,)).fetchone()
                if existing is None:
                    continue
                if existing[0] != 'table':
                    result.append({'file': relative, 'table': table, 'recognized': False, 'rows': None,
                                   'blocker': '同名对象不是旧表，不能自动清理。'})
                    continue
                columns = db.execute('PRAGMA table_info("' + table + '")').fetchall()
                expected = TABLES[table]
                primary = tuple(c[1] for c in sorted(columns, key=lambda c: c[5]) if c[5])
                recognized = tuple(c[1] for c in columns) == expected.columns and primary == expected.primary_key
                rows = db.execute('SELECT COUNT(*) FROM "' + table + '"').fetchone()[0] if recognized else None
                result.append({'file': relative, 'table': table, 'recognized': recognized, 'rows': rows,
                               'blocker': None if recognized else '表结构不符合旧考勤契约，不能自动清理。'})
            db.rollback()
    return {'legacy_tables': result, 'target_records_read': False, 'files_created': False,
            'deletion_authorized': False, 'snapshot_scope': 'per-file-read-transaction',
            'protected': 'JEV_SC及所有采集目标表不纳入删除；旧新钉钉记录命名空间相同，不能仅按应用归属删除。'}
