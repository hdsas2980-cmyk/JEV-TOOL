"""Target operation vs raw form vs task mappings; all fixtures are synthetic."""
from copy import deepcopy
import pytest
from jev_workspace.target_catalog import merge_target_metadata, target_constraint_errors
from jev_workspace.core.integrations.target_defaults import has_target_default, default_errors

def form():
    return {"Id":"BD_MATERIAL", "Entrys":[{"Key":"Head", "EntityType":"HeadEntity", "Fields":[
        {"Key":"FGrouping", "Name":"业务分组", "GroupFieldTableName":"T_Group"},
        *[{"Key":f"FCustom{i}", "ElementType":1, "FieldType":231, "MustInput":int(i==0), "DefValue":"D" if i==1 else None} for i in range(354)]
    ]}]}

def test_group_catalog_uses_documented_operation_not_local_whitelist(monkeypatch):
    monkeypatch.setattr('jev_workspace.core.integrations.kingdee.catalog.target_fields', lambda *a: (_ for _ in ()).throw(AssertionError('local whitelist')))
    c=merge_target_metadata('material_group',form())
    assert c['metadata_field_count']==355
    assert c['directory_counts']['operation_fields']==5
    assert c['directory_counts']['interface_required']==2
    assert c['operation']=='GroupSave'
    assert {f['path'] for f in c['fields']}=={'GroupFieldKey','FNumber','FName','FParentId','FDescription'}
    assert all(f['source'].startswith('Kingdee.WebAPI.') for f in c['fields'])
    assert not any(f['path'].startswith('Model.') for f in c['fields'])

def test_group_default_is_target_rule_not_invented_literal():
    c=merge_target_metadata('material_group',form())
    f=next(f for f in c['fields'] if f['path']=='GroupFieldKey')
    assert not f['required'] and f['metadata_default'] is None
    assert has_target_default(f)
    assert not default_errors([{'target':'GroupFieldKey','use_target_default':True}],c)
    assert default_errors([{'target':'FName','use_target_default':True}],c)
    rows=[{'target':'FNumber'},{'target':'FName'},{'target':'FCustomOperationExtension'}]
    assert not target_constraint_errors({'mappings':rows},c)

def test_save_keeps_business_required_and_defaults_separate():
    c=merge_target_metadata('material',form());before=deepcopy(c)
    f=next(f for f in c['fields'] if f['path']=='Model.FCustom0')
    assert f['requirement']['level']=='business_required'
    assert f['requirement']['form_required'] is True and not f['required']
    default=next(f for f in c['fields'] if f['path']=='Model.FCustom1')
    assert has_target_default(default) and default['metadata_required'] is False
    assert len(c['fields'])==355
    assert not target_constraint_errors({'mappings':[{'target':'Model.FCustom2','target_type':'text'}]},c)
    assert c==before  # classification never manufactures actual mappings

@pytest.mark.parametrize('path',['FNumber','FName'])
def test_only_documented_required_parameters_are_enforced(path):
    c=merge_target_metadata('material_group',form())
    errors=target_constraint_errors({'mappings':[{'target':path}]},c)
    assert len(errors)==1 and '必填' in errors[0]
    assert 'GroupFieldKey' not in errors[0]


def test_default_group_queries_delegate_to_target_without_synthesizing_identifier():
    from types import SimpleNamespace
    from jev_workspace.core.integrations.kingdee.group_binding import task_group_field
    from jev_workspace.core.integrations.kingdee.inspection import KingdeeInspection
    assert task_group_field(SimpleNamespace(mappings=[])) == ""
    api=KingdeeInspection(None);calls=[]
    api._request=lambda method,data: calls.append((method,data)) or {"Result":{"ResponseStatus":{"IsSuccess":True},"NeedReturnData":[]}}
    assert api.group_records('BD_MATERIAL','')==[]
    assert calls[0][1]['GroupFieldKey']==''
    with pytest.raises(ValueError):api.group_records('BD_MATERIAL',None)


@pytest.mark.parametrize("key", [None, ""])
def test_history_default_group_uses_original_identity_not_current_default(key):
    from types import SimpleNamespace
    from jev_workspace.core.integrations.kingdee.target_query import read_group_command
    payload = {"FNumber":"G01", "FName":"group"}
    if key is not None: payload["GroupFieldKey"] = key
    calls = []
    api = SimpleNamespace(business_info=lambda _: form(),
        group_records=lambda _, group: calls.append(group) or [{"FID":7,"FNUMBER":"G01"}])
    assert read_group_command(api, "BD_MATERIAL", "7", payload)["kingdee_document_exists"]
    assert calls == ["FGrouping"]
    api.group_records = lambda *_: []
    with pytest.raises(ValueError, match="禁止自动重投"):
        read_group_command(api, "BD_MATERIAL", "7", payload)
    api.group_records = lambda *_: [{"FID":7,"FNUMBER":"OTHER"}]
    with pytest.raises(ValueError, match="禁止自动重投"):
        read_group_command(api, "BD_MATERIAL", "7", payload)


def test_history_default_group_duplicate_identity_never_confirms():
    from types import SimpleNamespace
    from jev_workspace.core.integrations.kingdee.target_query import read_group_command
    meta=form();meta["Entrys"][0]["Fields"].append({"Key":"FOtherGroup","GroupFieldTableName":"T_Other"})
    api=SimpleNamespace(business_info=lambda _:meta,group_records=lambda *_:[{"FID":7,"FNUMBER":"G01"}])
    with pytest.raises(ValueError,match="唯一核对"):
        read_group_command(api,"BD_MATERIAL","7",{"FNumber":"G01"})


def test_unused_blank_expression_survives_target_default_roundtrip_but_cannot_execute():
    from dataclasses import replace
    from jev_workspace.core.integrations.configuration import FieldMapping
    raw={"target":"GroupFieldKey","expression":{"kind":"field","value":""},"use_target_default":True}
    row=FieldMapping.from_dict(raw)
    assert row.to_dict()["expression"]==raw["expression"]
    assert FieldMapping.from_dict(row.to_dict()).to_dict()==row.to_dict()
    with pytest.raises(ValueError):FieldMapping.from_dict(dict(raw,use_target_default=False))
    with pytest.raises(ValueError):replace(row,use_target_default=False)
    # Arbitrary malformed expressions are not admitted through this narrow placeholder case.
    with pytest.raises(ValueError):FieldMapping.from_dict(dict(raw,expression={"kind":"function","value":""}))
