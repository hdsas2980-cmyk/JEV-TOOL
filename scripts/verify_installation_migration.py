"""Frozen old-layout migration: no business execution, no source DB changes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from verify_managed_install_recovery import settings_snapshot, sha


def run(new_bundle, old_bundle, source, output, port):
    output.mkdir(parents=True, exist_ok=False)
    executable = new_bundle / 'Runtime' / 'jev-runtime.exe'
    env = {key: value for key, value in os.environ.items() if not key.startswith(('JEV_', 'NX_', 'DINGTALK_', 'PYTHON'))}
    store = output / 'store'
    def call(action, **values):
        completed = subprocess.run([str(executable), '--release-store', str(store), '--release-control', json.dumps({'action': action, **values})], env=env, capture_output=True, text=True, encoding='utf-8', timeout=600, creationflags=subprocess.CREATE_NO_WINDOW)
        result = json.loads(completed.stdout)
        assert result['ok'], result.get('error')
        return result['result']
    def status(): return call('status', profile='production')
    def control(action): return call(action, profile='production', revision=status()['profile']['revision'])
    original_hash = sha(source)
    original_settings = settings_snapshot(source)
    old_id, new_id = old_bundle.parent.name, new_bundle.parent.name
    call('register', bundle=str(old_bundle), release_id=old_id)
    call('create-profile', profile='production', release_id=old_id, port=port, test_only=False)
    old_data = store / 'profiles' / 'production' / 'data'
    # SQLite backup API is safe even when the selected source has WAL content.
    from jev_workspace.cli import import_database
    import_database(source, old_data / 'sqlite.db')
    before_env = (old_data / 'jev.env').read_bytes()
    state = {'format': 'jev-bootstrap-state-v1', 'layout_version': 1, 'current_release_id': old_id, 'previous_release_id': None, 'profile': 'production', 'config_file': str(output / 'launcher.settings.json')}
    (output / 'bootstrap-state.json').write_text(json.dumps(state), encoding='utf-8')
    selected = status()['profile']
    call('migrate-installation', profile='production', revision=selected['revision'])
    store = output / '.installation'
    data = output / 'data'
    assert (data / 'jev.env').read_bytes() == before_env
    assert settings_snapshot(data / 'sqlite.db') == original_settings
    call('register', bundle=str(new_bundle), release_id=new_id)
    call('select', profile='production', release_id=new_id, revision=status()['profile']['revision'])
    try:
        control('start')
        assert status()['status'] == 'running'
        control('stop')
        assert status()['status'] == 'stopped'
        (output / 'bootstrap-state.json').write_text(json.dumps(state | {'layout_version': 2, 'current_release_id': new_id, 'previous_release_id': old_id}), encoding='utf-8')
        call('prune', keep=[new_id, old_id])
        call('finalize-installation')
        assert not (output / 'store').exists()
        assert not (store / 'objects').exists() and not (store / 'releases').exists()
        assert len(list((output / 'app').iterdir())) == 2
        assert settings_snapshot(data / 'sqlite.db') == original_settings
        assert sha(source) == original_hash
        report = {'current': new_id, 'previous': old_id, 'programs': 2, 'source_unchanged': True, 'integration_settings_preserved': True, 'health_passed': True, 'status': status()['status'], 'legacy_program_store_removed': True, 'business_dispatch_performed': False}
        (output / 'verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report, indent=2))
    finally:
        if status()['pid'] is not None: control('stop')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('new-bundle', 'old-bundle', 'source-db', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--port', type=int, default=18767)
    args = parser.parse_args()
    run(args.new_bundle.resolve(), args.old_bundle.resolve(), args.source_db.resolve(), args.output.resolve(), args.port)
