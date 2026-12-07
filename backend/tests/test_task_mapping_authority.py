"""Saved task mappings are the sole executable mapping contract."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.business_parameters import apply_business_parameters
from jev_workspace.target_catalog import read_bound_target_catalog, refresh_target_catalog


@pytest.mark.parametrize('kind,paths', [
    ('material', ['Model.SubHeadEntity.FBaseUnitId.FNumber']),
    ('purchase_order', ['Model.FPOOrderEntry[].FUnitID.FNumber','Model.FPOOrderEntry[].FEntryTaxRate']),
    ('purchase_in_stock', ['Model.FInStockEntry[].FRemainInStockUnitId.FNumber','Model.FPurchaseOrgId.FNumber','Model.FInStockFin.FSettleOrgId.FNumber']),
    ('purchase_return', ['Model.FPURMRBENTRY[].FBASEUNITID.FNumber','Model.FPURMRBENTRY[].FCarryUnitId.FNumber']),
    ('other_out_stock', ['Model.FEntity[].FBaseUnitId.FNumber','Model.FStockDirect']),
    ('production_return', ['Model.FEntity[].FUnitID.FNumber','Model.FStockDirect']),
])
def test_runtime_never_deletes_or_rewrites_saved_mappings(config,kind,paths):
    config=deepcopy(config)
    config.update(target_type=kind, target_options={'business_parameters':{'target':{'organization_code':'100'},'mapping':{'stock_direction':'IN'}}})
    config['mappings']=[{'target':p,'scope':'detail' if '[]' in p else 'header',
        'expression':{'kind':'field','value':'s.explicit_value'},'use_target_default':False} for p in paths]
    instance=IntegrationConfig.from_dict(config)
    original=instance.to_dict()
    for catalog in (None, {'fields':[]}):
        result=apply_business_parameters(instance,field_catalog=catalog)
        assert result.to_dict()==original
        assert result is not instance
        result.target_options['business_parameters']['mapping']['stock_direction']='OUT'
        assert instance.to_dict()==original


def test_runtime_does_not_change_tax_arithmetic_or_route(config):
    config['target_options']={'business_parameters':{'target':{'form_id':'BD_SUPPLIER'}},'route_review':{'form_id':'OTHER'}}
    config['mappings'][0]['expression']={'kind':'function','value':'mul','args':[{'kind':'field','value':'s.rate'},{'kind':'constant','value':100}]}
    instance=IntegrationConfig.from_dict(config)
    assert apply_business_parameters(instance).to_dict()==instance.to_dict()


def payload():
    return {'target_type':'supplier','target_profile_id':'bound','target_account':'account','target_options':{}}


def test_all_consumers_reject_wrong_form_observations():
    reader=SimpleNamespace(business_info=lambda _: {'Id':'BD_MATERIAL','Entrys':[]})
    with pytest.raises(ValueError,match='表单与任务不一致'):
        read_bound_target_catalog(reader,payload(),'fingerprint')


def test_binding_mismatch_is_rejected_before_read():
    def forbidden(_):raise AssertionError('must not read a different form')
    reader=SimpleNamespace(business_info=forbidden)
    request=payload();request['target_options']={'route_review':{'form_id':'BD_MATERIAL'}}
    with pytest.raises(ValueError,match='表单标识不一致'):
        read_bound_target_catalog(reader,request,'fingerprint')


def test_editor_and_reconciliation_observation_catalogs_are_identical():
    data={'Id':'BD_SUPPLIER','Entrys':[{'Key':'Head','EntityType':'HeadEntity','Fields':[{'Key':'FCustom','Name':'扩展字段','DataType':'string'}]}]}
    reader=SimpleNamespace(business_info=lambda _: deepcopy(data))
    targets=SimpleNamespace(readonly_inspection=lambda _: (reader,'fingerprint'))
    direct,raw=read_bound_target_catalog(reader,payload(),'fingerprint')
    remote=refresh_target_catalog(targets,payload(),include_value_directories=False)
    direct.pop('checked_at');remote.pop('checked_at')
    assert direct==remote
    assert raw==data

def test_grouping_choices_are_target_owned_not_a_hardcoded_default():
    from jev_workspace.core.integrations.kingdee.field_projection import group_parameter_hints
    raw={'Id':'BD_MATERIAL','Entrys':[{'Key':'Head','EntityType':'HeadEntity','Fields':[
        {'Key':'FCustomA','Name':[{'Key':2052,'Value':'目录A'}],'GroupFieldTableName':'T_A'},
        {'Key':'FCustomB','Name':[{'Key':2052,'Value':'目录B'}],'GroupFieldTableName':'T_B'},
    ]}]}
    catalog=group_parameter_hints(raw)
    enum=next(x for x in catalog['enum_parameters'] if x['path']=='GroupFieldKey')
    assert {x['value'] for x in enum['values']}=={'FCustomA','FCustomB'}
    field=next(x for x in catalog['fields'] if x['path']=='GroupFieldKey')
    assert 'suggested_value' not in field
    assert catalog['field_authority']=='target_operation_documentation'

def test_parameter_form_does_not_hide_conflicting_route():
    reader=SimpleNamespace(business_info=lambda _:pytest.fail('must reject before read'))
    request=payload();request['target_options']={'business_parameters':{'target':{'form_id':'BD_SUPPLIER'}},'route_review':{'form_id':'BD_MATERIAL'}}
    with pytest.raises(ValueError,match='表单标识不一致'):
        read_bound_target_catalog(reader,request,'fingerprint')
