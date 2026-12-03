"""Validate the NX read-only acceptance SQL in a random disposable MSSQL database.

Explicit config file required; never opens business JEV_SC. Result contains no secrets.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'backend/src'))
from jev_workspace.collection_store import COLUMNS, create_sql
from jev_workspace.storage_external import connect_external


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    saved = json.loads(args.config.read_text('utf-8'))
    assert saved['JEV_STORAGE_TARGET'] == 'mssql'
    saved = saved | {'JEV_STORAGE_DATABASE':'master'}
    name = 'JEVReadContractTest' + uuid4().hex
    assert re.fullmatch(r'JEVReadContractTest[0-9a-f]{32}', name)
    sql_file = Path(__file__).with_name('collection_nx_readonly_acceptance_mssql.sql')
    original = sql_file.read_text('utf-8-sig')
    assert '[JEV_SC]' in original
    sql = original.replace('[JEV_SC]', '['+name+']')
    parameterized = sql.replace('@sourceNamespace nvarchar(160) = NULL', "@sourceNamespace nvarchar(160) = N'synthetic'").replace('@workDateFromMs bigint = NULL','@workDateFromMs bigint = 1000').replace('@workDateToExclusiveMs bigint = NULL','@workDateToExclusiveMs bigint = 2000')
    report = {'scope':'Synthetic rows, randomized database, SELECT-only impersonated user; not a 2012 or NX business acceptance', 'passed':False,'database_removed':False}
    created = False
    try:
        with closing(connect_external(saved,autocommit=True)) as server, closing(server.cursor()) as cur:
            cur.execute("SELECT CAST(SERVERPROPERTY('ProductVersion') AS VARCHAR(64))")
            report['server_product_version'] = cur.fetchone()[0]
            cur.execute('CREATE DATABASE ['+name+']')
            created = True
        target = saved | {'JEV_STORAGE_DATABASE':name}
        with closing(connect_external(target)) as db, closing(db.cursor()) as cur:
            cur.execute(create_sql('mssql'))
            cur.executemany('INSERT INTO dbo.DingDingAttendanceRecordTable (recordKey,sourceNamespace,userId,workDate,collectedAt,updatedAt,payloadJson) VALUES (%s,%s,%s,%s,%s,%s,%s)',[
                ('a','synthetic','u1',1000,'2026-12-02T00:00:00Z','2026-12-02T00:00:00Z','{}'),
                ('b','synthetic','u2',1999,'2026-12-02T00:00:00Z','2026-12-02T00:00:00Z','{}'),
                ('c','synthetic','u1',2000,'2026-12-02T00:00:00Z','2026-12-02T00:00:00Z','{}'),
                ('d','synthetic','u1',None,'2026-12-02T00:00:00Z','2026-12-02T00:00:00Z','{}'),
                ('e','another','u3',1000,'2026-12-02T00:00:00Z','2026-12-02T00:00:00Z','{}'),
            ])
            cur.execute('CREATE USER [JEVReadContractOnly] WITHOUT LOGIN')
            cur.execute('GRANT SELECT ON dbo.DingDingAttendanceRecordTable TO [JEVReadContractOnly]')
            db.commit()
            cur.execute("EXECUTE AS USER = 'JEVReadContractOnly'")
            try:
                cur.execute('UPDATE dbo.DingDingAttendanceRecordTable SET updatedAt=updatedAt WHERE 1=0')
            except Exception:
                db.rollback()
                report['write_denied']=True
            else:
                db.rollback()
                raise AssertionError('Read-only test principal unexpectedly allowed UPDATE')
            # Use a fresh session for each permission/error probe.
        with closing(connect_external(target)) as db, closing(db.cursor()) as cur:
            cur.execute("EXECUTE AS USER = 'JEVReadContractOnly'")
            try:
                cur.execute(sql)
            except Exception as error:
                assert 'Fill the approved namespace' in str(error)
                report['unfilled_parameters_refused']=True
            else:
                raise AssertionError('Unfilled acceptance script must refuse')
        with closing(connect_external(target)) as db, closing(db.cursor()) as cur:
            cur.execute("EXECUTE AS USER = 'JEVReadContractOnly'")
            cur.execute(parameterized)
            sets=[]
            while True:
                if cur.description:
                    sets.append(cur.fetchall())
                if not cur.nextset():
                    break
            assert len(sets)==3
            assert tuple(sets[0][0][:5])==(2,2,2,1000,1999)
            assert sets[1][0][0]==1
            assert len(sets[2])==len(COLUMNS)
            assert {row[0] for row in sets[2]} == set(COLUMNS)
            cur.execute('SELECT COUNT(*) FROM dbo.DingDingAttendanceRecordTable')
            assert cur.fetchone()[0]==5
            report.update(passed=True,window_count=2,half_open_bounds_verified=True,namespace_isolated=True,
                          null_date_review_count=1,columns_verified=len(sets[2]),rows_preserved=5)
    finally:
        if created:
            with closing(connect_external(saved,autocommit=True)) as server, closing(server.cursor()) as cur:
                cur.execute('DROP DATABASE ['+name+']')
                cur.execute('SELECT DB_ID(%s)',(name,))
                assert cur.fetchone()[0] is None
                report['database_removed']=True
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__ == '__main__':
    main()
