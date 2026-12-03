"""Offline process-kill experiment; no Runtime, HTTP ports or business credentials.

Uses a real read-only SQLite fixture as the source and actual collection sink/core.
This verifies commit/checkpoint replay, not an MSSQL/MySQL worker-process crash.
Run from repository root with backend/.venv/Scripts/python.exe and --output PATH.
"""
import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from threading import Event

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'backend/src'))

from jev_workspace.collection.contracts import TaskDefinition
from jev_workspace.collection.database_job import ProgressStore, collect_database
from jev_workspace.collection.database_reader import page_query
from jev_workspace.collection.record_store import RecordStore
from jev_workspace.core.kingdee.storage import KingdeeStore


def definition():
    return TaskDefinition.model_validate({
        'name': 'isolated crash replay',
        'source': {'kind': 'database.reader', 'connection_ref': 'fixture', 'table': 'Facts',
                   'columns': ['id', 'changed', 'value'], 'key_fields': ['id'],
                   'mode': 'incremental', 'cursor_fields': ['changed', 'id'], 'batch_size': 2,
                   'schema_fingerprint': 'a' * 64, 'acknowledge_polling_limits': True},
        'sink': {'connection_ref': 'fixture-target', 'table': 'FactsCopy', 'write_mode': 'upsert',
                 'table_schema': {'table': 'FactsCopy', 'columns': [
                     {'name': 'Id', 'source_field': 'id', 'type': 'integer'},
                     {'name': 'Changed', 'source_field': 'changed', 'type': 'integer'},
                     {'name': 'Value', 'source_field': 'value'}]}}})


class FixtureReader:
    def __init__(self, path):
        self.path = path

    def connect(self):
        db = sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)
        db.row_factory = sqlite3.Row
        return db

    def validate(self, spec):
        with closing(self.connect()) as db:
            assert [r[1] for r in db.execute('PRAGMA table_info(Facts)')] == spec.columns
        return {'columns': [{'name': n, 'type': 'varchar' if n == 'value' else 'int'}
                            for n in spec.columns]}

    def upper_bound(self, spec):
        with closing(self.connect()) as db:
            row = db.execute('SELECT changed,id FROM Facts ORDER BY changed DESC,id DESC LIMIT 1').fetchone()
            return list(row) if row else None

    def read_page(self, spec, after=None, through=None):
        query = page_query(spec, 'sqlite', after=after, through=through)
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute(query.sql, query.parameters)]


def worker(folder, phase):
    core = KingdeeStore(folder / 'sqlite.db')
    task = definition()
    sink = RecordStore(folder, {'JEV_COLLECTION_ENGINE': 'sqlite'}, task.sink.table_schema)
    sink.initialize()
    progress = ProgressStore(core)

    def gate():
        (folder / 'paused.json').write_text(json.dumps({'pid': os.getpid(), 'phase': phase}), encoding='utf-8')
        Event().wait(60)
        raise AssertionError('Parent did not terminate the controlled worker')

    write = sink.write_rows
    save = progress.save

    def wrapped_write(*args):
        if phase == 'before_sink_commit':
            gate()
        result = write(*args)
        if phase == 'after_sink_commit':
            gate()
        return result

    def wrapped_save(*args):
        result = save(*args)
        if phase == 'after_checkpoint' and result.get('after') is not None:
            gate()
        return result

    sink.write_rows = wrapped_write
    progress.save = wrapped_save
    try:
        result = collect_database('fixture', task, FixtureReader(folder / 'source.db'), sink, progress, cancel=Event())
        (folder / 'result.json').write_text(json.dumps(result), encoding='utf-8')
    finally:
        core.close()


def launch(folder, phase):
    # Windows venv python.exe is a redirector. Use the actual interpreter so the
    # Popen process handle is the worker, with the same validated dependency paths.
    environment = os.environ | {'PYTHONPATH': os.pathsep.join(sys.path), 'PYTHONUTF8': '1'}
    return subprocess.Popen([sys._base_executable, str(Path(__file__).resolve()), '--worker', str(folder), '--phase', phase],
                            cwd=ROOT, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def run(output):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    evidence = []
    for phase in ('before_sink_commit', 'after_sink_commit', 'after_checkpoint'):
        folder = output / phase
        folder.mkdir()
        with closing(sqlite3.connect(folder / 'source.db')) as db:
            db.execute('CREATE TABLE Facts(id INTEGER PRIMARY KEY,changed INTEGER NOT NULL,value TEXT NOT NULL)')
            db.executemany('INSERT INTO Facts VALUES(?,100,?)', [(i, str(i)) for i in range(1, 6)])
            db.commit()
        source_hash = hashlib.sha256((folder / 'source.db').read_bytes()).hexdigest()
        process = launch(folder, phase)
        try:
            deadline = time.monotonic() + 25
            while not (folder / 'paused.json').exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(.05)
            assert (folder / 'paused.json').exists(), process.communicate(timeout=65)
            marker = json.loads((folder / 'paused.json').read_text('utf-8'))
            assert marker['pid'] == process.pid and process.poll() is None
            # Terminate only the exact Popen child handle; no PID/name discovery.
            process.kill()
            process.communicate(timeout=10)
            assert process.returncode != 0
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=10)
        core = KingdeeStore(folder / 'sqlite.db')
        try:
            progress = ProgressStore(core).read('fixture')
        finally:
            core.close()
        with closing(sqlite3.connect((folder / 'JEV_SC.db').as_uri() + '?mode=ro', uri=True)) as db:
            partial = db.execute('SELECT COUNT(*) FROM FactsCopy').fetchone()[0]
        assert partial == (0 if phase == 'before_sink_commit' else 2)
        assert (progress['after'] is not None) == (phase == 'after_checkpoint')
        restarted = launch(folder, 'resume')
        try:
            stdout, stderr = restarted.communicate(timeout=25)
            assert restarted.returncode == 0, (stdout.decode(errors='replace'), stderr.decode(errors='replace'))
        finally:
            if restarted.poll() is None:
                restarted.kill()
                restarted.communicate(timeout=10)
        result = json.loads((folder / 'result.json').read_text('utf-8'))
        assert result['duplicates'] == (2 if phase == 'after_sink_commit' else 0)
        with closing(sqlite3.connect((folder / 'JEV_SC.db').as_uri() + '?mode=ro', uri=True)) as db:
            assert db.execute('SELECT Id,Changed,Value FROM FactsCopy ORDER BY Id').fetchall() == [(i, 100, str(i)) for i in range(1, 6)]
            assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        core = KingdeeStore(folder / 'sqlite.db')
        try:
            assert ProgressStore(core).read('fixture')['scan'] is None
        finally:
            core.close()
        assert source_hash == hashlib.sha256((folder / 'source.db').read_bytes()).hexdigest()
        evidence.append({'phase': phase, 'partial_rows': partial, 'recovered_rows': 5,
                         'result': result, 'source_unchanged': True, 'passed': True})
    report = {'scope': 'isolated SQLite source/sink/core with real worker kill and fresh-process replay; not Runtime or external database kill acceptance', 'cases': evidence}
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': len(evidence), 'report': str(output / 'report.json')}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path)
    parser.add_argument('--worker', type=Path)
    parser.add_argument('--phase')
    args = parser.parse_args()
    if args.worker:
        worker(args.worker.resolve(), args.phase)
    elif args.output:
        run(args.output)
    else:
        parser.error('--output or --worker is required')
