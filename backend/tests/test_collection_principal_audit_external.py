"""Actual shared core transactions in disposable local SQL Server/MySQL databases."""
import json
import os
from contextlib import closing
from pathlib import Path
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from jev_workspace.collection.record_store import quoted
from jev_workspace.collection.principals import Principals
from jev_workspace.collection.principal_audit import PrincipalAudit
from jev_workspace.collection.repository import CollectionConflict
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.storage_external import connect_external, create_target_schema
from test_collection_principal_audit import assert_atomic_rollback, archive
from test_collection_principals import ADMIN, definition


@pytest.mark.parametrize('engine',['mssql','mysql'])
def test_external_atomic_audit_failure_collision_restart_and_competing_writers(tmp_path, monkeypatch, engine):
    path = os.getenv('COLLECTION_TEST_TARGET_CONFIG')
    if not path: pytest.skip('Explicit isolated external configuration required')
    saved = json.loads(Path(path).read_text('utf-8'))[engine]
    server = {'JEV_STORAGE_TARGET':engine,'JEV_STORAGE_DATABASE':'master' if engine=='mssql' else 'information_schema'}
    for key in ('HOST','PORT','USERNAME','PASSWORD','TLS_CA'):
        server['JEV_STORAGE_'+key] = saved.get('JEV_COLLECTION_'+key,'')
    name = 'JEVAuditTest'+uuid4().hex
    target = server|{'JEV_STORAGE_DATABASE':name}
    created = False
    def open_store(): return KingdeeStore(tmp_path/'must-not-create.db',engine=engine,external_config=target)
    try:
        with closing(connect_external(server,autocommit=True)) as db, closing(db.cursor()) as cur:
            cur.execute('CREATE DATABASE '+quoted(name,engine)+(' CHARACTER SET utf8mb4' if engine=='mysql' else ''))
            created = True
        with closing(connect_external(target)) as db:
            assert create_target_schema(db,engine)['contract_ok']
        with closing(open_store()) as store:
            assert_atomic_rollback(store,monkeypatch)
            principals = Principals(store)
            principals.save(0,'operator',definition(),ADMIN,create=True)
            preview = PrincipalAudit(store).preview(ADMIN)
            barrier = Barrier(2)
            def attempt(_):
                with closing(open_store()) as connection:
                    barrier.wait(timeout=10)
                    try:
                        return PrincipalAudit(connection).archive(preview['revision'],preview['fingerprint'],True,ADMIN)
                    except CollectionConflict:
                        return None
            with ThreadPoolExecutor(2) as pool: results = list(pool.map(attempt,range(2)))
            assert sum(v is not None for v in results)==1
            batch = next(v for v in results if v)
            assert principals.read()['archive_batches']==1
            principals.save(2,'operator',definition(name='Recovered'),ADMIN)
            second = archive(PrincipalAudit(store))
        with closing(open_store()) as restarted:
            service = PrincipalAudit(restarted)
            assert service.page(ADMIN)['older_archive']==second['archive_id']
            page = service.page(ADMIN,archive_id=second['archive_id'])
            assert page['older_archive']==batch['archive_id'] and page['integrity_verified']
            assert service.page(ADMIN,archive_id=batch['archive_id'])['total']==1
        assert not (tmp_path/'must-not-create.db').exists()
    finally:
        if created:
            assert name.startswith('JEVAuditTest') and len(name)==44
            with closing(connect_external(server,autocommit=True)) as db, closing(db.cursor()) as cur:
                cur.execute('DROP DATABASE '+quoted(name,engine))
                cur.execute(('SELECT name FROM sys.databases WHERE name=%s' if engine=='mssql' else 'SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s'),(name,))
                assert cur.fetchone() is None
