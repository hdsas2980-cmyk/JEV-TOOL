"""Opt-in frozen-binary acceptance; never targets an existing user installation.

Registers two distinct immutable candidates in a NEW isolated workspace. Starts
only the selected frozen binary using its owned desktop protocol. Synthetic DB
fixtures are not DingTalk/NX/Kingdee business acceptance. No network publishing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import socket
import sqlite3
import subprocess
import threading
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def environment():
    return {k: v for k, v in os.environ.items()
            if not k.upper().startswith(('JEV_', 'DINGTALK_', 'NX_', 'PYTHONPATH', 'PYTHONHOME'))} | {
                'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}


def run(executable, args, payload=None):
    result = subprocess.run([str(executable), *map(str, args)],
                            input=json.dumps(payload) if payload is not None else '',
                            capture_output=True, text=True, encoding='utf-8', env=environment(),
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=150, check=False)
    value = json.loads(result.stdout)
    if result.returncode != 0 or value.get('ok') is not True:
        raise RuntimeError(value.get('error', 'Frozen control command failed'))
    return value['result']


class Host:
    def __init__(self, executable, root):
        self.sequence = 0
        self.responses = queue.Queue()
        self.process = subprocess.Popen([str(executable), '--root', str(root), '--desktop-host-session'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding='utf-8', env=environment(), creationflags=subprocess.CREATE_NO_WINDOW)
        def receive():
            while line := self.process.stdout.readline(2 * 1024 * 1024 + 1):
                self.responses.put(line)
            self.responses.put(None)
        threading.Thread(target=receive, daemon=True).start()
        try:
            hello = self._read(0)
            if Path(hello['root']) != root or hello['host_protocol'] != 1:
                raise RuntimeError('Frozen host root or protocol mismatch')
        except BaseException:
            self.close()
            raise

    def _read(self, identifier):
        raw = self.responses.get(timeout=90)
        if raw is None or len(raw) > 2 * 1024 * 1024:
            raise RuntimeError('Frozen host EOF or oversized response')
        value = json.loads(raw)
        if value.get('id') != identifier or value.get('ok') is not True:
            raise RuntimeError(value.get('error', 'Frozen host response mismatch'))
        return value['result']

    def call(self, action, payload=None):
        self.sequence += 1
        self.process.stdin.write(json.dumps({'id': self.sequence, 'action': action,
            **({'payload': payload} if payload is not None else {})}) + '\n')
        self.process.stdin.flush()
        return self._read(self.sequence)

    def close(self):
        # EOF closes only this helper's Windows Job; never kill by image/PID search.
        self.process.stdin.close()
        self.process.wait(timeout=90)
        self.process.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def snapshot_rows(data):
    result = {}
    for name in ('sqlite.db', 'cache.db'):
        with closing(sqlite3.connect((data / name).as_uri() + '?mode=ro', uri=True)) as db:
            tables = sorted(row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'"))
            result[name] = {t: sorted(db.execute('SELECT * FROM "' + t.replace('"', '""') + '"').fetchall(), key=repr)
                            for t in tables}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old-bundle', required=True, type=Path)
    parser.add_argument('--new-bundle', required=True, type=Path)
    parser.add_argument('--work', required=True, type=Path, help='New empty isolated workspace; never an installation')
    args = parser.parse_args()
    old, new, work = args.old_bundle.resolve(strict=True), args.new_bundle.resolve(strict=True), args.work.absolute()
    if os.name != 'nt' or work.exists():
        raise RuntimeError('Requires Windows and a never-before-created isolated workspace')
    old_identity, new_identity = read(old / 'BUILD-IDENTITY.json'), read(new / 'BUILD-IDENTITY.json')
    assert old_identity['source']['source_hash'] != new_identity['source']['source_hash']
    assert digest(old / 'Runtime/jev-runtime.exe') != digest(new / 'Runtime/jev-runtime.exe')
    assert 'storage_current_profile_v1' not in old_identity['capabilities']
    assert 'storage_current_profile_v1' in new_identity['capabilities']
    work.mkdir(parents=True)
    store = work / 'store'
    control = new / 'Runtime/jev-runtime.exe'
    checks = []
    report = {'work': str(work), 'old_build': old_identity, 'new_build': new_identity,
              'synthetic_data_only': True, 'real_business_acceptance': False, 'checks': checks}
    def check(name, value):
        if not value:
            raise AssertionError(name)
        checks.append(name)
        print('PASS ' + name, flush=True)
    def release(action, **kwargs):
        return run(control, ['--release-store', store, '--release-control', json.dumps({'action': action, **kwargs})])
    def profile():
        return read(store / 'profiles/paired/profile.json')
    def executable():
        return store / 'releases' / profile()['release_id'] / 'payload/Runtime/jev-runtime.exe'
    data = store / 'profiles/paired/data'
    def cycle(expected, initialize=False):
        with Host(executable(), data) as host:
            if initialize:
                settings = host.call('settings')
                host.call('save-settings', {'expected_revision': settings['revision'], 'values': {'JEV_BACKUP_ENABLED': 'false'}})
            state = host.call('start')
            check(expected + '-frozen-runtime-running', state['status'] == 'running' and state['pid'] > 0
                  and state['profile']['release_id'] == profile()['release_id'])
            stopped = host.call('stop')
            check(expected + '-owned-stop', stopped['status'] == 'stopped' and stopped['pid'] is None)
            check(expected + '-host-close', host.call('close')['closed'])
    try:
        release('register', bundle=str(old), release_id=old_identity['release_id'])
        release('register', bundle=str(new), release_id=new_identity['release_id'])
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0)); port = probe.getsockname()[1]
        release('create-profile', profile='paired', release_id=old_identity['release_id'], port=port, test_only=True)
        cycle('old-initial', initialize=True)
        # Seed real repository tables with independent synthetic business fixtures.
        from jev_workspace.core.attendance.storage import AttendanceStore
        from jev_workspace.core.kingdee.storage import KingdeeStore
        from jev_workspace.gateway.storage import GatewayStore
        from jev_workspace.storage_portability import inspect_source
        check('old-created-legacy-14', inspect_source(data, 'unified')['profile'] == 'legacy-14')
        with closing(KingdeeStore(data / 'sqlite.db')) as core:
            core.put_setting('frozen-pair-fixture', {'nested': {'revision': 1}, 'values': ['A', '中文', 3]})
            core.put_integration_run({'run_id': 'before-upgrade', 'config_id': 'synthetic-task',
                                     'started_at': datetime.now(UTC).isoformat(), 'status': 'succeeded'})
        GatewayStore(data / 'sqlite.db').save('groups', {'name': '配对验收分组'})
        with closing(AttendanceStore(data / 'cache.db', job_path=data / 'sqlite.db')) as cache:
            cache.upsert_people([{'ding_userid': 'synthetic-user', 'name': '合成验收人员'}])
            cache.upsert_records([{'ding_userid': 'synthetic-user', 'source_record_id': 'synthetic-record'}])
        before = snapshot_rows(data)
        identity_before = digest(data / '.auth/identity.json')
        selection = release('select', profile='paired', release_id=new_identity['release_id'], revision=profile()['revision'])
        baseline = Path(selection['backup'])
        manifest = read(baseline / 'snapshot.json')
        check('upgrade-created-verified-program-data-pair', manifest['profile']['release_id'] == old_identity['release_id']
              and all(digest(baseline / f['path']) == f['sha256'] for f in manifest['files']))
        check('selection-does-not-rewrite-db', before == snapshot_rows(data))
        cycle('new-upgraded')
        check('new-frozen-preserves-core-cache-business', before == snapshot_rows(data))
        with closing(KingdeeStore(data / 'sqlite.db')) as core:
            core.put_setting('frozen-pair-new-business', {'revision': 2})
            core.put_integration_run({'run_id': 'after-upgrade', 'config_id': 'synthetic-task',
                                     'started_at': datetime.now(UTC).isoformat(), 'status': 'succeeded'})
            # Synthetic handover prerequisite ONLY; actual DingTalk migration is a separate acceptance.
            from jev_workspace.collection.contracts import normalized_definition
            definition = normalized_definition({'name': 'Synthetic handover',
                'source': {'kind': 'dingtalk.attendance', 'application_ref': 'synthetic-application'},
                'sink': {'connection_ref': 'synthetic-target', 'table': 'DingDingAttendanceRecordTable'}})
            core.put_setting('collection-workspace-v1', {'schema': 1, 'revision': 1, 'attendance_retirement_contract': 1,
                'tasks': {'synthetic-handover': {'id': 'synthetic-handover', 'draft': definition, 'draft_revision': 1, 'enabled': False, 'releases': [{'version': 1, 'definition': definition}]}},
                'legacy_import': {'task_id': 'synthetic-handover', 'ownership_transferred': True,
                    'handover': {'task_id': 'synthetic-handover', 'version': 1, 'backup': {'verified': True, 'id': str(baseline)}}}})
        with Host(executable(), data) as host:
            preview = host.call('data-legacy-preview')
            retired = host.call('data-legacy-retire', {'fingerprint': preview['fingerprint'], 'confirm': True})
            check('frozen-retirement-confirmed', retired.get('tables_retired') == 3)
            check('retirement-host-close', host.call('close')['closed'])
        check('current-contract-is-11', inspect_source(data, 'unified')['profile'] == 'current-11')
        cycle('new-retired')
        changed_profile, changed_rows = profile(), snapshot_rows(data)
        rejected = False
        try:
            release('rollback', profile='paired', revision=profile()['revision'])
        except RuntimeError as error:
            rejected = '不支持' in str(error) or '回退' in str(error) or 'capabilit' in str(error)
            report['blocked_rollback_message'] = str(error)
        check('old-code-cannot-consume-new-contract', rejected and profile() == changed_profile and snapshot_rows(data) == changed_rows)
        with Host(executable(), data) as host:
            preserved = host.call('data-backup')
            check('pre-restore-current-state-backup', bool(preserved.get('id')))
            check('pre-restore-host-close', host.call('close')['closed'])
        report['pre_restore_backup'] = preserved
        # Explicit test-operator recovery, not an automatic product restore feature.
        # Restore only the two core/cache files from the verified old program pair.
        allowed = {'sqlite.db', 'cache.db', 'jev.env'}
        check('paired-snapshot-has-exact-root-files', {f['path'] for f in manifest['files']} == allowed)
        for item in manifest['files']:
            path, destination = baseline / item['path'], data / item['path']
            if path.resolve().parent != baseline.resolve() or destination.resolve().parent != data.resolve():
                raise RuntimeError('Snapshot recovery path escapes isolated scope')
            if digest(path) != item['sha256']:
                raise RuntimeError('Paired snapshot hash changed')
            if item['path'].endswith('.db'):
                with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as source, closing(sqlite3.connect(destination)) as target:
                    source.backup(target)
                    check('restore-integrity-' + item['path'], target.execute('PRAGMA quick_check').fetchall() == [('ok',)])
            else:
                # No config edit in this scenario. Refuse rather than overwrite host settings.
                check('paired-env-unchanged', digest(destination) == item['sha256'])
        check('paired-core-cache-rows-exactly-restored', snapshot_rows(data) == before)
        check('identity-never-reverted-or-reset', digest(data / '.auth/identity.json') == identity_before)
        release('rollback', profile='paired', revision=profile()['revision'])
        check('old-program-selected-after-paired-restore', profile()['release_id'] == old_identity['release_id'])
        cycle('old-paired-restored')
        check('restored-old-program-preserves-baseline-rows', snapshot_rows(data) == before)
        report.update(passed=len(checks), paired_snapshot=str(baseline), data=str(data), all_passed=True,
                      recovery='explicit isolated test-operator restore; not a GUI automatic restore feature')
    except BaseException as error:
        report.update(all_passed=False, error=type(error).__name__ + ': ' + str(error))
        raise
    finally:
        try:
            report['final_status'] = release('status', profile='paired')
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            report['final_status_error'] = type(error).__name__
        (work / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), 'utf-8')


if __name__ == '__main__':
    main()
