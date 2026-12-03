"""Explicit same-core audit rotation: capacity recovery, no history/authority loss."""
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier

import pytest
from fastapi import HTTPException

from test_collection_principals import ADMIN, PASSWORD, create, definition, domain
from jev_workspace.collection.principal_audit import PREFIX, PrincipalAudit, digest
from jev_workspace.collection.principals import KEY, Principals
from jev_workspace.collection.repository import CollectionConflict
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.releases.data_compatibility import principal_capabilities


def archive(service):
    p = service.preview(ADMIN)
    return service.archive(p['revision'], p['fingerprint'], True, ADMIN)


def test_full_capacity_recovers_without_losing_history_or_changing_tokens(domain):
    principals, auth = domain
    create(principals)
    revoked, _ = auth.login('collection:operator', PASSWORD, 'old')
    principals.save(1, 'operator', definition(name='Updated'), ADMIN)
    token, actor = auth.login('collection:operator', PASSWORD, 'new')
    before = principals.read()
    before['audit'] = [before['audit'][-1] | {'revision': i} for i in range(1, 10001)]
    before['revision'] = 10000
    principals.store.put_setting(KEY, before)
    with pytest.raises(ValueError, match='审计'):
        principals.save(10000, 'operator', definition(name='Blocked'), ADMIN)
    assert principals.read() == before
    service = PrincipalAudit(principals.store)
    result = archive(service)
    after = principals.read()
    assert after['accounts'] == before['accounts']
    assert after['revision'] == 10001 and len(after['audit']) == 1
    assert not any(result[k] for k in ('accounts_changed','tokens_revoked','history_deleted'))
    assert auth.get(token) == actor and auth.get(revoked) is None
    rows = []
    for offset in range(0, 10000, 50):
        page = service.page(ADMIN, archive_id=result['archive_id'], offset=offset)
        assert page['integrity_verified'] and len(page['items']) == 50
        rows.extend(page['items'])
    assert rows == list(reversed(before['audit']))
    assert principals.list(ADMIN)['archived_audit_count'] == 10000
    assert len(principals.list(ADMIN)['audit']) == 1
    principals.save(10001, 'operator', definition(name='Recovered'), ADMIN)
    assert principals.read()['revision'] == 10002
    assert 'collection_principal_audit_archive_v1' in principal_capabilities(json.dumps(after))


def test_chain_restart_and_no_empty_archive_loop(domain):
    principals, _ = domain; create(principals)
    service = PrincipalAudit(principals.store)
    first = archive(service)
    assert not service.preview(ADMIN)['can_archive']
    with pytest.raises(ValueError, match='没有可归档'):
        archive(service)
    principals.save(2, 'operator', definition(name='Next'), ADMIN)
    second = archive(service)
    with KingdeeStoreContext(principals.store.path) as restarted:
        page = PrincipalAudit(restarted).page(ADMIN, archive_id=second['archive_id'])
        assert page['older_archive'] == first['archive_id'] and page['total'] == 2
        assert PrincipalAudit(restarted).page(ADMIN)['older_archive'] == second['archive_id']
    assert 'password_hash' not in json.dumps(page)


from contextlib import closing as _closing

def KingdeeStoreContext(path):
    return _closing(KingdeeStore(path))


@pytest.mark.parametrize('confirm', [False, None, 1, 'true'])
def test_explicit_confirmation_required(domain, confirm):
    principals, _ = domain; create(principals)
    service = PrincipalAudit(principals.store); p = service.preview(ADMIN)
    with pytest.raises(ValueError):
        service.archive(p['revision'], p['fingerprint'], confirm, ADMIN)
    assert principals.read()['revision'] == 1


def test_stale_fingerprint_and_revision_do_not_write(domain):
    principals, _ = domain; create(principals)
    service = PrincipalAudit(principals.store); p = service.preview(ADMIN)
    principals.save(1, 'operator', definition(name='Next'), ADMIN)
    with pytest.raises(CollectionConflict):
        service.archive(p['revision'], p['fingerprint'], True, ADMIN)
    with pytest.raises(CollectionConflict):
        service.archive(2, p['fingerprint'], True, ADMIN)
    assert 'archive_head' not in principals.read()


@pytest.mark.parametrize('action', ['preview','page','archive'])
def test_non_admin_denied(domain, action):
    principals, auth = domain; create(principals)
    _, actor = auth.login('collection:operator', PASSWORD, 'reader')
    service = PrincipalAudit(principals.store)
    with pytest.raises(HTTPException) as error:
        if action == 'archive': service.archive(1, digest(principals.read()), True, actor)
        else: getattr(service, action)(actor)
    assert error.value.status_code == 403


@pytest.mark.parametrize('value', ['../sqlite.db','x'*32, 'a'*31])
def test_archive_id_validation(domain, value):
    with pytest.raises(ValueError): PrincipalAudit(domain[0].store).page(ADMIN, archive_id=value)


def test_integrity_failure_returns_no_partial_history(domain):
    principals, _ = domain; create(principals)
    service = PrincipalAudit(principals.store); result = archive(service)
    key = PREFIX + result['archive_id']; blob = principals.store.setting(key)
    blob['records'][0]['actor'] = 'modified'
    principals.store.put_setting(key, blob)
    with pytest.raises(ValueError, match='完整性'):
        service.page(ADMIN, archive_id=result['archive_id'])


def assert_atomic_rollback(store, monkeypatch):
    before = {'revision': 1, 'data': 'original'}
    store.put_setting('atomic-audit-live', before)
    original = store.dml.upsert_setting
    def failure(name, value):
        if name == 'atomic-audit-live': raise RuntimeError('injected second-write failure')
        return original(name, value)
    with monkeypatch.context() as patch:
        patch.setattr(type(store.dml), 'upsert_setting', lambda self, name, value: failure(name, value))
        with pytest.raises(RuntimeError, match='injected'):
            store.compare_and_archive_setting('atomic-audit-live', before, {'revision': 2}, 'atomic-audit-batch', before)
    assert store.setting('atomic-audit-live') == before
    assert store.setting('atomic-audit-batch') is None
    store.put_setting('atomic-audit-batch', {'existing': True})
    with pytest.raises(Exception):
        store.compare_and_archive_setting('atomic-audit-live', before, {'revision': 2}, 'atomic-audit-batch', before)
    assert store.setting('atomic-audit-live') == before
    assert store.setting('atomic-audit-batch') == {'existing': True}


def test_pair_write_rollback_and_collision(domain, monkeypatch):
    assert_atomic_rollback(domain[0].store, monkeypatch)


def test_concurrent_archive_one_winner_across_connections(domain):
    principals, _ = domain; create(principals)
    service = PrincipalAudit(principals.store); p = service.preview(ADMIN); barrier = Barrier(2)
    def attempt(_):
        with KingdeeStoreContext(principals.store.path) as store:
            barrier.wait(timeout=5)
            try:
                return PrincipalAudit(store).archive(p['revision'], p['fingerprint'], True, ADMIN)
            except CollectionConflict:
                return None
    with ThreadPoolExecutor(2) as pool: results = list(pool.map(attempt, range(2)))
    assert sum(r is not None for r in results) == 1
    assert principals.read()['archive_batches'] == 1


def test_preview_empty_and_list_bounded(domain):
    principals, _ = domain
    assert not PrincipalAudit(principals.store).preview(ADMIN)['can_archive']
    create(principals); state = principals.read()
    state['audit'] *= 51; principals.store.put_setting(KEY, state)
    result = principals.list(ADMIN)
    assert result['audit_count'] == 51 and len(result['audit']) == 50
