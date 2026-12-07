"""Automation guards use synthetic transports; never writes to a real target."""
import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def tools(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return (importlib.import_module("integration_live_regression"),
            importlib.import_module("integration_live_execute"))


@pytest.mark.parametrize("profile,allowed", [
    ({"base_url":"http://192.168.130.33/K3Cloud","account_id":"test"},True),
    ({"base_url":"http://192.168.130.33.evil.invalid/K3Cloud","account_id":"test"},False),
    ({"base_url":"http://192.168.2.100/K3Cloud","account_id":"test"},False),
    ({"base_url":"http://192.168.130.33/K3Cloud","account_id":"prod"},False),
])
def test_exact_host_and_account_allowlist(tools,profile,allowed):
    assert tools[0].binding_allowed(profile,"192.168.130.33","test") is allowed


@pytest.mark.parametrize("http,response,query,expected", [
    (200,{"delivery_status":"saved","target_type":"material_group"},{"kingdee_document_exists":True,"kingdee_query_status":"not_applicable"},"delivered_verified"),
    (200,{"delivery_status":"audited","deduplicated":True,"target_workflow":"audit"},{"kingdee_status_verified":True,"kingdee_document_status":"C"},"existing_verified"),
    (200,{"delivery_status":"saved"},{},"delivered_unverified"),
    (200,{"delivery_status":"audited","target_workflow":"audit"},{"kingdee_status_verified":True,"kingdee_document_status":"A"},"target_status_mismatch"),
    (503,{}, {},"unknown_requires_review"),
    (409,{"error":"unknown_manual_review"},{},"unknown_requires_review"),
    (409,{"error":"existing_command_other_task"},{},"failed_or_blocked"),
])
def test_observed_state_not_http_success_controls_classification(tools,http,response,query,expected):
    assert tools[1].classify_execution(http,response,query)==expected


def test_write_requires_opt_in_before_any_database_access(tools,tmp_path):
    with pytest.raises(ValueError,match="allow-target-write"):
        tools[1].execute(SimpleNamespace(allow_target_write=False,evidence=tmp_path))


def test_guard_blocks_wrong_target_and_unapproved_operation(tools,monkeypatch,tmp_path):
    module=tools[1];calls=[]
    monkeypatch.setattr(module.KingdeeClient,"_post",lambda *a,**k:calls.append((a,k)) or {})
    fake=SimpleNamespace(base_url="http://other.invalid",account_id="test")
    with module.guarded_transport("test.invalid","test",tmp_path,{}):
        with pytest.raises(RuntimeError,match="allowlist"):
            module.KingdeeClient._post(fake,"/DynamicFormService.Save.common.kdsvc",{},None)
        fake.base_url="http://test.invalid"
        with pytest.raises(RuntimeError,match="Operation"):
            module.KingdeeClient._post(fake,"/DynamicFormService.Delete.common.kdsvc",{},None)
    assert not calls


def test_guard_forces_no_redirect_and_does_not_log_login_credentials(tools,monkeypatch,tmp_path):
    module=tools[1];calls=[]
    monkeypatch.setattr(module.KingdeeClient,"_post",lambda *a,**k:calls.append((a,k)) or {"ok":True})
    fake=SimpleNamespace(base_url="http://test.invalid",account_id="test")
    with module.guarded_transport("test.invalid","test",tmp_path,{"task_id":"case"}):
        module.KingdeeClient._post(fake,"/AuthService.ValidateUser.common.kdsvc",{"password":"secret"},None)
        assert not (tmp_path/"target-operations.jsonl").exists()
        module.KingdeeClient._post(fake,"/DynamicFormService.Save.common.kdsvc",{"data":{}},None)
    assert all(k["no_redirects"] for _,k in calls)
    log=(tmp_path/"target-operations.jsonl").read_text(encoding="utf-8")
    assert "secret" not in log
    assert [json.loads(line)["state"] for line in log.splitlines()]==["started","responded"]


def test_evidence_init_refuses_source_overlap_and_overwrite(tools,tmp_path):
    with pytest.raises(ValueError,match="disjoint"):
        tools[0].initialize_evidence(tmp_path,tmp_path/"evidence","host","acct")
    root=tmp_path/"source";dest=tmp_path/"evidence";dest.mkdir();(dest/"data").mkdir()
    with pytest.raises(ValueError,match="already initialized"):
        tools[0].initialize_evidence(root,dest,"host","acct")

@pytest.mark.parametrize('status,expected', [
    ('verified','delivered_verified'), ('mismatch','payable_prices_mismatch'),
    ('not_generated','payable_prices_not_generated'), ('unverified','payable_prices_unverified'),
    ('unexpected','payable_prices_unverified'),
])
def test_return_execution_requires_downstream_price_result(tools, monkeypatch, status, expected):
    module=tools[1]
    monkeypatch.setattr(module,'inspect_return_payable_prices',lambda *a: {'status':status})
    row={'target_type':'purchase_return','result':'delivered_verified'}
    module.verify_return_acceptance(row,None,{}, {}, {'target_data_json':'{}'})
    assert row['primary_result']=='delivered_verified'
    assert row['result']==expected


@pytest.mark.parametrize('primary', ['unknown_requires_review','target_fields_mismatch','failed_or_blocked'])
def test_downstream_success_never_upgrades_failed_primary(tools,monkeypatch,primary):
    module=tools[1]
    monkeypatch.setattr(module,'inspect_return_payable_prices',lambda *a: {'status':'verified'})
    row={'target_type':'purchase_return','result':primary}
    module.verify_return_acceptance(row,None,{}, {}, {'target_data_json':'{}'})
    assert row['result']==primary


def test_return_read_failure_not_primary_success(tools,monkeypatch):
    def fail(*a): raise ValueError('read unavailable')
    monkeypatch.setattr(tools[1],'inspect_return_payable_prices',fail)
    row={'target_type':'purchase_return','result':'existing_verified'}
    tools[1].verify_return_acceptance(row,None,{}, {}, {'target_data_json':'{}'})
    assert row['result']=='payable_prices_unverified'
    assert row['primary_result']=='existing_verified'


def test_non_return_not_forced_through_payable_price_check(tools,monkeypatch):
    monkeypatch.setattr(tools[1],'inspect_return_payable_prices',lambda *a:pytest.fail('Not a return'))
    row={'target_type':'material','result':'delivered_verified'}
    tools[1].verify_return_acceptance(row,None,{}, {}, {})
    assert row=={'target_type':'material','result':'delivered_verified'}


def test_verification_phase_refuses_all_mutations(tools,monkeypatch,tmp_path):
    calls=[]
    monkeypatch.setattr(tools[1].KingdeeClient,'_post',lambda *a,**kw:calls.append(kw) or {})
    client=SimpleNamespace(base_url='http://test.invalid',account_id='test')
    with tools[1].guarded_transport('test.invalid','test',tmp_path,{'readonly':True}):
        for method in tools[1].MUTATIONS:
            with pytest.raises(RuntimeError,match='read-only'):
                tools[1].KingdeeClient._post(client,f'/DynamicFormService.{method}.common.kdsvc',{})
        tools[1].KingdeeClient._post(client,'/DynamicFormService.View.common.kdsvc',{})
    assert len(calls)==1
    assert not (tmp_path/'target-operations.jsonl').exists()


def test_permission_probe_rejects_another_actor_on_same_account(tools, monkeypatch, tmp_path):
    module = tools[1]
    calls = []
    monkeypatch.setattr(module.KingdeeClient, '_post', lambda *a, **k: calls.append(a) or {})
    fake = SimpleNamespace(base_url='http://test.invalid', account_id='test', username='different-user')
    with module.guarded_transport('test.invalid', 'test', tmp_path, {'expected_username': 'administrator'}):
        with pytest.raises(RuntimeError, match='username'):
            module.KingdeeClient._post(fake, '/DynamicFormService.Save.common.kdsvc', {}, None)
    assert calls == []
    assert not (tmp_path / 'target-operations.jsonl').exists()


def test_permission_probe_records_actor_without_login_secret(tools, monkeypatch, tmp_path):
    module = tools[1]
    monkeypatch.setattr(module.KingdeeClient, '_post', lambda *a, **k: {'Result': {'ResponseStatus': {'IsSuccess': True}}})
    fake = SimpleNamespace(base_url='http://test.invalid', account_id='test', username='Administrator', password='private-password')
    context = {'expected_username': 'administrator', 'task_id': 'permission-test'}
    with module.guarded_transport('test.invalid', 'test', tmp_path, context):
        module.KingdeeClient._post(fake, '/DynamicFormService.Save.common.kdsvc', {'formid': 'PUR_PurchaseOrder'}, None)
    text = (tmp_path / 'target-operations.jsonl').read_text(encoding='utf-8')
    assert 'private-password' not in text
    rows = [json.loads(line) for line in text.splitlines()]
    assert all(r['target_actor'] == {'host': 'test.invalid', 'account_id': 'test', 'username': 'Administrator'} for r in rows)
    assert [r['state'] for r in rows] == ['started', 'responded']
