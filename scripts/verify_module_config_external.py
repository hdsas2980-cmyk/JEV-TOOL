"""Isolated module-config CAS proof against existing dedicated acceptance DBs.

Never resets schema or business records; removes only this run's random key.
"""
import json
import os
import tempfile
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi import HTTPException
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.storage_external import connect_external
from jev_workspace.settings_api import SettingsUpdate
import jev_workspace.module_settings as modules
from storage_external_acceptance import config


def run():
    password = os.environ['JEV_ACCEPTANCE_PASSWORD']
    report = {}
    for engine in ('mssql', 'mysql'):
        saved = config(engine, password, os.environ.get('JEV_MYSQL_ACCEPTANCE_CA', r'D:\mysql\JEV-MySQL80\tls\ca.pem'))
        assert saved['JEV_STORAGE_DATABASE'] in {'JEV_MSSQL_ACCEPTANCE', 'JEV_MYSQL_ACCEPTANCE'}
        key = 'acceptance:module-config:' + uuid.uuid4().hex
        modules.RECORD = key
        one = two = None
        try:
            one = KingdeeStore(':external:', engine=engine, external_config=saved)
            two = KingdeeStore(':external:', engine=engine, external_config=saved)
            with tempfile.TemporaryDirectory(prefix='jev-module-config-') as tmp:
                path = Path(tmp) / 'jev.env'
                path.write_text('JEV_GATEWAY_ENABLED=true\n', encoding='utf-8')
                original = path.read_bytes()
                modules.migrate_modules(one, path)
                revision = modules.module_view(two)['revision']
                modules.save_modules(one, SettingsUpdate(expected_revision=revision, values={'JEV_GATEWAY_ENABLED': 'false'}), config_file=path)
                try:
                    modules.save_modules(two, SettingsUpdate(expected_revision=revision, values={'JEV_GATEWAY_ENABLED': 'true'}), config_file=path)
                    raise AssertionError('stale update accepted')
                except HTTPException as exc:
                    assert exc.status_code == 409
                assert two.setting(key)['values']['JEV_GATEWAY_ENABLED'] == 'false'
                assert modules.migrate_modules(two, path)['values']['JEV_GATEWAY_ENABLED'] == 'false'
                barrier = threading.Barrier(2)
                fresh = modules.module_view(one)['revision']
                def competing(store, value):
                    barrier.wait(timeout=10)
                    try:
                        modules.save_modules(store, SettingsUpdate(expected_revision=fresh, values={'JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS': value}), config_file=path)
                        return 'saved'
                    except HTTPException as exc:
                        assert exc.status_code == 409
                        return 'conflict'
                with ThreadPoolExecutor(max_workers=2) as pool:
                    left = pool.submit(competing, one, '1201')
                    right = pool.submit(competing, two, '1202')
                    assert sorted([left.result(timeout=40), right.result(timeout=40)]) == ['conflict', 'saved']
                assert path.read_bytes() == original
                report[engine] = {'migration_once': True, 'cross_connection_CAS': True, 'simultaneous_writer_CAS': True, 'host_env_unchanged': True}
        finally:
            if one: one.close()
            if two: two.close()
            if one:
                db = connect_external(saved)
                try:
                    cur = db.cursor()
                    cur.execute('DELETE FROM kingdee_settings WHERE name=%s', (key,))
                    db.commit()
                    cur.close()
                finally: db.close()
    return report


if __name__ == '__main__':
    print(json.dumps(run(), indent=2))
