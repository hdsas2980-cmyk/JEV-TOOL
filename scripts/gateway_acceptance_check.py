"""Read isolated candidate health and exercise a fixture-only app credential.

Requires scripts/gateway_acceptance_runtime.py on 8879 and fault candidates on
8880/8881/8882. Never points to the production port or external databases.
"""
from pathlib import Path
import json
import httpx

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts'/'gateway-20261125'
checks=[]
for port,scenario in [(8879,'ready'),(8880,'disabled'),(8881,'corrupt'),(8882,'frontend-fault')]:
    with httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=15) as client:
        session=client.get('/v1/workspace/session');session.raise_for_status()
        client.headers['X-JEV-CSRF']=session.json()['csrf_token']
        core=client.get('/v1/workspace/status');integration=client.get('/v1/integration/tasks');workspace=client.get('/v1/gateway/workspace')
        assert core.json()['ready'] and integration.status_code==200
        assert workspace.status_code==(503 if scenario in {'disabled','corrupt'} else 200)
        checks.append({'scenario':scenario,'port':port,'core_ready':True,'integration_status':200,'gateway_status':workspace.status_code})
        if scenario!='ready':continue
        config=workspace.json()
        source=next(x for x in config['sources'] if x['name']=='隔离验收数据源')
        assert source['driver']=='sqlite' and source['database']=='acceptance.db', 'Only use the isolated verification source'
        endpoint=next(x for x in config['endpoints'] if x['path']=='acceptance/warehouses')
        assert endpoint['source_id']==source['id'] and endpoint['mode']=='query' and endpoint['private'] and endpoint['enabled']
        app=next(x for x in config['apps'] if x['name']=='隔离验收调用方')
        rotation=client.post(f'/v1/gateway/apps/{app["id"]}/rotate',json={'version':app['version']});rotation.raise_for_status()
        credential=rotation.json()['credential']
        path='/g/acceptance/warehouses'
        anonymous=client.get(path,params={'active':1})
        authorized=client.get(path,params={'active':1},headers={'Authorization':'Bearer '+credential})
        invalid=client.get(path,params={'active':'1 OR 1=1'},headers={'Authorization':'Bearer '+credential})
        assert anonymous.status_code==401 and authorized.status_code==200 and len(authorized.json()['rows'])==3 and invalid.status_code==422
        evidence={'candidate':str(client.base_url),'credential_setup':'rotated fixture through local API; plaintext credential not written to artifacts','anonymous_status':anonymous.status_code,'authorized_status':authorized.status_code,'authorized_result':authorized.json(),'injection_parameter_status':invalid.status_code,'app_id':app['id']}
        (OUT/'http-acceptance.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),'utf-8')
        exported=client.get('/v1/gateway/export');exported.raise_for_status()
        assert 'password' not in exported.text and 'secret_digest' not in exported.text
        (OUT/'export-verified.json').write_text(json.dumps(exported.json(),ensure_ascii=False,indent=2),'utf-8')
        logs=client.get('/v1/gateway/logs').json()['items']
        assert not any('secret' in x or 'password' in x or 'sql' in x or 'values' in x for x in logs)
        (OUT/'logs-verified.json').write_text(json.dumps(logs,ensure_ascii=False,indent=2),'utf-8')
(OUT/'isolation-http.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),'utf-8')
print(json.dumps({'passed':True,'checks':checks},ensure_ascii=False,indent=2))
