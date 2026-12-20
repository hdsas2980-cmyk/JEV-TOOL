"""Run NX receipt procedures against disposable local schema copies.

No arguments or remote connection strings. YP is read ONLY via TOP(0).
The generated database is dropped in finally; a JSON result is retained.
This validates SQL syntax on the local engine, NOT production SQL Server 2012.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pyodbc

ROOT = Path(__file__).resolve().parents[1]
DB = 'JevWritebackLab_' + uuid4().hex
OUT = ROOT / 'backend/dist/evidence/customer-20261220/writeback-sql-lab.json'
RESULTS = []


def connect(name=DB):
    assert name in ('master', DB)
    conn = pyodbc.connect(
        'Driver={ODBC Driver 17 for SQL Server};Server=lpc:localhost;'
        f'Database={name};Trusted_Connection=yes;APP=JevWritebackLab;',
        autocommit=True, timeout=5)
    assert conn.execute("SELECT CONNECTIONPROPERTY('net_transport')").fetchval() == 'Shared memory'
    conn.execute('SET LOCK_TIMEOUT 5000')
    return conn


def call(conn, proc, **fields):
    assert proc in ('MDB', 'MM')
    q = 'DECLARE @f int,@m nvarchar(256);EXEC dbo.SP_KD_' + proc + '_WriteBack '
    q += ','.join('@' + k + '=?' for k in fields)
    q += ',@OutFlag=@f OUTPUT,@OutMsg=@m OUTPUT;SELECT @f,@m,@@TRANCOUNT;'
    cur = conn.execute(q, *fields.values())
    while not cur.description:
        assert cur.nextset()
    row = tuple(cur.fetchone())
    assert row[2] == 0, row
    return row


def check(label, condition):
    assert condition, label
    RESULTS.append({'case': label, 'passed': True})


def rows(conn, table, order='RecordID'):
    return [tuple(r) for r in conn.execute(f'SELECT * FROM dbo.[{table}] ORDER BY {order}')]


def main():
    admin = connect('master')
    created = False
    db = None
    report = {'database': DB, 'production_modified': False}
    try:
        admin.execute(f'CREATE DATABASE [{DB}] COLLATE Chinese_PRC_CI_AS')
        created = True
        admin.execute(f'ALTER DATABASE [{DB}] SET COMPATIBILITY_LEVEL=100')
        db = connect()
        report['engine_version'] = db.execute("SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ProductVersion'))").fetchval()
        for table in ('SDC','MMV','WMWH','WMM','WMMG','UNITTABLE','UNITGROUP','MMPO','MMPOD','IO','IOD','KDShareMapping','KDShareMappingD'):
            db.execute(f'SELECT TOP(0) * INTO dbo.[{table}] FROM YP.dbo.[{table}]')
            if table in ('MMPOD','IOD'):
                key = 'POID' if table=='MMPOD' else 'IOID'
                db.execute(f'CREATE UNIQUE INDEX u ON dbo.[{table}]([{key}])')
                db.execute(f'CREATE INDEX r ON dbo.[{table}](RecordID)')
            elif table!='KDShareMappingD':
                db.execute(f'ALTER TABLE dbo.[{table}] ADD PRIMARY KEY(RecordID)')
        db.execute('CREATE UNIQUE INDEX u ON dbo.KDShareMappingD(RecordID,orgID) WHERE orgID IS NOT NULL')
        db.execute('CREATE TABLE dbo.ORGT(orgID nvarchar(128) PRIMARY KEY,org nvarchar(128))')
        db.execute('CREATE TABLE dbo.JU_Template(TemplateID int PRIMARY KEY,TemplateName nvarchar(128))')
        db.execute('CREATE TABLE dbo.JU_TemplateTable(TableID int PRIMARY KEY,TemplateID int,TableType int,TableName nvarchar(128))')
        for tid, table in ((110,'SDC'),(113,'MMV'),(101,'WMWH'),(102,'WMM'),(278,'WMM'),(144,'WMMG'),(256,'UNITTABLE'),(297,'UNITGROUP'),(112,'MMPO'),(181,'IO')):
            db.execute('INSERT dbo.JU_Template VALUES(?,?)',tid,'模板'+str(tid))
            db.execute('INSERT dbo.JU_TemplateTable VALUES(?,?,0,?)',tid,tid,table)
        for i in range(1,6):
            db.execute('INSERT dbo.ORGT VALUES(?,?)',f'G00{i}','组织'+str(i))
        for table in ('MMPO','IO'):
            if db.execute(f"SELECT COL_LENGTH('dbo.{table}','orgID')").fetchval() is None:
                db.execute(f'ALTER TABLE dbo.{table} ADD orgID nvarchar(128) NULL')
        db.execute('CREATE TABLE dbo.JU_TemplateTableField(TableID int,FieldName nvarchar(128),Editable bit,UniqueCheck bit,FieldLength int)')
        for name in ('nx_master_writeback.sql','nx_document_writeback.sql'):
            db.execute((ROOT/'scripts/sql'/name).read_text(encoding='utf-8-sig'))
        check('both procedures compile', True)
        db.execute("INSERT dbo.MMV(RecordID,venID,CreateUser,CreateOrg,kdCode) VALUES(-113,N'LABVEN',2,3,999)")
        source_before = rows(db,'MMV')
        base = dict(TemplateID=113,SourceTable='MMV',RecordID=-113,OrgID='G001',OrgName='组织1',FID=1001,StatusName='已审核',Operation='save',TargetExists=True)
        def master(**changes):
            return call(db,'MDB',**(base|changes))
        check('first master insert', master(SrcCode='A01',SrcName='测试仓库')[0]==1)
        def snapshot():
            return tuple(db.execute('SELECT srcCode,srcName FROM dbo.KDShareMapping WHERE RecordID=-113').fetchone())
        check('parent snapshot', snapshot()==('A01','测试仓库'))
        db.execute('ALTER TABLE dbo.KDShareMapping ALTER COLUMN srcName nvarchar(128) NULL')
        check('production width: oversize preserves snapshot', master(SrcName='名'*129)[0]==1 and snapshot()==('A01','测试仓库'))
        check('production width: exact length', master(SrcName='名'*128)[0]==1 and snapshot()[1]=='名'*128)
        check('renamed snapshot',master(SrcCode='a01',SrcName='更名')[0]==1 and snapshot()==('a01','更名'))
        check('blank and oversize preserve snapshot',master(SrcCode=' ',SrcName='长'*513)[0]==1 and snapshot()==('a01','更名'))
        check('conflict rolls back snapshot',master(SrcName='冲突',FID=1010)[0]==0 and snapshot()==('a01','更名'))
        head = db.execute('SELECT RecordID,CreateUser,CreateOrg,ReportStatus,LockStatus,RTID,tmp FROM dbo.KDShareMapping').fetchone()
        check('source RecordID and NX parent fields',tuple(head)==(-113,2,3,1,0,113,'模板113'))
        check('same call idempotent',master()[0]==1 and db.execute('SELECT COUNT(*) FROM dbo.KDShareMappingD').fetchval()==1)
        check('old master kdCode ignored and source unchanged', rows(db,'MMV')==source_before)
        db.execute("UPDATE dbo.KDShareMappingD SET remarks=N'keep',Sequence=8,RN=9")
        check('second org keeps first',master(OrgID='G003',OrgName='组织3',FID=3001)[0]==1)
        check('first org attributes retained',tuple(db.execute("SELECT Sequence,RN,remarks FROM dbo.KDShareMappingD WHERE orgID='G001'").fetchone())==(8,9,'keep'))
        check('next sequence assigned',tuple(db.execute("SELECT Sequence,RN FROM dbo.KDShareMappingD WHERE orgID='G003'").fetchone())==(9,10))
        check('status update',master(Operation='unaudit',StatusName='创建')[0]==1)
        check('status and second org preserve snapshot',snapshot()==('a01','更名'))
        saved = rows(db,'KDShareMappingD','orgID')
        for label,changes in (
            ('unknown org',{'OrgID':'BAD'}),('fid conflict',{'FID':987}),
            ('wrong template',{'TemplateID':101}),('unverified target',{'TargetExists':None}),
            ('unconfirmed delete',{'Operation':'delete'}),('null operation',{'Operation':None}),
            ('sql identifier injection',{'SourceTable':'MMV];DROP TABLE MMV;--'}),
            ('oversize org',{'OrgID':'G'*129}),('invalid fid',{'FID':0})):
            check('master rejects '+label, master(**changes)[0]==0 and rows(db,'KDShareMappingD','orgID')==saved)
        check('confirmed delete marks row',master(Operation='delete',TargetExists=False)[0]==1)
        check('delete tombstone status',db.execute("SELECT kdStatus FROM dbo.KDShareMappingD WHERE orgID='G001'").fetchval()=='已删除')
        # Reproduce an orphaned child without writing to the real restored source.
        db.execute("INSERT dbo.MMV(RecordID,venID) VALUES(5736,N'ORPHAN')")
        db.execute("INSERT dbo.KDShareMappingD(RecordID,orgID,kdCode,Sequence,RN) VALUES(5736,N'G001',N'5001',2,4)")
        check('orphan repair preserves child',master(RecordID=5736,FID=5001)[0]==1 and db.execute('SELECT COUNT(*) FROM dbo.KDShareMapping WHERE RecordID=5736').fetchval()==1)
        db.execute("INSERT dbo.MMV(RecordID,venID) VALUES(6000,N'ROLLBACK')")
        db.execute("INSERT dbo.KDShareMappingD(RecordID,orgID,kdCode) VALUES(6000,N'G001',N'6001')")
        check('failed child rolls back new parent',master(RecordID=6000,FID=9999)[0]==0 and db.execute('SELECT COUNT(*) FROM dbo.KDShareMapping WHERE RecordID=6000').fetchval()==0)
        db.execute("INSERT dbo.MMV(RecordID,venID) VALUES(7000,N'CONCURRENT')")
        def branch(i):
            c = connect()
            try:
                return call(c,'MDB',**(base|dict(RecordID=7000,OrgID=f'G00{i}',OrgName='组织'+str(i),FID=7000+i)))
            finally:
                c.close()
        with ThreadPoolExecutor(max_workers=5) as pool:
            concurrent=list(pool.map(branch,range(1,6)))
        check('five concurrent branches succeed',all(r[0]==1 for r in concurrent))
        check('one parent five unique rows',db.execute('SELECT COUNT(*) FROM dbo.KDShareMapping WHERE RecordID=7000').fetchval()==1 and db.execute('SELECT COUNT(DISTINCT Sequence) FROM dbo.KDShareMappingD WHERE RecordID=7000').fetchval()==5)
        # Principals can execute the audited procedure, not issue direct DML.
        db.execute('CREATE USER JevWritebackExecuteOnly WITHOUT LOGIN')
        db.execute('GRANT EXECUTE ON dbo.SP_KD_MDB_WriteBack TO JevWritebackExecuteOnly')
        db.execute('GRANT EXECUTE ON dbo.SP_KD_MM_WriteBack TO JevWritebackExecuteOnly')
        db.execute("EXECUTE AS USER='JevWritebackExecuteOnly'")
        try:
            check('execute-only principal master succeeds',master()[0]==1)
            denied=False
            try: db.execute('DELETE dbo.KDShareMapping')
            except pyodbc.Error: denied=True
            check('execute-only principal direct DML denied',denied)
        finally: db.execute('REVERT')
        for tid,h,d,key,no in ((112,'MMPO','MMPOD','POID','poNo'),(181,'IO','IOD','IOID','toNo')):
            db.execute(f"INSERT dbo.{h}(RecordID,RTID,{no},orgID,ReportStatus,kdStatus) VALUES(?,?,N'LABDOC',N'G001',2,N'旧值')",-tid,tid)
            for k in ('K&1','K2'):
                db.execute(f'INSERT dbo.{d}(RecordID,{key}) VALUES(?,?)',-tid,k)
            before=rows(db,h)
            args=dict(TemplateID=tid,SourceTable=h,RecordID=-tid,OrgID='G001',FID=tid*100,StatusName='创建',Operation='save',TargetExists=True,Entries='<entries><e key="K2" id="2002"/><e key="K&amp;1" id="2001"/></entries>')
            def doc(**change): return call(db,'MM',**(args|change))
            check(h+' matched save',doc()[0]==1)
            check(h+' source key not array order',[(r[0],r[1]) for r in db.execute(f'SELECT {key},kdEntryID FROM dbo.{d} ORDER BY {key}')]==[('K&1',2001),('K2',2002)])
            check(h+' keeps NX workflow status',db.execute(f'SELECT ReportStatus FROM dbo.{h}').fetchval()==2)
            check(h+' repeat save',doc()[0]==1)
            after_h,after_d=rows(db,h),rows(db,d,key)
            for label,change in (
                ('wrong org',{'OrgID':'G003'}),('wrong template',{'TemplateID':102}),
                ('fid conflict',{'FID':9}),('unknown target',{'TargetExists':None}),
                ('unconfirmed delete',{'Operation':'delete'}),
                ('missing entry',{'Entries':'<entries><e key="K2" id="2002"/></entries>'}),
                ('wrong source key',{'Entries':'<entries><e key="NO" id="2001"/><e key="K2" id="2002"/></entries>'}),
                ('duplicate id',{'Entries':'<entries><e key="K&amp;1" id="2001"/><e key="K2" id="2001"/></entries>'}),
                ('duplicate key',{'Entries':'<entries><e key="K2" id="2001"/><e key="K2" id="2002"/></entries>'}),
                ('changed entry id',{'Entries':'<entries><e key="K&amp;1" id="2999"/><e key="K2" id="2002"/></entries>'}),
                ('empty receipt',{'Entries':'<entries/>'})):
                check(h+' rejects '+label,doc(**change)[0]==0 and rows(db,h)==after_h and rows(db,d,key)==after_d)
            for op,status in [('submit','审核中'),('audit','已审核'),('withdraw','创建'),('unaudit','创建')]:
                check(h+' '+op+' status only',doc(Operation=op,StatusName=status,Entries=None)[0]==1 and db.execute(f'SELECT kdStatus FROM dbo.{h}').fetchval()==status and rows(db,d,key)==after_d)
            db.execute("EXECUTE AS USER='JevWritebackExecuteOnly'")
            try: check(h+' execute-only principal succeeds',doc(Operation='audit',StatusName='已审核',Entries=None)[0]==1)
            finally: db.execute('REVERT')
            check(h+' delete marks status preserves ids',doc(Operation='delete',TargetExists=False,Entries=None)[0]==1 and db.execute(f'SELECT kdStatus FROM dbo.{h}').fetchval()=='已删除' and rows(db,d,key)==after_d)
        # Product gateway service -> unified pymssql connector -> these actual SQL
        # procedures. Only the ERP target is synthetic; no production writes.
        import sys
        from types import SimpleNamespace
        sys.path.insert(0, str(ROOT/'backend/src'))
        sys.path.insert(0, str(ROOT/'backend/tests'))
        sys.path.append(str(ROOT/'backend/.venv/Lib/site-packages'))
        import pytest
        from test_org_lifecycle_fanout import env as fixture_env
        from test_org_delivery import task, trigger
        from test_org_fanout import payload
        from jev_workspace.core.integrations import org_delivery, nx_writeback
        from jev_workspace.core.integrations.configuration import IntegrationConfig
        from jev_workspace.core.integrations.kingdee import mutations
        with pytest.MonkeyPatch.context() as patch:
            fixture=fixture_env.__wrapped__(patch,SimpleNamespace(param=2))
            service,targets,*_=next(fixture)
            try:
                service.sources._source=lambda _:dict(server='127.0.0.1',port=14333,username='',password_encrypted='',database=DB,tds_version='7.0')
                preview=service.sources.integration_preview
                def named(*args,**kwargs):
                    result=preview(*args,**kwargs)
                    for doc in result['documents']:
                        if doc['data'].get('Model',{}).get('FNumber')=='S7':
                            doc['data']['Model']['FName']='联测供应商'
                    return result
                service.sources.integration_preview=named
                original=mutations.read_target_document
                def view(*a,**kw):
                    data=original(*a,**kw)
                    data.update(kingdee_status_verified=True,kingdee_document_status_name='创建')
                    return data
                patch.setattr(mutations,'read_target_document',view)
                for code in ('01','02'):
                    db.execute('INSERT dbo.ORGT VALUES(?,?)',code,'测试组织'+code)
                db.execute("INSERT dbo.MMV(RecordID,venID) VALUES(7,N'CHAIN')")
                conf=task(True);conf.source_database=DB
                conf.target_options['source_binding']=dict(server='127.0.0.1',port=14333,database=DB)
                conf.target_options['nx_writeback']={'template_id':113}
                service.configurations.save(conf.to_dict())
                db.execute("ALTER TABLE dbo.KDShareMappingD ADD CONSTRAINT SimulatedWriteFailure CHECK(orgID<>N'02')")
                first=org_delivery.execute(service,payload())
                check('product chain reports local partial failure',not first['success'] and first['delivery_status']=='partial_success')
                check('product chain one account persisted',db.execute("SELECT COUNT(*) FROM dbo.KDShareMappingD WHERE RecordID=7").fetchval()==1)
                check('product snapshot via driver',tuple(db.execute('SELECT srcCode,srcName FROM dbo.KDShareMapping WHERE RecordID=7').fetchone())==('S7','联测供应商'))
                db.execute('ALTER TABLE dbo.KDShareMappingD DROP CONSTRAINT SimulatedWriteFailure')
                second=org_delivery.execute(service,payload())
                check('product chain retry repairs failed account',second['success'] and db.execute('SELECT COUNT(*) FROM dbo.KDShareMappingD WHERE RecordID=7').fetchval()==2)
                check('product chain no repeated target Save',[len(t.calls) for t in targets.values()]==[1,1])
                # A committed ERP Save followed by a local rollback must be
                # repaired before the next source read can omit its target IDs.
                conf=task(False);conf.source_database=DB
                conf.target_options['source_binding']=dict(server='127.0.0.1',port=14333,database=DB)
                conf.target_options['nx_writeback']={'template_id':112}
                service.configurations.save(conf.to_dict())
                db.execute("INSERT dbo.MMPO(RecordID,RTID,poNo,orgID,ReportStatus) VALUES(7,112,N'T7',N'01',1)")
                for key in ('A','B'): db.execute('INSERT dbo.MMPOD(RecordID,POID) VALUES(7,?)',key)
                service.targets.command_document_status=lambda *a:dict(kingdee_document_exists=True,kingdee_status_verified=True,kingdee_fid='800',kingdee_document_status_name='创建')
                db.execute("ALTER TABLE dbo.MMPO ADD CONSTRAINT SimulatedDocumentFailure CHECK(RecordID<>7 OR kdStatus<>N'创建')")
                r=trigger(service)
                check('product document target saved local failure',r['status']=='saved' and bool(nx_writeback.message(r)))
                check('product document local header and details rollback',db.execute('SELECT kdCode FROM dbo.MMPO WHERE RecordID=7').fetchval() is None and db.execute('SELECT COUNT(*) FROM dbo.MMPOD WHERE RecordID=7 AND kdEntryID IS NOT NULL').fetchval()==0)
                db.execute('ALTER TABLE dbo.MMPO DROP CONSTRAINT SimulatedDocumentFailure')
                nx_writeback.retry_document_writeback(service,IntegrationConfig.from_dict(service.configurations.get('org-po')),'7')
                check('product document retry header persisted',db.execute('SELECT kdCode FROM dbo.MMPO WHERE RecordID=7').fetchval()==800)
                check('product document retry matches source keys',[(r[0],r[1]) for r in db.execute('SELECT POID,kdEntryID FROM dbo.MMPOD WHERE RecordID=7 ORDER BY POID')]==[('A',101),('B',102)])
                check('product document repair does not call ERP again',len(targets['01'].calls)==2)
            finally:
                try: next(fixture)
                except StopIteration: pass
        db.execute("INSERT dbo.SDC(RecordID,cusID,cusName,CreateUser,CreateOrg) VALUES(8110,N'C001',N'客户甲',2,3)")
        for index in (1,2):
            check('customer mapping org '+str(index),master(TemplateID=110,RecordID=8110,SourceTable='SDC',OrgID='G00'+str(index),FID=6000+index,SrcCode='C001',SrcName='客户甲')[0]==1)
        check('one customer header',db.execute("SELECT COUNT(*) FROM KDShareMapping WHERE RecordID=8110 AND RTID=110 AND srcCode='C001' AND srcName=N'客户甲'").fetchval()==1)
        check('two organization identities',db.execute("SELECT COUNT(DISTINCT kdCode) FROM KDShareMappingD WHERE RecordID=8110").fetchval()==2)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed'
        report['error']=str(exc)
        raise
    finally:
        if db is not None: db.close()
        if created:
            admin.execute(f'ALTER DATABASE [{DB}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE')
            admin.execute(f'DROP DATABASE [{DB}]')
            report['disposable_database_removed']=True
        admin.close()
        report['results']=RESULTS
        report['passed']=len(RESULTS)
        OUT.parent.mkdir(parents=True,exist_ok=True)
        OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({k:v for k,v in report.items() if k!='results'},ensure_ascii=False))


if __name__=='__main__':
    main()
