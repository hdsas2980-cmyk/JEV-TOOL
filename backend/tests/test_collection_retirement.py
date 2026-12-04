"""Published tasks retire explicitly without deleting records or resurrecting legacy work."""
from copy import deepcopy
from datetime import UTC, datetime
from threading import Event

import pytest
from fastapi.testclient import TestClient
from test_collection_service import Source, definition
from test_collection_service import setup as setup  # noqa: PLC0414 - pytest fixture registration

from jev_workspace.collection.repository import KEY, CollectionConflict
from jev_workspace.collection.resources import Resources
from jev_workspace.collection.service import RUNS_KEY
from jev_workspace.collection.mqtt_retirement import SESSIONS_KEY
from jev_workspace.releases.data_compatibility import collection_capabilities


def published(setup):
    service, resources, identifier, root = setup
    resources.target_store(root, 'local').initialize()
    service.publish(3, identifier)
    return service, resources, identifier, root


def test_retirement_preserves_releases_data_watermark_sessions_and_ownership(setup):
    service, resources, identifier, root = published(setup)
    service.start(identifier, 1)
    service._pool.shutdown(wait=True)
    before = deepcopy(resources.read()['tasks'][identifier]['releases'])
    service.store.put_setting('collection-database-progress-v1', {identifier: {'revision': 7}})
    service.store.put_setting(SESSIONS_KEY, {identifier: {'attempted_at': 'fixture'}})
    state = resources.read()
    state['legacy_import'] = {'task_id': identifier, 'ownership_transferred': True}
    service.store.put_setting(KEY, state)
    service._due[identifier] = datetime.now(UTC)
    with pytest.raises(ValueError, match='确认'):
        service.archive(4, identifier)
    result = service.archive(4, identifier, confirm=True)
    assert result['revision'] == 5
    assert result['item']['archived'] and result['item']['archived_at']
    assert result['item']['releases'] == before
    assert resources.target_store(root, 'local').status()['rows'] == 1
    assert service.store.setting('collection-database-progress-v1')[identifier]['revision'] == 7
    assert service.store.setting(SESSIONS_KEY)[identifier]['attempted_at'] == 'fixture'
    assert resources.read()['legacy_import']['ownership_transferred'] is True
    assert identifier not in service.schedule_status()['next_due']
    assert service.runs()[0]['status'] == 'completed'
    with pytest.raises(ValueError):
        service.start(identifier, 1)
    with pytest.raises(ValueError):
        service.publish(5, identifier)
    with pytest.raises(ValueError):
        resources.save(5, definition(), identifier)
    # Retirement must not let later resource mutation rewrite historical identity.
    with pytest.raises(ValueError, match='引用'):
        resources.save_resource(5, 'applications', 'app', {'name':'new','app_key':'different','app_secret':'OTHER'})
    with pytest.raises(ValueError, match='引用'):
        resources.delete_resource(5, 'applications', 'app')


def test_retirement_requires_disabled_schedule_and_current_revision(setup):
    service, resources, identifier, _ = published(setup)
    state = resources.read()
    state['tasks'][identifier]['schedule_enabled'] = True
    service.store.put_setting(KEY, state)
    with pytest.raises(CollectionConflict, match='停用计划'):
        service.archive(4, identifier, confirm=True)
    assert resources.read() == state
    state['tasks'][identifier]['schedule_enabled'] = False
    service.store.put_setting(KEY, state)
    with pytest.raises(CollectionConflict, match='刷新'):
        service.archive(3, identifier, confirm=True)
    assert resources.read() == state


def test_running_and_cancelling_tasks_cannot_retire(setup, monkeypatch):
    service, resources, identifier, _ = published(setup)
    entered, release = Event(), Event()
    class Blocking(Source):
        def fetch_people(self):
            entered.set()
            assert release.wait(5)
            return super().fetch_people()
    monkeypatch.setattr(Resources, 'application_client', lambda *_, **kw: Blocking())
    try:
        run = service.start(identifier, 1)
        assert entered.wait(2)
        with pytest.raises(CollectionConflict, match='执行、排队'):
            service.archive(4, identifier, confirm=True)
        service.cancel(run['id'])
        with pytest.raises(CollectionConflict, match='停止中'):
            service.archive(4, identifier, confirm=True)
        assert not resources.read()['tasks'][identifier]['archived']
    finally:
        release.set()
    service._pool.shutdown(wait=True)
    assert service.archive(4, identifier, confirm=True)['item']['archived']


def test_unknown_durable_active_run_blocks_retirement(setup):
    service, _, identifier, _ = published(setup)
    service.store.put_setting(RUNS_KEY, [{'id': 'orphan', 'task_id': identifier, 'status': 'running'}])
    with pytest.raises(CollectionConflict, match='尚未确认'):
        service.archive(4, identifier, confirm=True)


def test_imported_task_cannot_be_retired_before_handover(setup):
    service, resources, identifier, _ = setup
    state = resources.read()
    state['legacy_import'] = {'task_id': identifier, 'ownership_transferred': False}
    service.store.put_setting(KEY, state)
    with pytest.raises(CollectionConflict, match='尚未交接'):
        service.archive(3, identifier, confirm=True)
    assert resources.read() == state


def test_retirement_requires_new_release_capability(setup):
    import json
    service, resources, identifier, _ = published(setup)
    service.archive(4, identifier, confirm=True)
    assert 'collection_task_retirement_v1' in collection_capabilities(json.dumps(resources.read()))


def test_api_archive_confirmation_csrf_auth_and_readonly_history(admin):
    resources = admin.app.state.collection_service.resources
    item = resources.save(0, definition())['item']
    identifier = item['id']
    url = '/v1/collection/tasks/archive?identifier=' + identifier
    body = {'expected_revision': 1, 'confirm': True}
    anonymous = TestClient(admin.app)
    try:
        assert anonymous.get('/v1/collection/tasks?archived=true').status_code == 401
        assert anonymous.post(url, json=body).status_code == 401
    finally:
        anonymous.close()
    csrf = admin.headers.pop('X-JEV-CSRF')
    assert admin.post(url, json=body).status_code == 403
    admin.headers['X-JEV-CSRF'] = csrf
    assert admin.post(url, json=body | {'confirm': False}).status_code == 422
    result = admin.post(url, json=body)
    assert result.status_code == 200, result.text
    assert admin.get('/v1/collection/tasks').json()['items'] == []
    archived = admin.get('/v1/collection/tasks?archived=true').json()['items']
    assert len(archived) == 1 and archived[0]['id'] == identifier
    assert archived[0]['draft'] == item['draft']
    assert admin.post(url, json={'expected_revision': 2, 'confirm': True}).status_code == 422
    assert resources.read()['revision'] == 2


def test_archived_drafts_free_active_capacity_without_erasing_history(setup):
    service, resources, _, _ = setup
    state = resources.read()
    template = next(iter(state['tasks'].values()))
    state['tasks'] = {str(i): deepcopy(template) | {'id': str(i), 'archived': True} for i in range(200)}
    service.store.put_setting(KEY, state)
    resources.save(3, definition())
    assert len(resources.read()['tasks']) == 201


def test_archived_database_progress_remains_readonly(setup):
    from test_collection_database_job import definition as db_definition
    service, resources, identifier, _ = setup
    state = resources.read()
    task = state['tasks'][identifier]
    task['draft'] = db_definition().model_dump(mode='json')
    service.store.put_setting(KEY, state)
    service.progress_store.save(identifier, 0, {'after': None, 'scan': None})
    service.archive(3, identifier, confirm=True)
    before = service.progress_store.read(identifier)
    assert service.database_progress(identifier)['revision'] == 1
    with pytest.raises(CollectionConflict, match='只读'):
        service.reset_database_progress(identifier, 4, 1, True)
    assert service.progress_store.read(identifier) == before


def test_failed_archive_cas_preserves_task_and_scheduler_state(setup, monkeypatch):
    service, resources, identifier, _ = published(setup)
    before = resources.read()
    due = datetime.now(UTC)
    service._due[identifier] = due
    def fail(*_):
        raise ValueError('CAS conflict')
    monkeypatch.setattr(service.store, 'compare_and_put_setting', fail)
    with pytest.raises(CollectionConflict):
        service.archive(4, identifier, confirm=True)
    assert resources.read() == before
    assert service._due[identifier] == due


def test_archive_during_shutdown_refuses_without_writing(setup):
    service, resources, identifier, _ = setup
    service.close()
    before = resources.read()
    with pytest.raises(CollectionConflict, match='停止'):
        service.archive(3, identifier, confirm=True)
    assert resources.read() == before
