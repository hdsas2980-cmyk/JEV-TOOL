"""Offline retirement affects only recognized old tables and preserves newer business writes."""
import json
import sqlite3
from contextlib import closing

import pytest

from jev_workspace import data_management as dm
from jev_workspace.collection import storage_retirement as retirement
from jev_workspace.collection.repository import KEY
from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.storage_portability import CURRENT_PROFILE_KEY, inspect_source


def setting(root, key, value):
    with closing(KingdeeStore(root / 'sqlite.db')) as core: core.put_setting(key, value)


def handover(root):
    setting(root, KEY, {'schema': 1, 'revision': 3, 'attendance_retirement_contract': 1,
        'tasks': {'imported': {'releases': [{'version': 1, 'definition': {'source': {'kind': 'dingtalk.attendance'}}}]}},
        'legacy_import': {'task_id': 'imported', 'ownership_transferred': True,
                          'handover': {'task_id': 'imported', 'version': 1, 'backup': {'id': 'previous-paired-backup', 'verified': True}}}})


@pytest.fixture
def root(tmp_path):
    (tmp_path / 'jev.env').write_text('JEV_STORAGE_ENGINE="sqlite"\n', encoding='utf-8')
    with closing(AttendanceStore(tmp_path / 'attendance.sqlite3')) as old:
        old.upsert_people([{'ding_userid': 'private-id', 'name': 'private-name'}])
        old.upsert_records([{'ding_userid': 'private-id', 'source_record_id': 'private-record'}])
    dm.migrate(tmp_path, held_service_guard=True)
    handover(tmp_path)
    setting(tmp_path, 'current-integration', {'value': 'before'})
    with closing(sqlite3.connect(tmp_path / 'JEV_SC.db')) as db:
        db.execute('CREATE TABLE attendance_records(value TEXT)')
        db.execute("INSERT INTO attendance_records VALUES('target-must-survive')")
        db.commit()
    return tmp_path


def snapshot(root):
    return dm._sqlite_table_snapshot(root)


def retire(root):
    preview = retirement.preview(root)
    return retirement.apply(root, preview['fingerprint'], confirm=True)


def test_precise_retirement_reinitialization_and_selective_restore_preserves_new_business(root):
    before = snapshot(root)
    target = (root / 'JEV_SC.db').read_bytes()
    preview = retirement.preview(root)
    assert preview['has_legacy_tables'] and not preview['target_data_changed']
    assert 'private-name' not in json.dumps(preview) and 'private-record' not in json.dumps(preview)
    result = retirement.apply(root, preview['fingerprint'], confirm=True)
    assert result['tables_retired'] == 6
    assert inspect_source(root, 'unified')['profile'] == 'current-11'
    dm.migrate(root, held_service_guard=True)
    assert inspect_source(root, 'unified')['contract_ok']
    assert not retirement.preview(root)['has_legacy_tables']
    for table in set(before) - retirement.TABLES - {'kingdee_settings'}:
        assert snapshot(root)[table] == before[table]
    setting(root, 'current-integration', {'value': 'after-retirement'})
    restored = retirement.restore(root, result['id'], confirm=True)
    assert restored['restored'] and not restored['current_business_overwritten']
    assert inspect_source(root, 'unified')['profile'] == 'legacy-14'
    assert inspect_source(root, 'unified')['contract_ok']
    after = snapshot(root)
    for table in retirement.TABLES: assert after[table] == before[table]
    with closing(KingdeeStore(root / 'sqlite.db')) as core:
        assert core.setting('current-integration') == {'value': 'after-retirement'}
        assert core.setting(CURRENT_PROFILE_KEY) is None
    assert (root / 'JEV_SC.db').read_bytes() == target
    with pytest.raises(ValueError, match='已恢复'):
        retirement.restore(root, result['id'], confirm=True)


@pytest.mark.parametrize('operation', ['apply', 'restore'])
def test_requires_explicit_confirmation(root, operation):
    with pytest.raises(ValueError, match='确认'):
        getattr(retirement, operation)(root, 'ignored', confirm='true')


def test_requires_stopped_service(root):
    from jev_workspace.runtime import service_guard
    guard = service_guard(root)
    assert guard.acquire()
    try:
        with pytest.raises(ValueError, match='停止'):
            retirement.preview(root)
    finally: guard.release()


@pytest.mark.parametrize('change', ['rows', 'config', 'index', 'trigger', 'view', 'foreign-key'])
def test_drift_and_unknown_dependencies_reject_before_deletion(root, change):
    before = retirement.preview(root)
    if change == 'config': setting(root, KEY, {'schema': 1, 'revision': 99})
    else:
        with closing(sqlite3.connect(root / 'cache.db')) as db:
            query = {'rows': "UPDATE attendance_people SET name='changed'",
                     'index': 'CREATE INDEX extra ON attendance_people(name)',
                     'trigger': 'CREATE TRIGGER unexpected AFTER DELETE ON attendance_people BEGIN SELECT 1; END',
                     'view': 'CREATE VIEW unexpected AS SELECT * FROM attendance_people',
                     'foreign-key': 'CREATE TABLE consumer(id TEXT REFERENCES attendance_people(ding_userid))'}[change]
            db.execute(query); db.commit()
    with pytest.raises(ValueError): retirement.apply(root, before['fingerprint'], confirm=True)
    with closing(sqlite3.connect(root / 'cache.db')) as db:
        assert db.execute('SELECT count(*) FROM attendance_people').fetchone()[0] == 1
    assert not list((root / 'backups').glob(retirement.PREFIX + '*'))


def test_requires_confirmed_handover(root):
    setting(root, KEY, {'schema': 1, 'tasks': {}})
    with pytest.raises(ValueError, match='迁入确认'): retirement.preview(root)


def test_empty_legacy_contract_can_retire_without_fabricated_task(tmp_path):
    AttendanceStore(tmp_path / 'attendance.sqlite3').close()
    dm.migrate(tmp_path, held_service_guard=True)
    result = retire(tmp_path)
    assert result['tables_retired'] == 6
    assert inspect_source(tmp_path, 'unified')['contract_ok']


def test_failure_after_first_drop_rolls_back_all_files_and_keeps_untrusted_archive(root, monkeypatch):
    before = retirement.preview(root)
    original = retirement._drop
    calls = []
    def interrupted(db, alias, table):
        original(db, alias, table); calls.append(table)
        raise RuntimeError('injected interruption')
    monkeypatch.setattr(retirement, '_drop', interrupted)
    with pytest.raises(RuntimeError): retirement.apply(root, before['fingerprint'], confirm=True)
    assert calls and retirement.preview(root)['fingerprint'] == before['fingerprint']
    archives = list((root / 'backups').glob(retirement.PREFIX + '*'))
    assert len(archives) == 1
    identifier = archives[0].name.removeprefix(retirement.PREFIX)
    with pytest.raises(ValueError, match='维护记录'): retirement.restore(root, identifier, confirm=True)


def test_backup_failure_never_drops(root, monkeypatch):
    before = retirement.preview(root)
    def failed(*args): raise OSError('injected')
    monkeypatch.setattr(retirement, '_archive', failed)
    with pytest.raises(ValueError): retirement.apply(root, before['fingerprint'], confirm=True)
    assert retirement.preview(root)['fingerprint'] == before['fingerprint']


@pytest.mark.parametrize('damage', ['archive', 'manifest', 'identity', 'existing-table'])
def test_restore_refuses_damage_wrong_files_or_conflicts(root, damage):
    result = retire(root)
    if damage == 'archive':
        file = root / result['archive'] / 'cache.db'; file.write_bytes(file.read_bytes() + b'bad')
    elif damage == 'manifest':
        file = root / result['archive'] / 'manifest.json'
        value = json.loads(file.read_text('utf-8')); value['inventory']['root'] += '-other'
        file.write_text(json.dumps(value), encoding='utf-8')
    elif damage == 'identity':
        file = root / 'cache.db'; copied = root / 'replacement.db'
        dm.snapshot(file, copied); file.unlink(); copied.rename(file)
    else:
        with closing(sqlite3.connect(root / 'cache.db')) as db:
            db.execute('CREATE TABLE attendance_people(unrelated INTEGER)'); db.commit()
    before = snapshot(root) if damage != 'existing-table' else None
    with pytest.raises(ValueError): retirement.restore(root, result['id'], confirm=True)
    if before is not None: assert snapshot(root) == before


def test_restore_interruption_preserves_current_business_and_remains_retryable(root, monkeypatch):
    result = retire(root)
    setting(root, 'new-run', {'id': 42})
    original = retirement._restore_table
    def interrupted(*args):
        original(*args)
        raise RuntimeError('injected restore interruption')
    monkeypatch.setattr(retirement, '_restore_table', interrupted)
    before = snapshot(root)
    with pytest.raises(RuntimeError): retirement.restore(root, result['id'], confirm=True)
    assert snapshot(root) == before
    monkeypatch.setattr(retirement, '_restore_table', original)
    assert retirement.restore(root, result['id'], confirm=True)['restored']
    with closing(KingdeeStore(root / 'sqlite.db')) as core: assert core.setting('new-run') == {'id': 42}


def test_old_generated_id_highwater_survives_selective_restore(root):
    for name in ('cache.db', 'attendance.sqlite3'):
        with closing(sqlite3.connect(root / name)) as db:
            db.execute("UPDATE sqlite_sequence SET seq=500 WHERE name='attendance_records'"); db.commit()
    result = retire(root); retirement.restore(root, result['id'], confirm=True)
    for name in ('cache.db', 'attendance.sqlite3'):
        with closing(sqlite3.connect(root / name)) as db:
            assert db.execute("SELECT seq FROM sqlite_sequence WHERE name='attendance_records'").fetchone() == (500,)


def test_external_engine_fails_closed_without_local_deletion(root):
    before = snapshot(root)
    (root / 'jev.env').write_text('JEV_STORAGE_ENGINE="mysql"\n', encoding='utf-8')
    with pytest.raises(ValueError, match='外部核心库'): retirement.preview(root)
    assert snapshot(root) == before


def test_desktop_dispatch_has_separate_preview_delete_restore(root):
    from jev_workspace.desktop_control import dispatch
    p = dispatch(root, 'data-legacy-preview')
    r = dispatch(root, 'data-legacy-retire', {'fingerprint': p['fingerprint'], 'confirm': True})
    assert dispatch(root, 'data-legacy-restore', {'id': r['id'], 'confirm': True})['restored']

def test_desktop_host_legacy_maintenance_requests_preserve_payload_and_require_explicit_shape():
    from test_desktop_host import run
    requests = [
        {'id': 1, 'action': 'data-legacy-preview'},
        {'id': 2, 'action': 'data-legacy-retire', 'payload': {'fingerprint': 'a' * 64, 'confirm': True}},
        {'id': 3, 'action': 'data-legacy-restore-preview', 'payload': {'id': 'b' * 32}},
        {'id': 4, 'action': 'data-legacy-restore', 'payload': {'id': 'b' * 32, 'confirm': True}},
        {'id': 5, 'action': 'data-legacy-retire'},
    ]
    _, rows, controller, _ = run('\n'.join(json.dumps(r) for r in requests) + '\n')
    assert all(r['ok'] for r in rows[1:5]) and not rows[5]['ok']
    assert len(controller.calls) == 4
    assert controller.calls[1][1] == requests[1]['payload']


def test_restore_preview_is_readonly_and_history_tracks_separate_states(root):
    result = retire(root)
    before = snapshot(root)
    preview = retirement.preview_restore(root, result['id'])
    assert not preview['current_business_overwritten'] and snapshot(root) == before
    assert retirement.preview(root)['history'][0]['status'] == 'retired'
    retirement.restore(root, result['id'], confirm=True)
    assert retirement.preview(root)['history'][0]['status'] == 'restored'


def test_local_desktop_reports_safe_actionable_blocker(root):
    from jev_workspace.desktop_control import dispatch
    setting(root, KEY, {'schema': 1, 'tasks': {}})
    result = dispatch(root, 'data-legacy-preview')
    assert result['blocked'] and '迁入确认' in result['message']
    assert 'private' not in json.dumps(result)

def test_real_local_control_subprocess_uses_stdin_payload_for_retire_and_restore(root):
    import subprocess
    import sys
    def call(action, payload=None):
        completed = subprocess.run([sys.executable, '-m', 'jev_workspace', '--root', str(root),
                                    '--desktop-control', action], input=json.dumps(payload) if payload else '',
                                   capture_output=True, text=True, encoding='utf-8', timeout=30, check=False)
        assert completed.returncode == 0, completed.stdout
        response = json.loads(completed.stdout)
        assert response['ok']
        return response['result']
    p = call('data-legacy-preview')
    retired = call('data-legacy-retire', {'fingerprint': p['fingerprint'], 'confirm': True})
    assert call('data-legacy-restore-preview', {'id': retired['id']})['id'] == retired['id']
    assert call('data-legacy-restore', {'id': retired['id'], 'confirm': True})['restored']


def test_repeated_cleanup_rejected_without_new_archive(root):
    retire(root)
    files = list((root / 'backups').glob(retirement.PREFIX + '*'))
    p = retirement.preview(root)
    with pytest.raises(ValueError, match='不重复归档'):
        retirement.apply(root, p['fingerprint'], confirm=True)
    assert list((root / 'backups').glob(retirement.PREFIX + '*')) == files


def test_same_named_view_and_hardlinked_file_are_never_deleted(root):
    import os
    with closing(sqlite3.connect(root / 'cache.db')) as db:
        db.execute('DROP TABLE attendance_people')
        db.execute('CREATE VIEW attendance_people AS SELECT 1 AS ding_userid')
        db.commit()
    with pytest.raises(ValueError): retirement.preview(root)
    os.link(root / 'sqlite.db', root / 'not-owned.db')
    with pytest.raises(ValueError, match='硬链接'): retirement.preview(root)
    assert (root / 'not-owned.db').exists()


@pytest.mark.parametrize('database', ['cache', 'CACHE', 'CaChE'])
def test_configured_target_overlap_is_not_eligible_for_cleanup(root, database):
    with closing(KingdeeStore(root / 'sqlite.db')) as core: state = core.setting(KEY)
    state['targets'] = {'bad': {'engine': 'sqlite', 'database': database}}
    setting(root, KEY, state)
    with pytest.raises(ValueError, match='目标与旧库重叠'): retirement.preview(root)


@pytest.mark.parametrize('action', ['preview', 'apply', 'restore'])
def test_configuration_save_lock_excludes_maintenance_before_any_write(root, action):
    from jev_workspace.settings_api import configuration_lock
    before = retirement.preview(root)
    files = list((root / 'backups').glob(retirement.PREFIX + '*'))
    with configuration_lock(root / 'jev.env'), pytest.raises(ValueError, match='主机配置正在保存'):
        if action == 'preview': retirement.preview(root)
        elif action == 'apply': retirement.apply(root, before['fingerprint'], confirm=True)
        else: retirement.restore(root, 'a' * 32, confirm=True)
    assert retirement.preview(root)['fingerprint'] == before['fingerprint']
    assert list((root / 'backups').glob(retirement.PREFIX + '*')) == files


def test_host_alignment_named_actions_require_payload():
    from test_desktop_host import run
    actions = ['data-legacy-align-preview', 'data-legacy-align', 'data-legacy-unalign-preview', 'data-legacy-unalign']
    payload = {'id': 'b' * 32, 'fingerprint': 'a' * 64, 'confirm': True}
    requests = [{'id': i + 1, 'action': action, 'payload': payload} for i, action in enumerate(actions)]
    requests += [{'id': i + 5, 'action': action} for i, action in enumerate(actions)]
    _, rows, controller, _ = run('\n'.join(json.dumps(r) for r in requests) + '\n')
    assert all(r['ok'] for r in rows[1:5]) and not any(r['ok'] for r in rows[5:9])
    assert len(controller.calls) == 4
    assert all(call[1] == payload for call in controller.calls)
