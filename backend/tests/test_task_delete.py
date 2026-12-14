import threading
from concurrent.futures import ThreadPoolExecutor

import pytest


def test_delete_requires_admin_csrf_and_version(client, admin, config):
    saved = admin.put('/v1/integration/tasks/api-roundtrip', json=config).json()
    url = '/v1/integration/tasks/api-roundtrip'
    assert admin.delete(url).status_code == 422
    assert admin.delete(url, params={'expected_version': 0}).status_code == 422
    assert admin.delete(url, params={'expected_version': 999}).status_code == 409
    assert admin.delete(url, params={'expected_version': 1}, headers={'X-JEV-CSRF': ''}).status_code == 403
    assert admin.get(url).json() == saved
    admin.post('/v1/workspace/logout')
    assert client.delete(url, params={'expected_version': 1}).status_code == 401


@pytest.mark.parametrize('enabled', [False, True])
def test_delete_removes_only_config_and_archives_for_recovery(admin, config, enabled):
    store = admin.app.state.kingdee_service.store
    config.update(version=7, enabled=enabled, status='enabled' if enabled else 'saved')
    store.put_setting('integration-config:api-roundtrip', config)
    store.put_setting('source:unchanged', {'id': 'unchanged'})
    store.put_integration_run({'run_id': 'history-1', 'config_id': config['id'], 'started_at': '2026-11-24T00:00:00Z'})
    with store._connection:
        store._connection.execute(
            "INSERT INTO integration_test_evidence (evidence_id, task_id, task_version, kind, title, detail, "
            "status, created_at, author, snapshot_json, sequence) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("audit-1", config["id"], 7, "command_release", "isolated audit", "retain after deletion",
             "verified", "2026-11-24T00:00:00Z", "test", "{}", 1),
        )
    preserved_tables = ['kingdee_outbox', 'integration_runs', 'integration_test_evidence', 'integration_trigger_keys', 'integration_trigger_claims']
    before = {table: store._connection.execute(f'SELECT * FROM {table}').fetchall() for table in preserved_tables}
    response = admin.delete('/v1/integration/tasks/api-roundtrip', params={'expected_version': 7})
    assert response.status_code == 200, response.text
    assert response.json()['history_preserved'] and response.json()['recovery_snapshot_saved']
    assert response.json()['target_written'] is False
    assert admin.get('/v1/integration/tasks/api-roundtrip').status_code == 404
    assert admin.get('/v1/integration/tasks').json()['items'] == []
    assert store.setting('source:unchanged') == {'id': 'unchanged'}
    for table in preserved_tables:
        assert store._connection.execute(f'SELECT * FROM {table}').fetchall() == before[table]
    archived = store.settings('integration-deleted-config:api-roundtrip:')
    assert len(archived) == 1 and archived[0]['config'] == config and archived[0]['deleted_at']
    assert admin.delete('/v1/integration/tasks/api-roundtrip', params={'expected_version': 7}).status_code == 404
    assert admin.put('/v1/integration/tasks/api-roundtrip', json=config).status_code == 409


def test_delete_waits_for_active_execution_gate(admin, config):
    service = admin.app.state.kingdee_service
    saved = admin.put('/v1/integration/tasks/api-roundtrip', json=config).json()
    started = threading.Event()
    def delete():
        started.set()
        return admin.delete('/v1/integration/tasks/api-roundtrip', params={'expected_version': saved['version'], 'expected_revision': saved['revision']})
    with ThreadPoolExecutor(max_workers=1) as pool:
        with service._dispatch_lock.reader():
            future = pool.submit(delete)
            assert started.wait(2)
            assert service.configurations.get_draft(config['id']) is not None
            assert not future.done()
        assert future.result(timeout=5).status_code == 200


def test_atomic_archive_rejects_concurrent_change_and_rolls_back(admin, config):
    store = admin.app.state.kingdee_service.store
    name = 'integration-config:api-roundtrip'
    store.put_setting(name, config)
    newer = config | {'version': 2}
    store.put_setting(name, newer)
    with pytest.raises(ValueError):
        store.archive_and_delete_setting(name, config, 'archive-test')
    assert store.setting(name) == newer
    assert store.setting('archive-test') is None
    store.put_setting('archive-test', {'unchanged': True})
    with pytest.raises(Exception):
        store.archive_and_delete_setting(name, newer, 'archive-test')
    assert store.setting(name) == newer
