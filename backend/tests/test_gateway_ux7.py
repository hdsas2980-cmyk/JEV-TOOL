import json,sqlite3
import pytest
from test_gateway import gateway, source, endpoint, online
from jev_workspace.gateway import database
from types import SimpleNamespace
import sys


def test_draft_connection_before_save_no_persistence(gateway):
    before=gateway.get('/v1/gateway/workspace').json()
    payload={'name':'unsaved','driver':'sqlite','database':'acceptance.db'}
    r=gateway.post('/v1/gateway/sources/test-draft',json=payload)
    assert r.status_code==200 and r.json()['connected']
    assert gateway.get('/v1/gateway/workspace').json()==before
    bad=gateway.post('/v1/gateway/sources/test-draft',json=payload|{'database':'missing.db'})
    assert bad.status_code==400
    assert gateway.get('/v1/gateway/workspace').json()==before


def test_edit_test_reuses_password_and_requires_current_version_without_saving(gateway,monkeypatch):
    # Never connect to the configured host: capture adapter arguments only.
    seen=[]
    monkeypatch.setattr(database.DatabaseRunner,'test',lambda self,s:seen.append(s) or {'connected':True})
    payload={'name':'draft','driver':'sqlserver','host':'fake.invalid','database':'test','username':'qa','password':'test-not-real'}
    item=source(gateway,**payload)
    old=gateway.get('/v1/gateway/workspace').json()
    r=gateway.post('/v1/gateway/sources/test-draft',params={'source_id':item['id']},json=payload|{'password':'','version':item['version'],'database':'other'})
    assert r.status_code==200 and seen[-1]['database']=='other' and seen[-1]['password_encrypted']
    assert 'test-not-real' not in r.text
    assert gateway.get('/v1/gateway/workspace').json()==old
    r=gateway.post('/v1/gateway/sources/test-draft',params={'source_id':item['id']},json=payload|{'version':0})
    assert r.status_code==409 and len(seen)==1


def test_catalog_search_beyond_first_300_and_literal_wildcards(gateway):
    src=source(gateway)
    # Test fixture root only, never real data.
    root=gateway.app.state.settings.root
    with sqlite3.connect(root/'gateway/sandbox/acceptance.db') as db:
        for i in range(320):db.execute(f'CREATE TABLE A{i:03}(x INT)')
        db.execute('CREATE TABLE WMMG(warehouse_code TEXT,warehouse_name TEXT)')
        db.execute('CREATE TABLE "percent%_literal"(x INT)')
    url='/v1/gateway/sources/'+src['id']+'/catalog'
    first=gateway.get(url).json();assert len(first['items'])==300 and first['truncated']
    assert not any(x['name']=='WMMG' for x in first['items'])
    found=gateway.get(url,params={'q':'wmmg'}).json();assert [x['name'] for x in found['items']]==['WMMG'] and not found['truncated']
    assert [x['name'] for x in gateway.get(url,params={'q':'%_'}).json()['items']]==['percent%_literal']
    assert gateway.get(url,params={'q':"' OR 1=1 --"}).json()['items']==[]
    assert [x['name'] for x in gateway.get(url,params={'table':'WMMG'}).json()['items']]==['warehouse_code','warehouse_name']
    assert gateway.get(url,params={'q':'x'*129}).status_code==422


def test_sqlserver_search_is_bound_not_interpolated(tmp_path,monkeypatch):
    from jev_workspace.core.kingdee import source_reader
    calls=[];closed=[]
    class Cursor:
        def execute(self,sql,args):calls.append((sql,args))
        def fetchall(self):return [{'schema':'dbo','name':'WMMG','type':'BASE TABLE'}]
    class DB:
        def cursor(self):return Cursor()
        def rollback(self):closed.append('rollback')
        def close(self):closed.append('close')
    monkeypatch.setitem(sys.modules,'pymssql',SimpleNamespace(connect=lambda **kw:DB()))
    monkeypatch.setattr(source_reader,'protect_secret',lambda *a,**kw:'test-only')
    src={'driver':'sqlserver','host':'fake','port':1433,'username':'test','password_encrypted':'test','database':'test'}
    result=database.DatabaseRunner(tmp_path).catalog(src,query="%_' OR 1=1")
    assert result==[{'schema':'dbo','name':'WMMG','type':'BASE TABLE'}]
    assert 'CHARINDEX' in calls[0][0] and calls[0][1]==("%_' OR 1=1",)
    assert closed==['rollback','close']
    calls.clear()
    result=database.DatabaseRunner(tmp_path).catalog(src)
    assert result[0]['name']=='WMMG'
    assert 'CHARINDEX' not in calls[0][0] and calls[0][1]==()
    assert 'TOP (301)' in calls[0][0] and 'ORDER BY' in calls[0][0]


def test_draft_connection_does_not_offline_published_endpoint(gateway):
    item=online(gateway,endpoint(gateway))
    before=gateway.get('/v1/gateway/workspace').json()
    src=next(s for s in before['sources'] if s['id']==item['source_id'])
    for name,status in [('acceptance.db',200),('missing.db',400)]:
        response=gateway.post('/v1/gateway/sources/test-draft',params={'source_id':src['id']},json={'name':src['name'],'driver':'sqlite','database':name,'version':src['version']})
        assert response.status_code==status
        assert gateway.get('/v1/gateway/workspace').json()==before


def test_draft_connection_requires_csrf_and_auth(gateway):
    payload={'name':'unsaved','driver':'sqlite','database':'acceptance.db'}
    gateway.headers.pop('Authorization')
    gateway.headers.pop('X-JEV-CSRF')
    assert gateway.post('/v1/gateway/sources/test-draft',json=payload).status_code==403
    gateway.cookies.clear()
    assert gateway.post('/v1/gateway/sources/test-draft',json=payload).status_code==401
