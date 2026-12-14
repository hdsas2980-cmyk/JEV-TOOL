from copy import deepcopy

import pytest


def test_copy_requires_admin_csrf_and_current_version(client, admin, config):
    original = admin.post('/v1/integration/tasks', json=config).json()
    url = '/v1/integration/tasks/api-roundtrip/copy'
    for payload in ({}, {'expected_version': 0}, {'expected_version': '1'},
                    {'expected_version': 1, 'enabled': True}):
        assert admin.post(url, json=payload).status_code == 422
    assert admin.post(url, json={'expected_version': 9}).status_code == 409
    assert admin.post(url, json={'expected_version': 1}, headers={'X-JEV-CSRF': ''}).status_code == 403
    assert admin.post('/v1/integration/tasks/missing/copy', json={'expected_version': 1}).status_code == 404
    assert admin.get('/v1/integration/tasks/api-roundtrip').json() == original
    assert len(admin.get('/v1/integration/tasks').json()['items']) == 1
    admin.post('/v1/workspace/logout')
    assert client.post(url, json={'expected_version': 1}).status_code == 401


@pytest.mark.parametrize('enabled', [False, True])
def test_copy_preserves_configuration_not_identity_evidence_or_history(admin, config, enabled):
    store = admin.app.state.kingdee_service.store
    config.update(version=7, enabled=enabled, status='enabled' if enabled else 'saved',
                  execution_mode='schedule', schedule='每隔 15 分钟')
    config['target_options'].update(
        target_metadata_review={'checked_at': 'old-check'},
        confirmation_records=[{'item': {'field': 'sample'}, 'confirmed': True, 'evidence': 'old'}],
        confirmation_review_binding={'source': 'old-binding'},
        business_parameters={'source': {'business_field': 's.code'}},
    )
    store.put_setting('integration-config:api-roundtrip', deepcopy(config))
    original = admin.get('/v1/integration/tasks/api-roundtrip').json()
    store.put_integration_run({'run_id': 'original-history', 'config_id': config['id'],
                              'started_at': '2026-11-24T00:00:00Z'})
    tables = ['integration_runs', 'kingdee_outbox', 'integration_test_evidence',
              'integration_trigger_keys', 'integration_trigger_claims']
    before = {t: store._connection.execute(f'SELECT * FROM {t}').fetchall() for t in tables}
    response = admin.post('/v1/integration/tasks/api-roundtrip/copy', json={'expected_version': 7})
    assert response.status_code == 200, response.text
    copied = response.json()
    assert copied['id'] != original['id'] and copied['id'].startswith('task-')
    assert copied['name'] == original['name'] + '（副本）'
    assert copied['published_version'] is None and copied['has_unpublished_changes']
    assert copied['created_at'] is not None and original['created_at'] is None
    assert copied['created_at_source'] == 'created' and original['created_at_source'] is None
    assert copied['version'] == 1 and copied['enabled'] is False and copied['status'] == 'saved'
    for key, value in original.items():
        if key not in {'id', 'name', 'version', 'enabled', 'status', 'target_options', 'revision', 'published_version', 'has_unpublished_changes', 'published_at', 'created_at', 'created_at_source', 'modified_at'}:
            assert copied[key] == value, key
    assert copied['target_options']['shared_context'] == original['target_options']['shared_context']
    assert copied['target_options']['business_parameters'] == original['target_options']['business_parameters']
    for key in ('target_metadata_review', 'confirmation_records', 'confirmation_review_binding'):
        assert key not in copied['target_options']
    assert admin.get('/v1/integration/tasks/api-roundtrip').json() == original
    for table in tables:
        assert store._connection.execute(f'SELECT * FROM {table}').fetchall() == before[table]
    copied['mappings'][0]['expression']['value'] = 's.other_code'
    assert admin.put('/v1/integration/tasks/' + copied['id'], json=copied).status_code == 200
    assert admin.get('/v1/integration/tasks/api-roundtrip').json() == original
    another = admin.post('/v1/integration/tasks/api-roundtrip/copy', json={'expected_version': 7})
    assert another.status_code == 200 and another.json()['id'] != copied['id']
    assert len(admin.get('/v1/integration/tasks').json()['items']) == 3
