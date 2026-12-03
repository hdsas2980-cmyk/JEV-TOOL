"""Inventory never authorizes or performs legacy data deletion."""
import json
import sqlite3
from copy import deepcopy

import pytest

from jev_workspace.collection.retirement_inventory import (
    local_inventory,
    metadata_inventory,
)
from jev_workspace.core.attendance.storage import AttendanceStore


def test_empty_install_inventory_does_not_create_files(tmp_path):
    result = local_inventory(tmp_path)
    assert result['legacy_tables'] == []
    assert list(tmp_path.iterdir()) == []
    assert not result['deletion_authorized']


def test_only_exact_legacy_tables_counted_and_target_records_untouched(tmp_path):
    legacy = AttendanceStore(tmp_path / 'cache.db', job_path=tmp_path / 'sqlite.db')
    legacy.close()
    target = tmp_path / 'JEV_SC.db'
    target.write_bytes(b'Not read by legacy inventory')
    result = local_inventory(tmp_path)
    assert {row['table'] for row in result['legacy_tables']} == {'attendance_people', 'attendance_records', 'attendance_sync_jobs'}
    assert all(row['recognized'] and row['rows'] == 0 for row in result['legacy_tables'])
    assert target.read_bytes() == b'Not read by legacy inventory'
    assert not result['target_records_read']
    with sqlite3.connect(tmp_path / 'cache.db') as db:
        assert db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='attendance_records'").fetchone()[0] == 1


def test_schema_drift_and_same_named_view_block_cleanup(tmp_path):
    with sqlite3.connect(tmp_path / 'cache.db') as db:
        db.executescript('CREATE TABLE attendance_people(id INTEGER); CREATE VIEW attendance_records AS SELECT 1 AS id;')
    result = local_inventory(tmp_path)
    assert len(result['legacy_tables']) == 2
    assert all(not row['recognized'] and row['rows'] is None for row in result['legacy_tables'])


def test_mqtt_inventory_classifies_historical_releases_and_sanitizes_secrets():
    state = {'revision': 9, 'brokers': {'broker': {'password': 'NEVER_RETURN'}}, 'targets': {
        'target': {'engine': 'sqlite', 'password': 'NEVER_RETURN'}}, 'tasks': {
        'mqtt': {'draft': {'source': {'kind': 'mqtt.subscription'}}},
        'historical': {'draft': {'source': {'kind': 'database.reader'}}, 'releases': [{'definition': {'source': {'kind': 'mqtt.subscription'}}}]},
        'ding': {'draft': {'source': {'kind': 'dingtalk.attendance'}}}},
        'checkpoints': {'partial': {'editor': {'kind': 'mqtt.subscription', 'values': {'name': 'NEVER_RETURN'}}}}}
    before = deepcopy(state)
    result = metadata_inventory(state, runs=[{'id': 'run', 'task_id': 'mqtt', 'status': 'running', 'error': 'NEVER_RETURN'}],
        sessions={'session': {'secret': 'NEVER_RETURN'}}, module_record={'values': {
            'JEV_DINGTALK_APP_SECRET': 'NEVER_RETURN', 'JEV_ATTENDANCE_SCHEDULER_ENABLED': '1', 'JEV_OCR_OPTION': '1'}})
    assert state == before
    assert result['mqtt']['tasks'] == ['historical', 'mqtt']
    assert result['mqtt']['active_run_ids'] == ['run']
    assert result['mqtt']['checkpoints'] == ['partial']
    assert result['preserved_task_count'] == 1
    assert result['protected_targets'][0]['database'] == 'JEV_SC'
    assert result['legacy_module_keys'] == ['JEV_ATTENDANCE_SCHEDULER_ENABLED', 'JEV_DINGTALK_APP_SECRET']
    assert 'NEVER_RETURN' not in json.dumps(result)
    assert not result['deletion_authorized']


def test_inventory_does_not_follow_symlink(tmp_path):
    external = tmp_path / 'outside.db'
    external.write_bytes(b'untouched')
    link = tmp_path / 'cache.db'
    try:
        link.symlink_to(external)
    except OSError:
        pytest.skip('OS does not grant symlink creation')
    with pytest.raises(ValueError, match='链接'):
        local_inventory(tmp_path)
