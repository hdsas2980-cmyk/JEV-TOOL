"""Verify a local UI candidate against the live source without disclosing secrets.

With --preserve-runtime-config, only unshared mutable env/delivery metadata and
its existing checksum entries are updated, after the entire original manifest
passes. Immutable payload and database files are never rewritten.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend/src'))
sys.path.insert(0, str(ROOT / 'backend/packaging'))
from jev_workspace.releases.store import ReleaseStore
from release_identity import source_state


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def json_read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def verify_hashes(bundle, files):
    seen = set()
    for row in files:
        path = (bundle / row['path']).resolve()
        require(path.is_relative_to(bundle), 'Manifest path escapes bundle')
        require(row['path'] not in seen, 'Duplicate manifest entry')
        seen.add(row['path'])
        data = path.read_bytes()
        require(len(data) == row['bytes'] and hashlib.sha256(data).hexdigest() == row['sha256'],
                'Checksum mismatch: ' + row['path'])
    actual = {p.relative_to(bundle).as_posix() for p in bundle.rglob('*') if p.is_file()}
    require(actual == seen | {'SHA256SUMS.json'}, 'Unexpected or missing files in candidate')
    return len(files)


@contextmanager
def snapshot(path, *, immutable=False):
    memory = sqlite3.connect(':memory:')
    try:
        source = sqlite3.connect(path.as_uri() + '?mode=ro' + ('&immutable=1' if immutable else ''), uri=True)
        try:
            source.backup(memory)
        finally:
            source.close()
        yield memory
    finally:
        memory.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--preserve-runtime-config', action='store_true')
    args = parser.parse_args()
    source, bundle = args.source.resolve(), args.bundle.resolve()
    require(source != bundle, 'Source and candidate must be distinct')
    require(bundle.is_relative_to(ROOT / 'backend/dist'), 'Expected a local dist candidate')
    manifest_path = bundle / 'SHA256SUMS.json'
    files = json_read(manifest_path)
    verify_hashes(bundle, files)
    if args.preserve_runtime_config:
        names = ('jev.env', 'DELIVERY-STATE.json')
        for name in (*names, 'SHA256SUMS.json'):
            require((bundle / name).stat().st_nlink == 1, 'Refuse to modify a linked file: ' + name)
        require(all(sum(r['path'] == name for r in files) == 1 for name in names),
                'Mutable files must already be covered by original checksum manifest')
        (bundle / 'jev.env').write_bytes((source / 'jev.env').read_bytes())
        state = json_read(bundle / 'DELIVERY-STATE.json')
        state['runtime_configuration_preserved'] = True
        state['credential_note'] = ('Runtime configuration preserved from current installation; '
                                    'secrets retained locally; not for public distribution. '
                                    'Encrypted connections may require re-entry under another Windows user or machine.')
        (bundle / 'DELIVERY-STATE.json').write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
        for row in files:
            if row['path'] in names:
                data = (bundle / row['path']).read_bytes()
                row.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        manifest_path.write_text(json.dumps(files, ensure_ascii=False, indent=2), encoding='utf-8')
    require((source / 'jev.env').read_bytes() == (bundle / 'jev.env').read_bytes(), 'Runtime env differs')
    identity = json_read(bundle / 'BUILD-IDENTITY.json')
    report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'source': str(source), 'bundle': str(bundle),
              'release_id': identity['release_id'], 'runtime_env_byte_equal': True, 'databases': {}}
    for name in ('sqlite.db', 'cache.db'):
        with snapshot(source / name) as left, snapshot(bundle / name, immutable=True) as right:
            require(left.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', name + ' source integrity')
            require(right.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', name + ' candidate integrity')
            query = "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            tables = left.execute(query).fetchall()
            require(tables == right.execute(query).fetchall(), name + ' schema differs')
            counts = {}
            for table, _ in tables:
                sql = 'SELECT * FROM "' + table.replace('"', '""') + '"'
                a, b = sorted(left.execute(sql).fetchall(), key=repr), sorted(right.execute(sql).fetchall(), key=repr)
                require(a == b, name + ' rows differ: ' + table)
                counts[table] = len(a)
            report['databases'][name] = {'integrity': 'ok', 'all_tables_equal': True, 'row_counts': counts}
            if name == 'sqlite.db':
                tasks = [json.loads(r[0]) for r in right.execute("SELECT value_json FROM kingdee_settings WHERE name LIKE 'integration-config:%' ORDER BY name")]
                report['tasks'] = [{'id': t['id'], 'version': t.get('version'), 'enabled': t.get('enabled'),
                                    'revision': (t.get('_release') or {}).get('revision'),
                                    'has_draft': (t.get('_release') or {}).get('draft') is not None} for t in tasks]
    report['hashes_verified'] = verify_hashes(bundle, files)
    current = source_state(ROOT)
    report['source_hash'] = identity['source']['source_hash']
    require(current['source_hash'] == report['source_hash'], 'Source fingerprint drifted')
    require(json_read(bundle / 'SOURCE-STATE.json')['source_hash'] == report['source_hash'], 'Packaged source identity differs')
    report['source_fingerprint_equal'] = True
    report['release_store'] = ReleaseStore(ROOT / 'backend/release-store').verify(identity['release_id'])
    require(json_read(bundle / 'DELIVERY-STATE.json')['task_configuration_preserved'], 'Task configuration preservation missing')
    if identity.get('launcher_layout') == 'root-apphost-runtime-v2':
        launch_files = ('Runtime/jev-runtime.exe', 'Jev.Launcher.exe', 'GUI/Jev.Launcher.dll')
        require(not (bundle / 'jev-workspace.exe').exists(),
                'Desktop runtime must not remain as a second root executable')
        require(not (bundle / 'JEV.vbs').exists(), 'New launcher layout must not include JEV.vbs')
        require(not (bundle / 'GUI/Jev.Launcher.exe').exists(),
                'New launcher layout must not include a second GUI executable')
    elif identity.get('launcher_layout') == 'root-apphost-v1':
        launch_files = ('jev-workspace.exe', 'Jev.Launcher.exe', 'GUI/Jev.Launcher.dll')
    else:
        launch_files = ('jev-workspace.exe', 'JEV.vbs', 'GUI/Jev.Launcher.exe')
    report['launch_files_present'] = all((bundle / name).is_file() for name in launch_files)
    require(report['launch_files_present'], 'Missing launch files')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('release_id', 'runtime_env_byte_equal', 'hashes_verified', 'source_fingerprint_equal', 'launch_files_present')} | {'tasks_preserved': len(report['tasks']), 'all_tables_equal': True}, ensure_ascii=False))


if __name__ == '__main__':
    main()
