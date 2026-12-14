"""Shared NX operation routing: exercise the real command store and dispatch loop."""
from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_delivery_trigger_regression import configured_service, task as purchase_task
from test_gateway import gateway  # noqa: F401

from jev_workspace.core.api.integration_trigger import _external_writeback_payload, _target_read_payload
from jev_workspace.core.integrations.kingdee import mutations
from jev_workspace.core.integrations.kingdee.client import KingdeeClient, KingdeeClientError, KingdeeOperationResult
from jev_workspace.core.services.kingdee import KingdeeRequestError, KingdeeService


@pytest.fixture
def flow(monkeypatch):
    service, client = configured_service(monkeypatch)
    state = SimpleNamespace(service=service, client=client, status="C", fid=Decimal('9001.00'),
                            entries=[101, None], found=True, failure=None, steps=[], reads=[])
    metadata = {"PkFieldName": "FId", "Entrys": [{"Key": "FPOOrderEntry", "EntryPkFieldName": "FEntryID"}]}
    monkeypatch.setattr(mutations.KingdeeInspection, "business_info", lambda api, form: metadata)

    def read(api, form, kind, **kw):
        state.reads.append(kw['target_id'])
        return {"kingdee_fid": "9001", "kingdee_document_exists": state.found, "kingdee_bill_no": "PO-9001",
                "kingdee_document_status": state.status,
                "kingdee_entry_ids": [{"entity": "FPOOrderEntry", "entry_id": "101"},
                                      {"entity": "Other", "entry_id": "202"}]}

    def preview(config, **kw):
        identity = {"field": "MMPO.kdCode", "fid": state.fid, "entry_field": "MMPOD.kdEntryID",
                    "entries": state.entries, "path": "Model.FPOOrderEntry"}
        data = {} if kw['operation'] in {'delete','submit','audit','unaudit','withdraw'} else {"Model": {"FBillNo": "PO-9001", "FPOOrderEntry": [{}, {}]}}
        return {"status": "sample_validated", "documents": [{"identity": identity, "data": data}]}

    def send(action, **kw):
        state.steps.append(action)
        if state.failure == action:
            raise KingdeeClientError('kingdee_' + action + '_failed', '存在下游关联单据')
        if state.failure == action + '_timeout':
            raise KingdeeClientError('kingdee_network_error', 'private transport detail', unknown=True)
        return KingdeeOperationResult(action, True, '999' if state.failure == 'wrong_id' or state.failure == action + '_wrong_id' else '9001', 'PO-9001', {'ok': True})

    monkeypatch.setattr(mutations, 'read_target_document', read)
    service.sources.integration_preview = preview
    client.reverse_action = send
    client.save = lambda **kw: send('save', **kw)
    client.submit = lambda **kw: send('submit', **kw)
    client.audit = lambda **kw: send('audit', **kw)
    state.call = lambda op: service.trigger_task('task-po', selector={'record_id': '-7'}, operation=op)
    yield state
    service.close()


@pytest.mark.parametrize('op', ['auto', 'update'])
@pytest.mark.parametrize('status', ['A', 'C', 'D'])
def test_update_preserves_identity_not_sequence(flow, op, status):
    flow.status = status
    result = flow.call(op)
    assert flow.steps == (['unaudit'] if status == 'C' else []) + ['save', 'submit']
    assert flow.reads == ['9001']
    item = flow.service.store.get(result['outbox_id'])
    assert item['data']['Model']['FId'] == 9001 and item['data']['IsDeleteEntry'] is False
    assert item['data']['Model']['FPOOrderEntry'] == [{'FEntryID': 101}, {}]
    assert _external_writeback_payload(result)['operation'] == 'update'
    assert flow.service.store.integration_execution_records('task-po')[0]['operation'] == 'update'


@pytest.mark.parametrize('op,fid,reason', [('update', None, 'source_identity_missing'),
    ('delete', 0, 'source_identity_missing'), ('insert', 9001, 'source_already_bound'),
    ('delete', '1,2', 'invalid_source_identity'), ('auto', -2, 'invalid_source_identity'),
    ('update', True, 'invalid_source_identity'), ('delete', '5.4', 'invalid_source_identity')])
def test_invalid_binding_cannot_write(flow, op, fid, reason):
    flow.fid = fid
    with pytest.raises(KingdeeRequestError) as info:
        flow.call(op)
    assert info.value.code == reason and info.value.details['field'] == 'MMPO.kdCode'
    assert info.value.details['action'] and not flow.steps and not flow.reads


@pytest.mark.parametrize('entries', [[101, 101], [202, None], ['7,8', 101]])
def test_wrong_entry_stops_before_unaudit(flow, entries):
    flow.entries = entries
    with pytest.raises(KingdeeRequestError, match='MMPOD.kdEntryID 第'):
        flow.call('auto')
    assert not flow.steps


@pytest.mark.parametrize('op', ['delete', 'update', 'auto'])
def test_missing_does_not_insert(flow, op):
    flow.found = False
    with pytest.raises(KingdeeRequestError, match='未找到 MMPO.kdCode=9001'):
        flow.call(op)
    assert not flow.steps


@pytest.mark.parametrize('fid', [None, ' ', 0])
def test_new_source_does_not_require_target_query(flow, fid):
    flow.fid = fid
    assert _external_writeback_payload(flow.call('auto'))['operation'] == 'insert'
    assert flow.steps == ['save', 'submit'] and not flow.reads


def test_delete_command_is_durable_and_never_saves(flow):
    result = flow.call('delete')
    assert flow.steps == ['unaudit', 'delete']
    item = flow.service.query_command(result['outbox_id'])
    assert item['data'] == {'Ids': '9001'}
    assert _external_writeback_payload(item)['delivery_status'] == 'deleted'
    row = flow.service.store.integration_execution_records('task-po')[0]
    assert row['operation'] == 'delete' and row['kingdee_delete_status'] == 'success'
    assert not row.get('kingdee_save_status') and 'response' not in row


@pytest.mark.parametrize('failure,op,steps', [('unaudit','delete',['unaudit']),
    ('delete','delete',['unaudit','delete']), ('save','update',['unaudit','save']),
    ('submit','update',['unaudit','save','submit']), ('save_wrong_id','update',['unaudit','save']),
    ('delete_timeout','delete',['unaudit','delete']), ('unaudit_timeout','update',['unaudit'])])
def test_failure_does_not_retry_or_hide_partial_execution(flow, failure, op, steps):
    flow.failure = failure
    result = flow.call(op)
    body = _external_writeback_payload(result)
    assert flow.steps == steps and body['failed_operation'] == steps[-1]
    assert body['operation'] == op and body.get('completed_operations', []) == steps[:-1]
    assert body['action'] and body['kingdee_fid'] == '9001'
    if failure.endswith('_timeout') or failure.endswith('wrong_id'):
        assert body['delivery_status'] == 'unknown' and '不要自动重投' in body['message']
        assert 'private transport' not in str(body)
    else:
        assert '存在下游关联单据' in body['message'] and body['delivery_status'] == 'failed'
    if len(steps) > 1:
        assert '已完成反审核' in body['message']


@pytest.mark.parametrize('failure,status', [(None,'deleted'), ('withdraw','failed'), ('withdraw_timeout','unknown'),
                                            ('wrong_id','unknown'), ('delete','failed')])
def test_delete_pending_submission_withdraws_first(flow, failure, status):
    flow.status = 'B'
    flow.failure = failure
    body = _external_writeback_payload(flow.call('delete'))
    assert flow.steps == (['withdraw','delete'] if failure in {None,'delete'} else ['withdraw'])
    assert body['operation'] == 'delete' and body['delivery_status'] == status
    history = flow.service.store.integration_execution_records('task-po')[0]
    if failure:
        assert body['failed_operation'] == flow.steps[-1] and '撤销提交' in body['message']
        assert body.get('completed_operations', []) == flow.steps[:-1]
    if len(flow.steps) == 2:
        assert history['kingdee_withdraw_status'] == 'success'


def test_group_protocol_cannot_delete_material(monkeypatch):
    client = KingdeeClient()
    monkeypatch.setattr(client, '_operation', lambda **kwargs: kwargs)
    actual = client.reverse_action(action='delete', form_id='BD_MATERIAL', fid='81', group_field='FMaterialGroup')
    assert '.GroupDelete.' in actual['path']
    assert actual['payload'] == {'data': {'FormId':'BD_MATERIAL','GroupFieldKey':'FMaterialGroup','GroupPkIds':'81'}}
    with pytest.raises(ValueError):
        client.reverse_action(action='delete', form_id='BD_MATERIAL', fid='81,82')


@pytest.mark.parametrize('kind', [*KingdeeService._DOCUMENT_FORMS, *KingdeeService._TASK_DOCUMENT_FORMS])
def test_all_target_types_share_contract(kind):
    item = {'task_id':'task', 'trigger_task_id':'task', 'target_type':kind, 'document_type':kind,
            'lookup_mode':'target_number', 'target_number':'N', 'kingdee_fid':'123', 'kingdee_bill_no':'N'}
    success = _external_writeback_payload({**item, 'status':'saved'})
    assert success['operation'] == 'insert' and success['message'] == '新增成功。'
    duplicate = _external_writeback_payload({**item, 'status':'failed', 'kingdee_save_status':'failed',
        'error_code':'kingdee_save_failed','error_message':'单据编号重复'})
    assert duplicate['error_code'] == 'duplicate_number' and 'kingdee_fid' not in duplicate
    for exists in (True, False):
        response = _target_read_payload({**item,'kingdee_document_exists':exists})
        assert response['kingdee_query_status'] == ('found' if exists else 'not_found')
        assert not {'delivery_status', 'command_id', 'operation', 'nx_writeback_persisted', 'kingdee_status_verified'} & response.keys()
        assert ('kingdee_fid' in response) is exists


@pytest.mark.parametrize('reason, expected', [
    ('FNumber为G01的编码重复', 'duplicate_number'),
    ('编码为“TEST”的仓库，组织内编码唯一', 'duplicate_number'),
    ('违反字段唯一性要求：编码唯一。[TEST]在当前系统中已经被使用。', 'duplicate_number'),
    ('单据编号为“TEST”的其他出库单，部门和客户不允许同时为空！', 'kingdee_save_failed'),
    ('字段“采购员”是必填项', 'kingdee_save_failed'),
])
def test_duplicate_number_uses_target_rejection_not_existing_binding(reason, expected):
    body = _external_writeback_payload({'status':'failed', 'kingdee_save_status':'failed',
                                       'error_code':'kingdee_save_failed', 'error_message':reason})
    assert body['error_code'] == expected and reason in body['message']


@pytest.mark.parametrize('operation', ['delete', 'submit', 'audit', 'unaudit', 'withdraw'])
def test_identity_reads_root_id_and_preserves_template_filter_without_detail_join(operation):
    from test_delivery_trigger_regression import task
    from jev_workspace.core.integrations.configuration import ExpressionNode, SourceEntity
    from jev_workspace.core.integrations.expression import parse_expression
    from jev_workspace.core.integrations.preview import build_read_plan, identity_source, preview_page
    cfg = task()
    cfg.filters = [parse_expression('MMPO.RTID = 112')]
    cfg.source_entities.append(SourceEntity('table','dbo','MMPOD','lines','POID'))
    from dataclasses import replace
    cfg.mappings[0] = replace(cfg.mappings[0], expression=ExpressionNode('field', 'lines.missing'))
    projection = identity_source(cfg)
    assert len(cfg.source_entities) == 2 and cfg.enabled and cfg.mappings
    plan = build_read_plan(projection, {'MMPO':[{'name':n,'type':'int'} for n in ('RecordID','RTID','kdCode','kdCode2')]},
                           read_identity=True, record_key=1)
    assert 'JOIN' not in plan.sql and 'MMPO.kdCode2' not in plan.fields
    row = {'MMPO.RecordID':1,'MMPO.kdCode':25,'MMPO.RTID':112}
    result = preview_page(projection, plan, [row], operation=operation)
    assert result['documents'][0]['identity']['fid'] == 25
    rejected = preview_page(projection, plan, [{**row,'MMPO.RTID':222}], operation=operation)
    assert rejected['documents'] == [] and rejected['filter_miss']['values'] == {'MMPO.RTID':222}


@pytest.mark.parametrize('op,expected', [('submit','submitted'), ('audit','audited'), ('unaudit','unaudited'), ('withdraw','withdrawn')])
def test_transition_is_one_write_by_fid_only(flow, op, expected):
    flow.entries = ['bad']  # No Save, entry mapping, or implicit reverse.
    result = flow.call(op)
    body = _external_writeback_payload(result)
    assert flow.steps == [op] and not flow.reads
    assert body['operation'] == op and body['delivery_status'] == expected
    assert body['kingdee_fid'] == '9001' and 'kingdee_document_status' not in body
    assert result['data'] == {'Ids':'9001'} and not result['kingdee_save_status']
    assert flow.service.store.integration_execution_records('task-po')[0]['operation'] == op


@pytest.mark.parametrize('op', ['submit','audit','unaudit','withdraw'])
def test_transition_never_inserts_or_operates_on_group_owner(flow, op):
    flow.fid = 0
    with pytest.raises(KingdeeRequestError, match='回填') as info:
        flow.call(op)
    assert info.value.code == 'source_identity_missing' and not flow.steps
    with pytest.raises(KingdeeRequestError, match='分组目录'):
        mutations.prepare_operation(SimpleNamespace(target_type='material_group'), None, 'BD_MATERIAL', op,
                                    {'field':'kdCode','fid':9001}, {})


@pytest.mark.parametrize('op', ['submit','audit','unaudit','withdraw'])
@pytest.mark.parametrize('error', ['rejection', 'timeout', 'wrong_id'])
def test_single_step_failure_stops_and_explains(flow, op, error):
    flow.failure = {'rejection':op,'timeout':op+'_timeout','wrong_id':'wrong_id'}[error]
    body = _external_writeback_payload(flow.call(op))
    assert flow.steps == [op] and body['failed_operation'] == op and 'completed_operations' not in body
    if error == 'rejection':
        assert body['delivery_status'] == 'failed' and '存在下游关联单据' in body['message']
    else:
        assert body['delivery_status'] == 'unknown' and '不要自动重投' in body['message']


@pytest.mark.parametrize('fid', [None, 9001])
def test_save_does_not_run_workflow_or_reverse_approved_document(flow, fid):
    flow.fid = fid
    result = flow.call('save')
    assert flow.steps == ['save'] and result['status'] == 'saved'
    assert _external_writeback_payload(result)['operation'] == 'save'
    assert result['data']['Model'].get('FId') == fid


def test_manual_gateway_actions_through_store_and_outbound_protocol(gateway, flow, monkeypatch):  # noqa: F811
    cfg = purchase_task()
    cfg.target_actions = ['Save']
    flow.service.configurations.save(cfg.to_dict())
    monkeypatch.setattr(gateway.app.state, 'kingdee_service', flow.service)
    outbound = []
    api = KingdeeClient()
    def record(**kw):
        outbound.append(kw)
        return KingdeeOperationResult(kw['operation'], True, '9001', 'PO-9001', {'ok':True})
    monkeypatch.setattr(api, '_operation', record)
    for name in ('submit','audit','reverse_action'):
        setattr(flow.client, name, getattr(api, name))
    # Distinct manual calls, not twelve requests in a single rate-limit burst.
    from itertools import count
    monkeypatch.setattr(gateway.app.state.gateway_host.service().access, 'clock', count(1.0, 2.0).__next__)
    commands = set()
    url = '/g/modules/integration/executions'
    for op, status, live in [(None,'saved','A'),('update','saved','A'),('save','saved','A'),
                             ('submit','submitted','B'),('audit','audited','C'),('unaudit','unaudited','A'),('withdraw','withdrawn','D')]:
        payload = {'task_id':'task-po','record_id':'-7'}
        flow.fid = 9001 if op else None
        if op:
            payload['operation'] = op
        flow.client.live_status = live
        res = gateway.post(url, **{'params' if op in {'audit','save'} else 'json':payload})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body['operation'] == (op or 'insert') and body['delivery_status'] == status
        assert body['kingdee_document_status'] == live and body['kingdee_fid'] == '9001'
        assert body['command_id'] not in commands
        commands.add(body['command_id'])
        review = gateway.get('/g/modules/integration/commands', params={'command_id': body['command_id']}).json()
        assert review['operation'] == body['operation'] and review['delivery_status'] == status
    assert len(commands) == 7 and flow.steps == ['save'] * 3
    assert [o['operation'] for o in outbound] == ['submit','audit','unaudit','withdraw']
    for item, method in zip(outbound, ['Submit','Audit','UnAudit','ExecuteOperation'], strict=True):
        assert f'.{method}.' in item['path']
        assert item['payload'].get('opNumber') == ('CancelAssign' if method == 'ExecuteOperation' else None)
        assert item['payload']['formid'] == 'PUR_PurchaseOrder'
        data = item['payload']['data']
        assert data['Ids'] == '9001' and data['Numbers'] == [] and 'Model' not in data

@pytest.mark.parametrize('operation', ['auto', 'update', 'save'])
@pytest.mark.parametrize('enabled', [False, True])
def test_published_delete_missing_entries_is_only_applied_to_existing_document(flow, operation, enabled):
    cfg = purchase_task()
    cfg.target_actions = ['Save']
    cfg.target_options['action_options'] = {'delete_missing_entries': enabled, 'verify_base_data': True}
    flow.service.configurations.save(cfg.to_dict())
    result = flow.call(operation)
    data = flow.service.query_command(result['outbox_id'])['data']
    assert data['IsDeleteEntry'] is enabled
    assert data['Model']['FPOOrderEntry'] == [{'FEntryID': 101}, {}]
    assert data['ValidateFlag'] is data['NumberSearch'] is data['IsVerifyBaseDataField'] is True
    assert 'IsAutoSubmitAndAudit' not in data and flow.steps == ['save']


@pytest.mark.parametrize('operation', ['auto', 'insert', 'save', 'delete', 'submit', 'audit', 'unaudit', 'withdraw'])
def test_delete_option_does_not_change_insert_or_independent_action(flow, operation):
    cfg = purchase_task()
    cfg.target_actions = ['Save']
    cfg.target_options['action_options'] = {'delete_missing_entries': True}
    flow.service.configurations.save(cfg.to_dict())
    if operation in {'auto', 'insert', 'save'}:
        flow.fid = None
    result = flow.call(operation)
    data = flow.service.query_command(result['outbox_id'])['data']
    assert 'IsDeleteEntry' not in data
    if flow.fid:
        assert data == {'Ids': '9001'}

@pytest.mark.parametrize('delete,partial,changed_org', [(False, True, False), (True, True, False),
                                                         (False, False, False), (False, True, True)])
def test_protect_unsubmitted_rows_from_repeated_reference_events(flow, monkeypatch, delete, partial, changed_org):
    import json
    from jev_workspace.core.integrations.kingdee.mutations import prepare_operation
    metadata = {'PkFieldName': 'FID', 'Entrys': [
        {'Key': 'Rows', 'EntryPkFieldName': 'FEntryID'},
        {'EntityType': 'HeadEntity', 'Fields': [
            {'Key': 'FParty', 'PropertyName': 'PartyId', 'LookUpObjectFormId': 'BD_Party'},
            {'Key': 'FOrg', 'PropertyName': 'OrgId', 'LookUpObjectFormId': 'ORG_Organizations'},
            {'Key': 'FStaff', 'PropertyName': 'StaffId', 'LookUpObjectFormId': 'BD_Staff'},
            {'Key': 'FExtra', 'PropertyName': 'PartyId', 'LookUpObjectFormId': 'BD_Party'}]}]}
    monkeypatch.setattr(mutations.KingdeeInspection, 'business_info', lambda api, form: metadata)
    observed = {'kingdee_fid': '9001', 'kingdee_document_exists': True,
                'kingdee_entry_ids': [{'entity': 'Rows', 'entry_id': '101'}, {'entity': 'Rows', 'entry_id': '102'}],
                'target_data_json': json.dumps({'PartyId': {'Number': 'P'}, 'OrgId': {'Number': '100'},
                                                'StaffId': {'Number': '100'}})}
    monkeypatch.setattr(mutations, 'read_target_document', lambda *a, **kw: observed)
    cfg = purchase_task()
    cfg.target_options['action_options'] = {'delete_missing_entries': delete}
    ids = [101] if partial else [101, 102]
    model = {'FParty': {'FNumber': 'P'}, 'FOrg': {'FNumber': '200' if changed_org else '100'},
             'FStaff': {'FNumber': '0100'}, 'FExtra': {'FNumber': 'P', 'Id': 1}, 'Rows': [{'FQty': 10} for _ in ids]}
    identity = {'field': 'kdCode', 'fid': 9001, 'path': 'Model.Rows', 'entry_field': 'kdEntryID', 'entries': ids}
    prepare_operation(cfg, flow.client, 'TEST', 'save', identity, {'Model': model})
    assert ('FParty' not in model) == (partial and not delete and not changed_org)
    assert model['FStaff'] == {'FNumber': '0100'} and 'FExtra' in model
    assert model['Rows'][0] == {'FEntryID': 101, 'FQty': 10}

@pytest.mark.parametrize('enabled', [True, False])
@pytest.mark.parametrize('operation', ['audit', 'auto'])
def test_inventory_confirmation_is_scoped_to_published_audit(flow, enabled, operation):
    cfg = purchase_task()
    cfg.target_actions = ['Save'] if operation == 'audit' else ['Save', 'Submit', 'Audit']
    cfg.target_options.setdefault('action_options', {})['ignore_negative_stock'] = enabled
    flow.service.configurations.save(cfg.to_dict())
    flow.status = 'B' if operation == 'audit' else 'A'
    sent = []
    api = KingdeeClient()
    def outbound(**kw):
        sent.append(kw['payload']['data'])
        return KingdeeOperationResult(kw['operation'], True, '9001', 'PO-9001', {'ok': True})
    api._operation = outbound
    flow.client.audit = api.audit
    flow.client.submit = api.submit
    result = flow.call(operation)
    assert result['status'] == 'audited'
    assert len(sent) == (1 if operation == 'audit' else 2)
    assert sent[-1]['InterationFlags'] == ('STK_InvCheckResult' if enabled else '')
    assert not sent[-1]['IgnoreInterationFlag']
    assert not any(row.get('InterationFlags') for row in sent[:-1])
    assert 'InterationFlags' not in result.get('data', {})
