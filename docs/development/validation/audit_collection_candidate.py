"""Read-only candidate audit. Emits hashes/counts, never payloads or credentials."""
import argparse
import hashlib
import importlib.util
import json
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'backend/src'))
from jev_workspace.releases.store import ReleaseStore


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def database(path, *, frozen=False):
    with closing(sqlite3.connect(path.as_uri() + ('?mode=ro&immutable=1' if frozen else '?mode=ro'), uri=True, timeout=3)) as db:
        db.execute('BEGIN')
        integrity = db.execute('PRAGMA integrity_check').fetchone()[0]
        assert integrity == 'ok', path.name
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        result = {}
        for table in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            rows = sorted(json.dumps(list(row), ensure_ascii=False, separators=(',', ':'),
                                     default=lambda v: {'bytes_hex': v.hex()})
                          for row in db.execute('SELECT * FROM ' + quoted))
            result[table] = {'rows': len(rows), 'sha256': hashlib.sha256('\n'.join(rows).encode()).hexdigest()}
        db.rollback()
        return {'integrity': integrity, 'tables': result}


def audit(source, candidate, output):
    source, candidate = source.resolve(), candidate.resolve()
    identity = json.loads((candidate / 'BUILD-IDENTITY.json').read_text('utf-8-sig'))
    sums = json.loads((candidate / 'SHA256SUMS.json').read_text('utf-8-sig'))
    expected = {row['path'] for row in sums}
    actual = {p.relative_to(candidate).as_posix() for p in candidate.rglob('*') if p.is_file() and p.name != 'SHA256SUMS.json'}
    assert expected == actual, {'missing': sorted(expected - actual), 'extra': sorted(actual - expected)}
    for row in sums:
        p = candidate / row['path']
        assert p.stat().st_size == row['bytes'] and digest(p) == row['sha256'], row['path']
    spec = importlib.util.spec_from_file_location('release_identity_audit', ROOT / 'backend/packaging/release_identity.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    current = module.source_state(ROOT)
    assert current['source_hash'] == identity['source']['source_hash']
    store = ReleaseStore(ROOT / 'backend/release-store')
    verified = store.verify(identity['release_id'])
    compact = store.compact(identity['release_id'], live_images=set())  # Dry-run only.
    assert compact['files_to_link'] == 0
    paired = {}
    for name in ('sqlite.db', 'JEV_SC.db'):
        before, after = database(source / name), database(candidate / name, frozen=True)
        assert before == after, name + ' logical contents differ'
        assert (candidate / name).stat().st_nlink == 1, 'Writable DB was hardlinked'
        paired[name] = {'equal': True, **after}
    runtime = json.loads((candidate / 'RUNTIME-CONTENTS.json').read_text('utf-8-sig'))
    required = {'jev_workspace.collection.api', 'jev_workspace.collection.ownership',
                'jev_workspace.collection.database_job', 'jev_workspace.collection.mqtt',
                'paho.mqtt.client'}
    assert required <= set(runtime['collection']['modules'])
    report = {'at': datetime.now(UTC).isoformat(), 'release_id': identity['release_id'],
              'source': identity['source'], 'source_files': len(current['files']),
              'bundle_files_verified': len(sums), 'release_store': verified,
              'compaction': compact, 'databases': paired,
              'runtime_collection_modules': runtime['collection']['modules'],
              'scope': 'checksums, source pin, packaging dependencies and logical data preservation; not Runtime health or business acceptance'}
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'release_id': identity['release_id'], 'verified_files': len(sums),
                      'store_files': verified['files'], 'source_hash': current['source_hash'],
                      'content_hash': verified['content_hash'], 'data_equal': True}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    audit(args.source, args.candidate, args.output)
