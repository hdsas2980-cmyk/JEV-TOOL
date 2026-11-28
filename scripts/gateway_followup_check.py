"""Verify G1/G2 against loopback-only isolated candidates, never production.

Usage: backend/.venv/Scripts/python.exe scripts/gateway_followup_check.py --cleanup --include-editor-fault
Temporary fixtures are only deleted when exact recorded IDs AND expected fixture names/paths match.
No credential plaintext is persisted. Business database writes are never performed.
"""
from pathlib import Path
import argparse
import json
import httpx

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts'/'gateway-followup-20261125'
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--cleanup',action='store_true')
parser.add_argument('--include-editor-fault',action='store_true')
args=parser.parse_args()
OUT.mkdir(parents=True,exist_ok=True)
results={}
with httpx.Client(base_url='http://127.0.0.1:8879',timeout=15) as client:
    session=client.get('/v1/workspace/session');session.raise_for_status()
    client.headers['X-JEV-CSRF']=session.json()['csrf_token']
    def workspace():
        r=client.get('/v1/gateway/workspace');r.raise_for_status();return r.json()
    ws=workspace()
    source=next(x for x in ws['sources'] if x['name']=='隔离验收数据源')
    assert source['driver']=='sqlite' and source['database']=='acceptance.db'
    api=next(x for x in ws['endpoints'] if x['path']=='acceptance/warehouses')
    assert api['source_id']==source['id'] and api['mode']=='query' and api['private'] and api['enabled']
    assert client.get('/v1/workspace/status').json()['ready']
    assert client.get('/v1/integration/tasks').status_code==200
    app=None
    try:
        r=client.post('/v1/gateway/config/apps',json={'name':'G1G2临时HTTP验收','groups':['default'],'description':'仅隔离验收，脚本finally删除'});r.raise_for_status();app=r.json()
        anonymous=client.get('/g/acceptance/warehouses',params={'active':1})
        authorized=client.get('/g/acceptance/warehouses',params={'active':1},headers={'Authorization':'Bearer '+app['credential']})
        injection=client.get('/g/acceptance/warehouses',params={'active':'1 OR 1=1'},headers={'Authorization':'Bearer '+app['credential']})
        assert anonymous.status_code==401 and authorized.status_code==200 and injection.status_code==422
        assert len(authorized.json()['rows'])==3
        results['http']={'anonymous':401,'authorized':200,'rows':3,'injection':422,'temporary_app_deleted_after_check':True}
    finally:
        if app:
            r=client.delete(f'/v1/gateway/config/apps/{app["id"]}',params={'version':app['version']});r.raise_for_status()
    exported=client.get('/v1/gateway/export');exported.raise_for_status()
    assert 'password' not in exported.text and 'secret_digest' not in exported.text and 'credential' not in exported.text
    results['export']={'interfaces':len(exported.json()['endpoints']),'credentials_excluded':True}
    (OUT/'export-source.json').write_text(json.dumps(exported.json(),ensure_ascii=False,indent=2),'utf-8')
    logs=client.get('/v1/gateway/logs').json()['items']
    assert not any({'sql','values','password','credential','secret_digest'}&set(x) for x in logs)
    results['logs']={'loaded':len(logs),'max_loaded':200,'sensitive_payload_fields':False}
    if args.cleanup:
        ids=json.loads((OUT/'temporary-endpoint-ids.json').read_text('utf-8'))
        removed=[]
        for item in workspace()['endpoints']:
            if item['id'] in ids:
                assert item['path'].startswith('g2-check/item-') and item['name'].startswith('G2验收临时接口 ')
                r=client.delete(f'/v1/gateway/config/endpoints/{item["id"]}',params={'version':item['version']});r.raise_for_status();removed.append(item['id'])
        temp=json.loads((OUT/'temporary-source.json').read_text('utf-8'))
        for item in workspace()['sources']:
            if item['id']==temp['id']:
                assert item['name']=='G1临时元数据故障验收' and item['driver']=='sqlite' and item['database']=='followup-missing.db'
                r=client.delete(f'/v1/gateway/config/sources/{item["id"]}',params={'version':item['version']});r.raise_for_status()
        final=workspace()
        assert not any(x['id'] in ids for x in final['endpoints'])
        assert not any(x['id']==temp['id'] for x in final['sources'])
        assert not any(x['id']==app['id'] for x in final['apps'])
        results['cleanup']={'removed_endpoint_count':len(removed),'temporary_source_absent':True,'temporary_app_absent':True,'remaining_api_count':len(final['endpoints'])}
    results['normal_candidate']={'core_ready':True,'integration_status':200,'gateway_ready':True,'port':8879}
if args.include_editor_fault:
    with httpx.Client(base_url='http://127.0.0.1:8883',timeout=15) as client:
        client.get('/v1/workspace/session').raise_for_status()
        assert client.get('/v1/workspace/status').json()['ready']
        assert client.get('/v1/integration/tasks').status_code==200
        assert client.get('/v1/gateway/workspace').status_code==200
        results['editor_fault_candidate']={'core_ready':True,'integration_status':200,'gateway_status':200,'port':8883}
(OUT/'http-and-cleanup.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),'utf-8')
print(json.dumps(results,ensure_ascii=False,indent=2))
