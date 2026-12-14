"""Opt-in real gateway execution against an explicitly authorized test binding.

Uses the real ASGI routes, JWT validation, source driver and Kingdee client.
Only application lifetime/schedulers are omitted; no business handler is mocked.
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from integration_live_diagnostics import (
    classify_target_errors,
    compare_saved_model,
    compare_saved_group,
    recorded_diagnostics,
)
from integration_live_payable import inspect_return_payable_prices
from integration_live_regression import binding_allowed, config_hash, write_json
from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.kingdee.client import KingdeeClient
from jev_workspace.core.integrations.targets import reference_binding
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.services.kingdee import KingdeeService
from jev_workspace.security import IdentityStore, JwtAuth

MUTATIONS = {'Save', 'GroupSave', 'Submit', 'Audit', 'Push'}
READS = {'QueryBusinessInfo', 'QueryGroupInfo', 'ExecuteBillQuery', 'View', 'ValidateUser'}


@contextmanager
def guarded_transport(host, account, evidence, context):
    original = KingdeeClient._post
    def post(client, path, payload, *args, **kwargs):
        method = path.split('.common.kdsvc')[0].rsplit('.', 1)[-1]
        if urlsplit(client.base_url).hostname != host or client.account_id != account:
            raise RuntimeError('Regression target binding outside explicit allowlist')
        expected_username = context.get('expected_username')
        if expected_username and str(getattr(client, 'username', '')).casefold() != expected_username.casefold():
            raise RuntimeError('Regression target username differs from explicit permission-test actor')
        if method not in MUTATIONS | READS:
            raise RuntimeError('Operation outside regression allowlist: ' + method)
        if context.get('readonly') and method in MUTATIONS:
            raise RuntimeError('Post-execution verification is read-only')
        # Prevent HTTP redirects from crossing the approved host boundary.
        kwargs['no_redirects'] = True
        record = None
        if method in MUTATIONS:
            record = {'at': datetime.now(UTC).isoformat(), 'task_id': context.get('task_id'),
                      'operation': method, 'request': payload, 'state': 'started',
                      'target_actor': {'host': host, 'account_id': account, 'username': getattr(client, 'username', None)}}
            with (evidence/'target-operations.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps(record, ensure_ascii=False, default=str)+'\n')
        try:
            result = original(client, path, payload, *args, **kwargs)
            if record is not None:
                record.update(state='responded', response=result, diagnosis=classify_target_errors(result))
                context.setdefault('observations', []).append({'operation': method, **record['diagnosis']})
            return result
        except Exception as error:
            if record is not None:
                record.update(state='exception', error_type=type(error).__name__, error_code=getattr(error,'code',None))
            raise
        finally:
            if record is not None:
                with (evidence/'target-operations.jsonl').open('a', encoding='utf-8') as f:
                    f.write(json.dumps(record, ensure_ascii=False, default=str)+'\n')
    KingdeeClient._post = post
    try:
        yield
    finally:
        KingdeeClient._post = original


def classify_execution(http_status, response, query):
    if http_status >= 500 or response.get('delivery_status') == 'unknown' or response.get('error') == 'unknown_manual_review':
        return 'unknown_requires_review'
    status = response.get('delivery_status')
    exists = query.get('kingdee_document_exists')
    if http_status == 200 and status == 'deleted':
        return 'deleted_verified' if exists is False and query.get('kingdee_query_status') == 'not_found' else 'delivered_unverified'
    verified = query.get('kingdee_status_verified') is True
    if status == 'saved' and exists is True and query.get('kingdee_query_status') == 'found':
        verified = True
    if http_status == 200 and status in {'saved', 'submitted', 'audited'} and verified:
        workflow = response.get('target_workflow') or {'audited':'audit', 'submitted':'submit'}.get(status)
        if (workflow == 'audit' and query.get('kingdee_document_status') != 'C'
                or workflow == 'submit' and query.get('kingdee_document_status') not in {'B', 'C'}):
            return 'target_status_mismatch'
        return 'existing_verified' if response.get('deduplicated') else 'delivered_verified'
    if http_status == 200:
        return 'delivered_unverified'
    return 'failed_or_blocked'



def verify_return_acceptance(row, inspector, metadata, sent, observed):
    """Downstream price acceptance is mandatory for audited purchase-return runs.

    Do not upgrade a failed/unknown primary command when a downstream read succeeds.
    This function only calls the inspection interface (query/view), never a retry.
    """
    if row.get('target_type') != 'purchase_return':
        return
    primary = row.get('result')
    row['primary_result'] = primary
    try:
        result = inspect_return_payable_prices(
            inspector, metadata, sent, json.loads(observed['target_data_json'])
        )
    except Exception as error:  # noqa: BLE001 - never retry a target write for a verification error
        result = {'status': 'unverified', 'error_type': type(error).__name__}
    row['payable_price_verification'] = result
    if primary in {'delivered_verified', 'existing_verified'}:
        status = result.get('status')
        if status != 'verified':
            row['result'] = 'payable_prices_' + (status if status in {'mismatch', 'not_generated', 'unverified'} else 'unverified')


def execute(args):
    if not args.allow_target_write:
        raise ValueError('Real writes require --allow-target-write; run the audit first.')
    root = args.evidence.resolve()
    baseline = json.loads((root/'baseline.json').read_text(encoding='utf-8'))
    if (args.host, args.account) != (baseline['allowed_host'], baseline['allowed_account']):
        raise ValueError('Allowlist differs from the original evidence baseline.')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,48}', args.run_name):
        raise ValueError('Invalid run name')
    audit_path = (root / args.audit_file).resolve()
    if not audit_path.is_relative_to(root):
        raise ValueError('Audit evidence must stay inside the evidence directory')
    audit = json.loads(audit_path.read_text(encoding='utf-8'))
    if (audit['allowed_host'], audit['allowed_account']) != (args.host, args.account):
        raise ValueError('Audit allowlist differs from explicit write authorization')
    result_path = root / ('execution.json' if args.run_name == 'initial' else 'execution-' + args.run_name + '.json')
    if result_path.exists():
        raise ValueError('Execution evidence already exists. Query prior commands; do not blindly rerun.')
    service = KingdeeService(KingdeeStore(root/'data/sqlite.db'))
    settings = Settings(root=root/'data',host='127.0.0.1',deployment_profile='development',gateway_enabled=True)
    app = create_app(settings)
    identity = IdentityStore(settings.root)
    identity.initialize()
    password = 'Jev!' + secrets.token_urlsafe(24) + 'Aa9'
    identity.reset('regression', password, password, identity.view()['revision'])
    app.state.auth = JwtAuth(identity)
    app.state.kingdee_service = service
    app.state.access_tokens = app.state.auth
    app.state.admin_sessions = app.state.auth
    http = TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 51234))
    report = {'transport':'real_application_ASGI_no_schedulers', 'source_mocked':False, 'target_mocked':False,
              'allowed_host':args.host,'allowed_account':args.account,'results':[]}
    context = {'expected_username': getattr(args, 'username', None)}
    priority = {'unit_group':0,'unit':1,'warehouse':2,'material_group':3,'supplier':4,'material':5,'purchase_order':6,'purchase_in_stock':7}
    try:
        response = http.post('/v1/auth/login',json={'username':'regression','password':password})
        assert response.status_code == 200, response.text
        http.headers['Authorization'] = 'Bearer ' + response.json()['access_token']
        http.cookies.clear()
        report['login_status'] = 200
        with guarded_transport(args.host,args.account,root,context):
            for audited in sorted(audit['results'],key=lambda x:priority.get(x.get('target_type'),8)):
                row = {k:audited.get(k) for k in ['id','name','version','target_type','original_status','actions','status']}
                report['results'].append(row)
                task_id = audited['id']; context['task_id'] = task_id
                context['observations'] = []
                context['readonly'] = False
                if audited['status'] != 'preview_passed':
                    row['result']='excluded' if audited['status']=='excluded_target' else 'blocked_preflight'
                    write_json(result_path,report)
                    continue
                raw = service.store.setting('integration-config:'+task_id)
                profile = service.store.setting('integration-target:'+raw['target_profile_id'])
                if not binding_allowed(profile,args.host,args.account) or config_hash(raw)!=audited['configuration_sha256']:
                    raise ValueError('Task/target changed after audit: '+task_id)
                if context['expected_username'] and str(profile.get('username', '')).casefold() != context['expected_username'].casefold():
                    raise ValueError('Saved target user differs from permission-test actor')
                row['target_actor'] = {k: profile.get(k) for k in ('base_url', 'account_id', 'username')}
                draft = service.configurations.get_draft(task_id)
                service.configurations.set_status(task_id,enabled=True,expected_version=raw['version'],expected_revision=draft['revision'])
                row['enabled_in_isolated_copy_only'] = not raw.get('enabled')
                row['record_id'] = str(audited['selected_record_id'])
                selector = audited.get('external_selector') or {'record_id':row['record_id']}
                mode = raw.get('target_options', {}).get('trigger_selector')
                if set(selector) != {mode} or not isinstance(selector[mode], str) or not selector[mode].strip():
                    raise ValueError('Audit selector does not match published task')
                # This harness creates fresh fixtures only. Never mutate a pre-existing target.
                row['request'] = {'task_id':task_id, **selector, 'operation':'insert'}
                row['result']='dispatch_started'
                write_json(result_path,report)  # Durable marker BEFORE possible remote side effect.
                started = time.monotonic()
                response = http.post('/g/modules/integration/executions',json=row['request'])
                context['readonly'] = True
                row.update(http_status=response.status_code,response=response.json(),elapsed_seconds=round(time.monotonic()-started,3))
                body = row['response']
                command = body.get('command_id')
                if command:
                    time.sleep(1.1)
                    queried = http.get('/g/modules/integration/commands',params={'command_id':command})
                    row['query_http_status']=queried.status_code
                    row['query']=queried.json()
                    stored = service.store.get(command)
                    # Outbox has no login secrets; capture diagnostic subset only.
                    row['outbox'] = {k:stored.get(k) for k in ['status','error_code','error_message','kingdee_fid','kingdee_bill_no','kingdee_save_status','kingdee_submit_status','kingdee_audit_status','response']}
                row['result'] = classify_execution(response.status_code, body, row.get('query', {}))
                # Read the ACTUAL durable outbound request, not a reconstructed preview.
                # Never dispatch or retry while collecting post-execution acceptance.
                if command:
                    try:
                        if not stored or stored['source_system'] != 'nx-task:' + task_id:
                            raise ValueError('Command does not belong to current task')
                        binding = service.store.setting('integration-command-target:' + command)
                        if not binding or reference_binding(profile) != binding:
                            raise ValueError('Original command target differs from current binding')
                        sent = stored['data']
                        cfg = IntegrationConfig.from_dict(service.configurations.get(task_id))
                        identity = sent.get('Model', {}).get('FBillNo') or sent.get('Model', {}).get('FNumber')
                        if body.get('kingdee_fid'):
                            observed = service.query_target(task_id, target_id=str(body['kingdee_fid']))
                        elif identity:
                            observed = service.query_target(task_id, target_number=str(identity))
                        else:
                            observed = {'kingdee_query_status': 'unverified_no_identity'}
                        row['target_readback'] = observed
                        if observed.get('kingdee_document_exists') and observed.get('target_data_json'):
                            inspector, _ = service.targets.readonly_inspection(cfg)
                            form = stored['form_id']
                            if str(observed.get('target_form_id', '')).casefold() != form.casefold():
                                raise ValueError('Current task form differs from original command')
                            metadata = inspector.business_info(form)
                            if cfg.target_type == 'material_group':
                                group_field = sent.get('GroupFieldKey')
                                groups = inspector.group_records(form, group_field)
                                matches = [g for g in groups if str(g.get('FID')) == str(observed.get('kingdee_fid'))]
                                if len(matches) != 1:
                                    raise ValueError('Group query did not resolve exactly one saved FID')
                                row['field_verification'] = compare_saved_group(sent, matches[0], queried_group_field=group_field)
                            else:
                                row['field_verification'] = compare_saved_model(metadata, sent, json.loads(observed['target_data_json']), locale=inspector.client.lcid)
                            if row['result'] in {'delivered_verified', 'existing_verified'} and row['field_verification']['status'] != 'verified':
                                row['result'] = 'target_fields_' + row['field_verification']['status']
                            if 'Audit' in audited.get('actions', []):
                                verify_return_acceptance(row, inspector, metadata, sent, observed)
                    except Exception as error:  # noqa: BLE001 - record failed verification without retrying writes
                        row['field_verification'] = {'status': 'unverified', 'error_type': type(error).__name__}
                        if row['result'] in {'delivered_verified', 'existing_verified'}:
                            row['result'] = 'target_fields_unverified'
                row['target_diagnostics'] = list(context['observations']) or (recorded_diagnostics(stored) if command else [])
                row['target_warnings'] = [err for op in row['target_diagnostics'] for err in op['errors'] if err['severity'] == 'warning']
                if row['result'] in {'delivered_verified', 'existing_verified'} and row['target_warnings']:
                    row['result'] += '_with_warnings'
                write_json(result_path,report)
                print(row['name'],row['http_status'],row['result'],body.get('error') or body.get('delivery_status'),flush=True)
                time.sleep(2)  # Respect normal gateway burst/rate limits.
    finally:
        write_json(result_path,report)
        http.close()
        app.state.gateway_host.close()
        service.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--evidence',type=Path,required=True)
    p.add_argument('--host',required=True)
    p.add_argument('--account',required=True)
    p.add_argument('--allow-target-write',action='store_true')
    p.add_argument('--username',help='Require this exact target login for a scoped permission test')
    p.add_argument('--audit-file',default='audit.json')
    p.add_argument('--run-name',default='initial')
    execute(p.parse_args())

if __name__=='__main__':main()
