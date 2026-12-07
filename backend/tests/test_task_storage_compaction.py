"""No real target calls. Exact task semantics, races, backup and repeat writes."""
import json
import sqlite3
from contextlib import closing
from copy import deepcopy

import pytest

from jev_workspace.core.integrations.configuration import (
    IntegrationConfig,
    IntegrationConfigurations,
    execution_setting,
)
from jev_workspace.core.integrations.task_storage import compact_task_setting
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.persistence import json_dumps
from jev_workspace.integration_storage_maintenance import compact_database

NAME = 'integration-config:api-roundtrip'


@pytest.fixture
def published(config):
    value = IntegrationConfig.from_dict(dict(config, version=4, enabled=True, status='enabled')).to_dict()
    value['target_options']['target_metadata_review'] = {
        'profile_id': 'bound-target', 'account_id': 'bound-account', 'operation': 'Save',
        'checked_at': '2026-12-05T00:00:00Z',
        'fields': [{'path': f'Model.FField{i}', 'label': f'目标字段{i}', 'value_type': 'text',
                    'requirement': {'level': 'optional'}, 'description': 'target evidence ' * 12} for i in range(350)]}
    value['_release'] = {'schema': 1, 'published': True, 'revision': 8,
        'created_at': '2026-12-04T00:00:00Z', 'created_at_source': 'created',
        'published_at': '2026-12-05T00:00:00Z',
        'draft': deepcopy(IntegrationConfig.from_dict(dict(value, enabled=False, status='saved')).to_dict())}
    return value


def seed(path, published):
    store = KingdeeStore(path)
    # Seed the old exact on-disk representation, bypassing new write compaction.
    with store._connection:
        store._connection.execute('INSERT INTO kingdee_settings(name,value_json) VALUES (?,?)', (NAME, json_dumps(published)))
        store._connection.execute('INSERT INTO kingdee_settings(name,value_json) VALUES (?,?)', ('other-module', '{"keep":true}'))
    store.close()


def test_clean_draft_is_omitted_without_changing_any_view(published):
    before = deepcopy(published)
    result = compact_task_setting(NAME, published)
    assert published == before and 'draft' not in result['_release']
    assert IntegrationConfigurations._draft_view(result) == IntegrationConfigurations._draft_view(before)
    assert execution_setting(NAME, result) == execution_setting(NAME, before)
    assert result['target_options']['target_metadata_review'] == before['target_options']['target_metadata_review']
    assert len(json_dumps(result)) < len(json_dumps(before)) * .55
    assert compact_task_setting(NAME, result) == result


@pytest.mark.parametrize('change', ['name', 'metadata', 'timestamp', 'expression', 'extra', 'unpublished', 'schema', 'incomplete'])
def test_nonredundant_or_untrusted_draft_is_not_removed(published, change):
    value = deepcopy(published)
    draft = value['_release']['draft']
    if change == 'name': draft['name'] += ' different'
    elif change == 'metadata': draft['target_options']['target_metadata_review']['fields'][0]['label'] = 'changed'
    elif change == 'timestamp': draft['target_options']['target_metadata_review']['checked_at'] = 'different read'
    elif change == 'expression': draft['mappings'][0]['expression'] = {'kind': 'constant', 'value': 'different'}
    elif change == 'extra': draft['unknown_future_field'] = 'do not discard'
    elif change == 'unpublished': value['_release']['published'] = False
    elif change == 'schema': value['_release']['schema'] = 999
    else: value['source_entities'] = []
    assert compact_task_setting(NAME, value) == value


def test_editor_progress_survives_without_full_duplicate(published):
    state = {'step': 'mapping', 'filter_text': 's.code = "A"', 'filter_dirty': False,
             'mapping_texts': [{'target': 'Model.FNumber', 'ast': 'field', 'text': 's.code'}]}
    published['_release']['editor_state'] = deepcopy(state)
    published['_release']['draft']['editor_state'] = deepcopy(state)
    compact = compact_task_setting(NAME, published)
    assert 'draft' not in compact['_release']
    assert IntegrationConfigurations._draft_view(compact) == IntegrationConfigurations._draft_view(published)
    assert IntegrationConfigurations._draft_view(compact)['editor_state'] == state


@pytest.mark.parametrize('namespace', ['source:test', 'collection-workspace-v1', 'integration-deleted-config:old'])
def test_other_namespaces_are_not_rewritten(published, namespace):
    assert compact_task_setting(namespace, published) is published


@pytest.mark.parametrize('write', ['put', 'cas-new', 'cas-update', 'archive', 'batch-new', 'batch-update'])
def test_every_mutable_settings_write_uses_compaction(tmp_path, published, write):
    store = KingdeeStore(tmp_path / 'sqlite.db')
    try:
        if write == 'put': store.put_setting(NAME, published)
        elif write == 'cas-new': store.compare_and_put_setting(NAME, None, published)
        elif write in ('cas-update', 'archive', 'batch-update'):
            store.put_setting(NAME, {'old': True})
            if write == 'cas-update': store.compare_and_put_setting(NAME, {'old': True}, published)
            elif write == 'archive': store.compare_and_archive_setting(NAME, {'old': True}, published, 'history:one', {'old': True})
            else: store.compare_and_archive_settings({NAME: {'old': True}}, {NAME: published}, 'history:one', {'old': True})
        else: store.compare_and_archive_settings({NAME: None}, {NAME: published}, 'history:one', {'old': True})
        saved = store.setting(NAME)
        assert 'draft' not in saved['_release']
        assert IntegrationConfigurations(store).get_draft('api-roundtrip') == IntegrationConfigurations._draft_view(published)
        assert store.settings('integration-config:') == [saved]
        assert store.settings_page('integration-config:')[0]['value'] == saved
        with pytest.raises(ValueError, match='其他操作'):
            store.compare_and_put_setting(NAME, published, published)
    finally:
        store.close()


def test_repeated_publish_status_discard_and_save_cycles_do_not_regrow(tmp_path, published):
    store = KingdeeStore(tmp_path / 'sqlite.db')
    repo = IntegrationConfigurations(store)
    try:
        store.put_setting(NAME, published)
        stable = execution_setting(NAME, store.setting(NAME))
        for i in range(5):
            draft = repo.get_draft('api-roundtrip')
            changed = repo.save_draft(dict(draft, remark=f'changed {i}'))
            assert store.setting(NAME)['_release']['draft']['remark'] == f'changed {i}'
            assert execution_setting(NAME, store.setting(NAME)) == stable
            # Discard uses the existing release, without publishing or bumping version.
            restored = repo.discard_draft('api-roundtrip', expected_version=changed['version'], expected_revision=changed['revision'])
            assert restored['version'] == 4 and not restored['has_unpublished_changes']
            assert 'draft' not in store.setting(NAME)['_release']
        draft = repo.save_draft(dict(repo.get_draft('api-roundtrip'), remark='publish this'))
        result = repo.publish('api-roundtrip', expected_version=draft['version'], expected_revision=draft['revision'])
        assert result['version'] == 5 and 'draft' not in store.setting(NAME)['_release']
        for enabled in [False, True, False]:
            result = repo.set_status('api-roundtrip', enabled=enabled, expected_version=result['version'], expected_revision=result['revision'])
            assert result['enabled'] is enabled and result['version'] == 5
            assert 'draft' not in store.setting(NAME)['_release']
    finally:
        store.close()


def test_backup_preview_cleanup_integrity_and_repeat(tmp_path, published):
    path, backup = tmp_path / 'sqlite.db', tmp_path / 'before.db'
    seed(path, published)
    with closing(sqlite3.connect(path)) as db:
        before = list(db.execute('SELECT name,value_json FROM kingdee_settings ORDER BY name'))
    preview = compact_database(path)
    assert preview['tasks_compacted'] == 1 and not preview['committed'] and not backup.exists()
    with pytest.raises(ValueError, match='备份'):
        compact_database(path, apply=True)
    report = compact_database(path, apply=True, backup=backup, vacuum=True)
    assert report['committed'] and report['vacuum_completed'] and report['non_task_data_unchanged']
    assert report['file_bytes_after'] < report['file_bytes_before'] and report['free_pages_after'] == 0
    with closing(sqlite3.connect(backup)) as db:
        assert list(db.execute('SELECT name,value_json FROM kingdee_settings ORDER BY name')) == before
    store = KingdeeStore(path, initialize=False)
    try:
        assert IntegrationConfigurations(store).get_draft('api-roundtrip') == IntegrationConfigurations._draft_view(published)
        assert store.setting('other-module') == {'keep': True}
    finally: store.close()
    assert compact_database(path, apply=True, backup=tmp_path / 'unused.db')['tasks_compacted'] == 0
    assert not (tmp_path / 'unused.db').exists()


def test_online_cleanup_preserves_old_reader_editor_state(tmp_path, published):
    published['_release']['editor_state'] = {'step': 'mapping'}
    published['_release']['draft']['editor_state'] = {'step': 'mapping'}
    path = tmp_path / 'sqlite.db'
    seed(path, published)
    # New writes compact this safely, but the maintenance tool remains old-reader safe.
    assert compact_database(path)['tasks_compacted'] == 0


def test_backup_never_overwrites_existing_file(tmp_path, published):
    path, backup = tmp_path / 'sqlite.db', tmp_path / 'already.db'
    seed(path, published)
    backup.write_bytes(b'preserve')
    with pytest.raises(ValueError, match='不能覆盖'):
        compact_database(path, apply=True, backup=backup)
    assert backup.read_bytes() == b'preserve'
    assert compact_database(path)['tasks_compacted'] == 1


def test_concurrent_change_rejects_entire_batch(tmp_path, published, monkeypatch):
    from jev_workspace import integration_storage_maintenance as maintenance
    path = tmp_path / 'sqlite.db'
    seed(path, published)
    original = maintenance._plan
    def racing_plan(db):
        result = original(db)
        with closing(sqlite3.connect(path)) as other, other:
            other.execute("UPDATE kingdee_settings SET value_json='{}' WHERE name='other-module'")
        return result
    monkeypatch.setattr(maintenance, '_plan', racing_plan)
    with pytest.raises(ValueError, match='发生变化'):
        compact_database(path, apply=True, backup=tmp_path / 'before.db')
    with closing(sqlite3.connect(path)) as db:
        assert json.loads(db.execute('SELECT value_json FROM kingdee_settings WHERE name=?', (NAME,)).fetchone()[0]) == published
        assert db.execute("SELECT value_json FROM kingdee_settings WHERE name='other-module'").fetchone()[0] == '{}'


def test_editor_progress_publish_status_discard_round_trip(tmp_path, published):
    store = KingdeeStore(tmp_path / 'sqlite.db')
    repo = IntegrationConfigurations(store)
    try:
        store.put_setting(NAME, published)
        state = {'step': 'mapping', 'filter_dirty': False, 'filter_text': ''}
        draft = repo.save_draft(dict(repo.get_draft('api-roundtrip'), remark='next', editor_state=state))
        result = repo.publish('api-roundtrip', expected_version=draft['version'], expected_revision=draft['revision'])
        assert result['editor_state'] == state and 'draft' not in store.setting(NAME)['_release']
        disabled = repo.set_status('api-roundtrip', enabled=False, expected_version=result['version'], expected_revision=result['revision'])
        assert disabled['editor_state'] == state
        dirty = repo.save_draft(dict(disabled, remark='discard this', editor_state={'step': 'source'}))
        restored = repo.discard_draft('api-roundtrip', expected_version=dirty['version'], expected_revision=dirty['revision'])
        assert restored['editor_state'] == state and restored['remark'] == 'next'
        assert 'draft' not in store.setting(NAME)['_release']
    finally:
        store.close()
