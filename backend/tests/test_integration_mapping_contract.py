"""No real source reads or target writes; exercise persisted contracts and parser parity."""
import json
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.evaluation import evaluate
from jev_workspace.core.integrations.expression import parse_expression
from jev_workspace.core.integrations.kingdee.catalog import target_fields
from jev_workspace.core.integrations.preview import validate_target
from jev_workspace.core.integrations.target_defaults import has_target_default
from jev_workspace.target_catalog import (
    FORM_IDS,
    merge_target_metadata,
    target_constraint_errors,
)


def test_modification_order_refreshes_after_edit_publish_and_copy(admin, config):
    repo = admin.app.state.kingdee_service.configurations
    first = repo.save_draft(dict(config, id='z-first'), create=True)
    second = repo.save_draft(dict(config, id='a-second'), create=True)
    assert [row['id'] for row in repo.list_drafts()][:2] == ['a-second', 'z-first']
    assert repo.save_draft(dict(first, modified_at='2999-01-01T00:00:00Z'))['modified_at'] == first['modified_at']
    step_only = repo.save_draft(dict(first, editor_state={'step': 'source'}))
    assert step_only['modified_at'] == first['modified_at']
    assert repo.list_drafts()[0]['id'] == 'a-second'
    remark = '\n第一行 <A>\n第二行 & B'
    changed = repo.save_draft(dict(step_only, remark=remark, modified_at='1900-01-01T00:00:00Z'))
    assert changed['remark'] == remark
    assert changed['modified_at'] > second['modified_at']
    assert changed['version'] == first['version']
    assert repo.list_drafts()[0]['id'] == 'z-first'
    published = repo.publish('z-first', expected_version=changed['version'], expected_revision=changed['revision'])
    assert published['created_at'] == first['created_at']
    assert published['modified_at'] >= changed['modified_at']
    restored = type(repo)(repo.store)
    assert restored.list_drafts()[0]['id'] == 'z-first'
    copy = restored.save_draft(dict(published, id='copied'), create=True)
    assert copy['modified_at'] >= published['modified_at']
    assert restored.list_drafts()[0]['id'] == 'copied'


def test_legacy_task_order_never_uses_creation_date(admin, config):
    repo = admin.app.state.kingdee_service.configurations
    fixtures = {
        'a-only-created': {'created_at': '2999-01-01T00:00:00Z'},
        'b-published': {'published_at': '2026-01-01T00:00:00Z'},
        'c-modified': {'modified_at': '2026-01-01T01:00:00+00:30'},
        'd-no-dates': {'modified_at': 'invalid'},
    }
    for task_id, release in fixtures.items():
        value = IntegrationConfig.from_dict(dict(config, id=task_id)).to_dict()
        value['_release'] = release
        repo.store.put_setting(repo.PREFIX + task_id, value)
    rows = repo.list_drafts()
    assert [row['id'] for row in rows] == ['c-modified', 'b-published', 'a-only-created', 'd-no-dates']
    assert [row['modified_at'] for row in rows] == ['2026-01-01T01:00:00+00:30', '2026-01-01T00:00:00Z', None, None]


def test_legacy_creation_date_is_not_invented_or_written(admin, config):
    repo = admin.app.state.kingdee_service.configurations
    legacy = IntegrationConfig.from_dict(config).to_dict()
    repo.store.put_setting(repo.PREFIX+config['id'], legacy)
    repo.save_draft(dict(config,id='new-task'), create=True)
    assert repo.list_drafts()[-1]['created_at'] is None
    assert repo.store.setting(repo.PREFIX+config['id']) == legacy


@pytest.mark.parametrize('default,allowed',[(None,False),('',False),('  ',False),({},False),([],False),(0,True),(False,True),('False',True)])
def test_default_evidence(default, allowed):
    assert has_target_default({'available':True,'metadata_default':default,'default_evidence':{'api_omission_allowed':True,'source':'target.operation'}}) is allowed


def test_group_operation_uses_vendor_rule_not_parent_form_default():
    first = merge_target_metadata('material_group', {'Entrys':[{'Key':'Head','Fields':[{'Key':'FMaterialGroup','GroupFieldTableName':'T_GROUP','DefValue':'not-a-group-default'}]}]})
    second = merge_target_metadata('material_group', {'Entrys':[{'Key':'Other','Fields':[{'Key':'FMaterialGroup','GroupFieldTableName':'T_GROUP'}]}]})
    assert first['fields'] == second['fields']
    assert len(first['fields']) == 5
    assert {f['path'] for f in first['fields'] if f['required']} == {'FNumber','FName'}
    assert first['field_authority'] == 'target_operation_documentation'
    assert first['operation_schema_status'] == 'vendor_documented_with_live_group_binding'
    group = next(f for f in first['fields'] if f['path']=='GroupFieldKey')
    assert group['suggested_value'] == 'FMaterialGroup'
    assert has_target_default(group)
    assert not any('默认值' in e for e in target_constraint_errors({'mappings':[{'target':'GroupFieldKey','use_target_default':True}]},first))


@pytest.mark.parametrize('kind',list(FORM_IDS))
def test_every_target_has_unique_paths_and_default_gates(kind):
    fields = target_fields('kingdee', kind)
    keys = {'department': 'FDEPTID', 'customer': 'FCUSTID', 'purchase_requisition': 'FID'}
    if kind in keys:
        # This adapter deliberately has no static field list. Two different
        # account observations must drive two different, unpolluted catalogs.
        assert not fields
        for extension in ('FAccountA', 'FAccountB'):
            catalog = merge_target_metadata(kind, {
                'Id': FORM_IDS[kind], 'PkFieldName': keys[kind],
                'Operations': [{'OperationNumber': 'Save'}],
                'Entrys': [{'Key': 'FBillHead', 'EntityType': 'HeadEntity', 'Fields': [
                    {'Key': 'FName', 'Name': '名称'}, {'Key': extension, 'Name': '账套字段'}]}],
            })
            paths = [f['path'] for f in catalog['fields']]
            assert len(paths) == len(set(paths)) == 3
            assert set(paths) == {'Model.FName', 'Model.' + extension, 'Model.' + keys[kind]}
            assert all(f['label'] for f in catalog['fields'])
            assert target_constraint_errors({'mappings': [{'target': 'Model.' + extension,
                'use_target_default': True}]}, catalog)
    else:
        assert fields and len({f.path for f in fields}) == len(fields)
        assert all(field.label for field in fields)
    errors=target_constraint_errors({'mappings':[{'target':'not-in-catalog','use_target_default':True}]},{'fields':[]})
    assert errors


def test_runtime_rejects_unverified_default_even_if_source_expression_exists(config):
    value=deepcopy(config)
    value['mappings'][0]['use_target_default']=True
    with pytest.raises(ValueError,match='默认值'):
        validate_target(IntegrationConfig.from_dict(value))


def test_publication_uses_server_refreshed_default_snapshot(admin,config):
    repo=admin.app.state.kingdee_service.configurations
    value=deepcopy(config)
    value['mappings'][0]['use_target_default']=True
    draft=repo.save_draft(value,create=True)
    metadata={'code':value['target_type'],'account_id':value['target_account'],'profile_id':value.get('target_profile_id',''),'source':'Kingdee.QueryBusinessInfo','fields':[]}
    result=repo.publish(value['id'],expected_version=draft['version'],expected_revision=draft['revision'],target_metadata=metadata)
    assert repo.get(value['id'])['target_options']['target_metadata_review']==metadata
    assert not result['has_unpublished_changes']


def test_formatter_roundtrips_server_semantics():
    expressions=[
        "((WMMG.ReportStatus = 1)) 且 (或者((去空格(空值取代(WMMG.pmgID, '')) = ''), 并且((去空格(空值取代(WMMG.pmgID, '')) <> 去空格(WMMG.mgID)), (空值取代(WMMG.kdCode2, 0) > 0))))",
        'a - (b - c)', 'a / (b * c)', '(a + b) * c', 'a + (b + c)',
        '非 (a = b 或者 b = c)', '条件取值(a > b, a, b)',
        "空值取代('a\\\'\\\\b', '')", '-(a + b)', 'a * (b / c)',
        '(a = b) = (b = c)', '(a = b 或者 b = c) 并且 a > 0',
    ]
    originals=[parse_expression(text) for text in expressions]
    root=Path(__file__).resolve().parents[2]
    script="import {expressionText} from './frontend/src/editor-model.js';let s='';for await(const c of process.stdin)s+=c;console.log(JSON.stringify(JSON.parse(s).map(expressionText)));"
    run=subprocess.run(['node','--input-type=module','-e',script],input=json.dumps([n.to_dict() for n in originals]),text=True,encoding='utf-8',capture_output=True,cwd=root,check=True)
    formatted=json.loads(run.stdout)
    for before,text in zip(originals,formatted):
        after=parse_expression(text)
        for report in (0,1):
            for parent in ('','P','G',None):
                for code in (0,9,None):
                    fields={'a':12,'b':6,'c':2,'WMMG.ReportStatus':report,'WMMG.pmgID':parent,'WMMG.mgID':'G','WMMG.kdCode2':code}
                    assert evaluate(before,fields,{})==evaluate(after,fields,{}),text


def test_legacy_creation_time_is_backfilled_only_on_first_actual_edit(admin, config):
    repo = admin.app.state.kingdee_service.configurations
    legacy = IntegrationConfig.from_dict(config).to_dict()
    repo.store.put_setting(repo.PREFIX + config['id'], legacy)
    loaded = repo.get_draft(config['id'])
    assert repo.save_draft(dict(loaded, created_at='1900-01-01T00:00:00Z'))['created_at'] is None
    assert repo.store.setting(repo.PREFIX + config['id']) == legacy
    first = repo.save_draft(dict(loaded, remark='first actual edit', created_at='1900-01-01T00:00:00Z'))
    assert first['created_at'] and first['created_at'] != '1900-01-01T00:00:00Z'
    assert first['created_at_source'] == 'first_modified'
    assert first['version'] == loaded['version']
    second = repo.save_draft(dict(first, remark='second edit'))
    assert second['created_at'] == first['created_at']
    published = repo.publish(config['id'], expected_version=second['version'], expected_revision=second['revision'])
    assert published['created_at'] == first['created_at']
    assert published['created_at_source'] == 'first_modified'


@pytest.mark.parametrize('bad_date', [None, '', 'invalid', '2020-01-01T00:00:00'])
def test_unreliable_legacy_creation_time_replaced_only_by_successful_edit(admin, config, bad_date):
    repo = admin.app.state.kingdee_service.configurations
    legacy = IntegrationConfig.from_dict(config).to_dict()
    legacy['_release'] = {'schema': 1, 'published': True, 'revision': 3,
                          'created_at': bad_date, 'draft': deepcopy(legacy)}
    repo.store.put_setting(repo.PREFIX + config['id'], legacy)
    # The write boundary may omit an identical full draft. A rejected edit must
    # still leave the exact persisted baseline and unreliable date untouched.
    persisted = repo.store.setting(repo.PREFIX + config['id'])
    loaded = repo.get_draft(config['id'])
    assert loaded['created_at'] == bad_date
    with pytest.raises(ValueError, match='修订'):
        repo.save_draft(dict(loaded, revision=2, remark='conflicting edit'))
    assert repo.store.setting(repo.PREFIX + config['id']) == persisted
    changed = repo.save_draft(dict(loaded, remark='successful edit'))
    assert changed['created_at'] != bad_date
    assert changed['created_at_source'] == 'first_modified'


@pytest.mark.parametrize("evidence", [None, {}, {"api_omission_allowed": None}, {"api_omission_allowed": True}, {"api_omission_allowed": True, "source": "target.operation"}])
def test_unknown_operation_rule_does_not_invent_a_local_prohibition(evidence):
    assert has_target_default({"available": True, "metadata_default": 0, "default_evidence": evidence})


def test_explicit_target_prohibition_prevents_omission():
    assert not has_target_default({"available":True,"metadata_default":0,"default_evidence":{"api_omission_allowed":False,"source":"target.operation"}})
