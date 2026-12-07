"""Read-only acceptance of recorded live executions, including replay idempotency.

Never repeats Save/Submit/Audit. Transport rejects all target mutations, even if
an idempotency regression tries to issue one. Does not overwrite execution files.
"""
from __future__ import annotations
import argparse
import json
import secrets
from pathlib import Path

from fastapi.testclient import TestClient
from integration_live_execute import guarded_transport
from integration_live_diagnostics import compare_saved_model, compare_saved_group, _lookup
from integration_live_payable import inspect_return_payable_prices
from integration_live_regression import write_json, binding_allowed
from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.services.kingdee import KingdeeService
from jev_workspace.security import IdentityStore, JwtAuth


def actor_from_view(metadata, model, keys):
    candidates=[f for e in metadata.get('Entrys',[]) for f in e.get('Fields',[]) if f.get('Key','').casefold() in {k.casefold() for k in keys}]
    if len(candidates)!=1:raise ValueError('Actor metadata missing or ambiguous')
    obj=_lookup(model,candidates[0]['PropertyName'])
    if not isinstance(obj,dict):raise ValueError('Actor reference object missing')
    return {'id':str(_lookup(obj,'Id')),'name':obj.get('Name'),'metadata_key':candidates[0]['Key']}


def verify(args):
    root=args.evidence.resolve();out=root/args.output
    if out.resolve().parent!=root or out.exists():raise ValueError('Use a fresh local verification report path')
    baseline=json.loads((root/'baseline.json').read_text('utf8'))
    if (args.host,args.account)!=(baseline['allowed_host'],baseline['allowed_account']):raise ValueError('Target allowlist differs')
    files=[]
    for name in args.execution:
        p=(root/name).resolve()
        if p.parent!=root:raise ValueError('Execution path outside evidence')
        files.append(p)
    s=KingdeeService(KingdeeStore(root/'data/sqlite.db'))
    settings=Settings(root=root/'data',host='127.0.0.1',deployment_profile='development',gateway_enabled=True)
    app=create_app(settings);identity=IdentityStore(settings.root);identity.initialize()
    password='Jev!'+secrets.token_urlsafe(24)+'Aa9';identity.reset('regression',password,password,identity.view()['revision'])
    app.state.auth=JwtAuth(identity);app.state.kingdee_service=s;app.state.access_tokens=app.state.auth;app.state.admin_sessions=app.state.auth
    http=TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',51234))
    report={'target_mutations_allowed':False,'results':[],'target_username':args.username,'expected_actor_id':args.actor_id}
    try:
        login=http.post('/v1/auth/login',json={'username':'regression','password':password});assert login.status_code==200
        http.headers['Authorization']='Bearer '+login.json()['access_token'];http.cookies.clear()
        with guarded_transport(args.host,args.account,root,{'readonly':True,'expected_username':args.username}):
            for path in files:
                for execution in json.loads(path.read_text('utf8'))['results']:
                    if not execution.get('http_status'):continue
                    row={'id':execution['id'],'execution_file':path.name,'original_result':execution['result']};report['results'].append(row)
                    try:
                        command=execution['response']['command_id'];stored=s.store.get(command)
                        assert stored['source_system']=='nx-task:'+row['id']
                        cfg=IntegrationConfig.from_dict(s.configurations.get(row['id']))
                        profile=s.store.setting('integration-target:'+cfg.target_profile_id)
                        assert binding_allowed(profile,args.host,args.account) and profile['username'].casefold()==args.username.casefold()
                        observed=s.query_target(row['id'],target_id=str(execution['response']['kingdee_fid']))
                        assert observed.get('kingdee_document_exists') is True
                        ins,_=s.targets.readonly_inspection(cfg);sent=stored['data'];form=stored['form_id']
                        assert form.casefold()==observed['target_form_id'].casefold()
                        model=json.loads(observed['target_data_json'])
                        row.update(command_id=command,target_id=observed['kingdee_fid'],number=observed['kingdee_bill_no'],state=observed.get('kingdee_document_status'),target_type=cfg.target_type)
                        if cfg.target_type=='material_group':
                            field=sent['GroupFieldKey'];groups=ins.group_records(form,field)
                            matches=[g for g in groups if str(g['FID'])==str(observed['kingdee_fid'])];assert len(matches)==1
                            row['fields']=compare_saved_group(sent,matches[0],queried_group_field=field)
                            row['actor_scope']='administrator authenticated GroupSave transport; group query exposes no creator/auditor'
                            assert stored['status']=='saved'
                        else:
                            md=ins.business_info(form)
                            row['fields']=compare_saved_model(md,sent,model,locale=ins.client.lcid)
                            row['creator']=actor_from_view(md,model,['FCreatorId'])
                            row['approver']=actor_from_view(md,model,['FApproverId','FAuditorId'])
                            assert row['creator']['id']==args.actor_id and row['approver']['id']==args.actor_id
                            assert observed['kingdee_document_status']=='C'
                            if cfg.target_type=='purchase_return':
                                row['payable_prices']=inspect_return_payable_prices(ins,md,sent,model)
                                assert row['payable_prices']['status']=='verified'
                        assert row['fields']['status']=='verified'
                        # Any unexpectedly attempted remote write is blocked by guarded_transport.
                        replay=http.post('/g/modules/integration/executions',json=execution['request']);body=replay.json()
                        row['deduplication']={'http_status':replay.status_code,'deduplicated':body.get('deduplicated'),'command_id':body.get('command_id')}
                        assert replay.status_code==200 and body.get('deduplicated') is True and body.get('command_id')==command
                        row['result']='verified'
                    except Exception as error:
                        row.update(result='unverified',error_type=type(error).__name__,error=str(error) if isinstance(error,ValueError) else '')
                    write_json(out,report);print(row['id'],row['result'],flush=True)
        report['verified_count']=sum(r['result']=='verified' for r in report['results'])
        report['unverified_count']=sum(r['result']!='verified' for r in report['results'])
    finally:
        write_json(out,report);http.close();app.state.gateway_host.close();s.close()
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--evidence',type=Path,required=True);p.add_argument('--host',required=True);p.add_argument('--account',required=True)
    p.add_argument('--username',required=True);p.add_argument('--actor-id',required=True)
    p.add_argument('--execution',action='append',required=True);p.add_argument('--output',default='verification.json')
    result=verify(p.parse_args())
    if result['unverified_count']:raise SystemExit(1)

if __name__=='__main__':main()
