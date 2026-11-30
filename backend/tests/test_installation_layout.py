import json
import sqlite3
from contextlib import closing
import pytest
from jev_workspace.releases.store import atomic_json, digest, ReleaseError
from jev_workspace.releases.controller import ReleaseController
from test_release_store import bundle


def modern(tmp_path):
    root = tmp_path / 'install' / '.installation'
    atomic_json(root / 'installation.json', {'format': 'jev-installation-v2'})
    return ReleaseController(root)


def test_modern_layout_separates_program_data_and_prunes_two(tmp_path):
    c = modern(tmp_path)
    for release in ('r1', 'r2', 'r3'):
        c.store.register(bundle(tmp_path, release), release)
    p = c.create_profile('production', 'r1', 18841)
    assert c.data(p) == tmp_path / 'install' / 'data'
    assert not (c.store.root / 'objects').exists()
    assert not (c.store.root / 'releases').exists()
    assert c.store.payload('r1') == tmp_path / 'install' / 'app' / 'r1' / 'payload'
    for release in ('r2', 'r3'):
        p = c.select('production', release, p['revision'])['profile']
    result = c.store.prune(['r3', 'r2'])
    assert result['removed'] == ['r1']
    assert sorted(p.name for p in c.store.release_root.iterdir()) == ['r2', 'r3']
    with pytest.raises(ReleaseError):
        c.create_profile('second', 'r3', 18842)


def legacy(tmp_path):
    c = ReleaseController(tmp_path / 'install' / 'store')
    c.store.register(bundle(tmp_path), 'r1')
    p = c.create_profile('production', 'r1', 18843)
    with closing(sqlite3.connect(c.data(p) / 'sqlite.db')) as db:
        db.execute('CREATE TABLE acceptance(value TEXT)')
        db.execute("INSERT INTO acceptance VALUES('preserved')")
        db.commit()
    (c.data(p) / 'custom.txt').write_text('custom data', encoding='utf-8')
    return c, p


def test_migration_is_explicit_preserves_data_and_commit_gates_cleanup(tmp_path):
    old, p = legacy(tmp_path)
    env = (old.data(p) / 'jev.env').read_bytes()
    old_hash = digest(old.data(p) / 'sqlite.db')
    result = old.dispatch({'action': 'migrate-installation', 'profile': 'production', 'revision': p['revision']})
    new = ReleaseController(result['store'])
    assert old.profile('production') == p
    assert digest(old.data(p) / 'sqlite.db') == old_hash
    assert (new.data(p) / 'jev.env').read_bytes() == env
    assert (new.data(p) / 'custom.txt').read_text() == 'custom data'
    with closing(sqlite3.connect(new.data(p) / 'sqlite.db')) as db:
        assert db.execute('SELECT value FROM acceptance').fetchone()[0] == 'preserved'
    state_path = old.store.root.parent / 'bootstrap-state.json'
    atomic_json(state_path, {'layout_version': 1})
    with pytest.raises(ReleaseError, match='未提交'):
        new.dispatch({'action': 'finalize-installation'})
    assert old.store.payload('r1').exists()
    atomic_json(state_path, {'layout_version': 2})
    new.dispatch({'action': 'finalize-installation'})
    assert not old.store.root.exists()
    assert not (new.store.root / 'legacy-recovery' / 'releases').exists()
    assert (new.store.root / 'legacy-recovery' / 'profiles' / 'production' / 'data' / 'sqlite.db').exists()
    new.store.verify('r1')


def test_migration_collision_never_overwrites(tmp_path):
    old, p = legacy(tmp_path)
    path = old.store.root.parent / 'data'
    path.mkdir()
    (path / 'important.txt').write_text('keep')
    with pytest.raises(ReleaseError, match='未覆盖'):
        old.dispatch({'action': 'migrate-installation', 'profile': 'production', 'revision': p['revision']})
    assert (path / 'important.txt').read_text() == 'keep'


def test_failed_migration_keeps_new_data_as_recovery_and_old_usable(tmp_path):
    old, p = legacy(tmp_path)
    result = old.dispatch({'action': 'migrate-installation', 'profile': 'production', 'revision': p['revision']})
    new = ReleaseController(result['store'])
    atomic_json(old.store.root.parent / 'bootstrap-state.json', {'layout_version': 1})
    outcome = new.dispatch({'action': 'abandon-installation'})
    from pathlib import Path
    assert (Path(outcome['recovery']) / 'data' / 'sqlite.db').exists()
    assert not (old.store.root.parent / 'app').exists()
    assert old.profile('production') == p
    old.validate_config(p)
