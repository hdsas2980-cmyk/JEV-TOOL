"""No real network writes: replay metadata/view contracts and acceptance failures."""
import importlib
from copy import deepcopy
from pathlib import Path

import pytest


@pytest.fixture
def diagnostics(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'scripts'))
    return importlib.import_module('integration_live_diagnostics')


@pytest.fixture
def example():
    metadata = {'Entrys': [
        {'Key': 'FBillHead', 'EntityType': 'HeadEntity', 'EntryName': 'BillHead', 'Fields': [
            {'Key': 'FBillNo', 'PropertyName': 'BillNo'}, {'Key': 'FDate', 'PropertyName': 'Date'}]},
        {'Key': 'FEntity', 'EntityType': 'EntryEntity', 'EntryName': 'Entry', 'Fields': [
            {'Key': 'FMaterialId', 'PropertyName': 'Material', 'LookUpObjectFormId': 'BD_MATERIAL'},
            {'Key': 'FUnitId', 'PropertyName': 'Unit', 'LookUpObjectFormId': 'BD_UNIT'},
            {'Key': 'FQty', 'PropertyName': 'Qty'}]},
    ]}
    payload = {'Model': {'FBillNo': 'TEST', 'FDate': '2026-12-07', 'FEntity': [
        {'FMaterialId': {'FNumber': 'A'}, 'FUnitId': {'FNumber': 'kg'}, 'FQty': 2},
        {'FMaterialId': {'FNumber': 'B'}, 'FUnitId': {'FNumber': 'ge'}, 'FQty': 5},
    ]}}
    view = {'BillNo': 'TEST', 'Date': '2026-12-07T00:00:00', 'Entry': [
        {'Material': {'Number': 'B'}, 'Unit': {'Number': 'ge'}, 'Qty': '5.000'},
        {'Material': {'Number': 'A'}, 'Unit': {'Number': 'kg'}, 'Qty': '2.000'},
    ]}
    return metadata, payload, view


def test_metadata_driven_readback_allows_target_reordering(diagnostics, example):
    before = deepcopy(example)
    result = diagnostics.compare_saved_model(*example)
    assert result['status'] == 'verified'
    assert len(result['checks']) == 3
    assert example == before


def test_same_columns_but_wrong_row_units_cannot_pass(diagnostics, example):
    m, p, v = example
    v['Entry'][0]['Unit'], v['Entry'][1]['Unit'] = v['Entry'][1]['Unit'], v['Entry'][0]['Unit']
    assert diagnostics.compare_saved_model(m, p, v)['status'] == 'mismatch'


@pytest.mark.parametrize('change', ['missing', 'extra', 'quantity', 'date', 'duplicate'])
def test_business_differences_fail(diagnostics, example, change):
    m, p, v = example
    if change == 'missing': v['Entry'].pop()
    if change == 'extra': v['Entry'].append(deepcopy(v['Entry'][0]))
    if change == 'quantity': v['Entry'][0]['Qty'] = 6
    if change == 'date': v['Date'] = '2026-12-08T00:00:00'
    if change == 'duplicate': v['Entry'][0] = deepcopy(v['Entry'][1])
    assert diagnostics.compare_saved_model(m, p, v)['status'] == 'mismatch'


@pytest.mark.parametrize('change', ['metadata', 'property', 'ambiguous', 'reference', 'heterogeneous'])
def test_unknown_never_counts_as_verified(diagnostics, example, change):
    m, p, v = example
    if change == 'metadata': m['Entrys'][1]['Fields'].pop()
    if change == 'property': del v['Entry'][0]['Qty']
    if change == 'ambiguous': v['Entry'][0]['qty'] = 5
    if change == 'reference': v['Entry'][0]['Unit']['FNumber'] = 'ge'
    if change == 'heterogeneous': p['Model']['FEntity'][0]['Extra'] = 1
    assert diagnostics.compare_saved_model(m, p, v)['status'] == 'unverified'


def test_omitted_defaults_not_claimed_verified(diagnostics, example):
    m, p, v = example
    v['DefaultUnit'] = 'Pcs'
    result = diagnostics.compare_saved_model(m, p, v)
    assert result['status'] == 'verified'
    assert result['scope'] == 'submitted_fields_only_not_omitted_defaults'


def test_no_head_or_ambiguous_metadata_fails_closed(diagnostics):
    assert diagnostics.compare_saved_model({}, {}, {})['status'] == 'unverified'


def test_accounting_close_is_not_order_close_or_missing_field(diagnostics):
    result = diagnostics.classify_target_errors({'Result': {'ResponseStatus': {'Errors': [
        {'Message': '库存组织已关账，日期必须大于2026-03-31'},
        {'Message': '采购订单已结案'}, {'Message': '单位不能为空'},
    ]}}})
    assert result['categories'] == {'accounting_period_closed': 1, 'document_closed': 1, 'required_value': 1}
    assert result['retry_authorized'] is False


def test_filter_observation_does_not_mutate_or_relax_filters(diagnostics):
    from contextlib import contextmanager
    from types import SimpleNamespace as S
    queries = []
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def execute(self, sql): queries.append(sql)
        def fetchall(self): return [{'RTID': 225, 'ReportStatus': 2, 'observed_count': 1}]
    class Reader:
        @contextmanager
        def connection(self, source): yield S(cursor=Cursor)
    config = S(source_entities=[S(alias='IO', name='IO', schema='dbo')], filters=[
        S(kind='comparison', value='eq', args=[S(kind='field', value='IO.' + name), S(kind='constant', value=value)])
        for name, value in [('RTID', 106), ('ReportStatus', 1)]])
    before = deepcopy(config)
    result = diagnostics.source_filter_diagnostics(Reader(), {}, config, {})
    assert config == before
    assert result['execution_filters_changed'] is False
    assert 'TOP 101' in queries[0] and 'GROUP BY [RTID],[ReportStatus]' in queries[0]
    assert result['groups'][0]['RTID'] == 225


def test_success_with_errors_is_warning_not_false_failure(diagnostics):
    result = diagnostics.classify_target_errors({'Result': {'ResponseStatus': {
        'IsSuccess': True, 'Errors': [{'Message': '暂存成功，单价必录且必须大于0'}]}}})
    assert result['operation_success'] is True
    assert result['errors'][0]['severity'] == 'warning'
    assert result['retry_authorized'] is False


@pytest.mark.parametrize('returned,expected', [([], 'blocked'), ([['6', 'C', 'A']], 'verified'),
    ([['6', 'D', 'A']], 'blocked'), ([['6', 'C', 'A'], ['6', 'C', 'A']], 'blocked'), ({'error': 'query failed'}, 'unverified')])
def test_reference_codes_exact_and_no_name_substitution(diagnostics, returned, expected):
    class Inspector:
        def business_info(self, form):
            assert form == 'BD_Department'
            return {'Entrys': [{'Fields': [{'Key': key} for key in ['FNumber', 'FDocumentStatus', 'FForbidStatus']]}]}
        def _request(self, operation, data):
            assert operation == 'ExecuteBillQuery'
            assert data['FilterString'] == "FNumber = '6'" and data['Limit'] == 3
            return returned
    metadata = {'Entrys': [{'Key': 'H', 'EntityType': 'HeadEntity', 'Fields': [
        {'Key': 'FDeptId', 'LookUpObjectFormId': 'BD_Department'}]}]}
    payload = {'Model': {'FDeptId': {'FNumber': '6'}}}
    result = diagnostics.inspect_references(Inspector(), metadata, payload)
    assert result['status'] == expected
    assert not result['changed_values']
    assert payload['Model']['FDeptId']['FNumber'] == '6'


def test_dynamic_reference_uses_declared_type_not_placeholder(diagnostics):
    forms = []
    class Inspector:
        def business_info(self, form):
            forms.append(form)
            return {'Entrys': [{'Fields': [{'Key': 'FNumber'}]}]}
        def _request(self, operation, data): return [['100']]
    meta = {'Entrys': [{'Key': 'H', 'EntityType': 'HeadEntity', 'Fields': [
        {'Key': 'FOwnerId', 'ElementType': 16, 'ControlFieldKey': 'FOwnerType', 'LookUpObjectFormId': 'BOS_ItemClass'}]}]}
    value = {'Model': {'FOwnerId': {'FNumber': '100'}, 'FOwnerType': 'BD_OwnerOrg'}}
    assert diagnostics.inspect_references(Inspector(), meta, value)['status'] == 'verified'
    assert forms == ['BD_OwnerOrg']
    del value['Model']['FOwnerType']
    assert diagnostics.inspect_references(Inspector(), meta, value)['status'] == 'unverified'


@pytest.mark.parametrize('locale,status', [(2052, 'verified'), (None, 'unverified'), (1033, 'unverified')])
def test_localized_text_uses_configured_locale_only(diagnostics, locale, status):
    meta = {'Entrys': [{'Key': 'H', 'EntityType': 'HeadEntity', 'Fields': [
        {'Key': 'FName', 'PropertyName': 'Name', 'ElementType': 36}]}]}
    result = diagnostics.compare_saved_model(meta, {'Model': {'FName': '物料'}}, {'Name': [{'Key': 2052, 'Value': '物料'}]}, locale=locale)
    assert result['status'] == status


def test_recorded_warning_survives_deduplicated_read(diagnostics):
    stored = {'data': {'Model': {}}, 'response': {'audit': {'Result': {'ResponseStatus': {
        'IsSuccess': True, 'Errors': [{'Message': '下游单价必录'}]}}}}}
    result = diagnostics.recorded_diagnostics(stored)
    assert result[0]['operation'] == 'audit'
    assert result[0]['errors'][0]['severity'] == 'warning'
    assert result[0]['retry_authorized'] is False


@pytest.mark.parametrize('groups,status', [([], 'blocked'),
    ([{'FID':1,'FNUMBER':'01.04'}], 'verified'),
    ([{'FID':1,'FNUMBER':'01.04'},{'FID':2,'FNUMBER':'01.04'}], 'blocked')])
def test_group_reference_uses_target_owned_directory(diagnostics,groups,status):
    class Inspector:
        def business_info(self, form): pytest.fail('BOS_FORMGROUP is not an independent bill object')
        def group_records(self,owner,field):
            assert (owner,field)==('BD_TEST','FCustomGroup')
            return groups
    md={'Id':'BD_TEST','Entrys':[{'Key':'H','EntityType':'HeadEntity','Fields':[
        {'Key':'FCustomGroup','ElementType':33,'LookUpObjectFormId':'BOS_FORMGROUP'}]}]}
    result=diagnostics.inspect_references(Inspector(),md,{'Model':{'FCustomGroup':{'FNumber':'01.04'}}})
    assert result['status']==status
    assert result['references'][0]['query_method']=='QueryGroupInfo'


def test_group_reference_without_owner_stays_unknown(diagnostics):
    class Inspector:
        def group_records(self,*args):pytest.fail('Cannot guess owner')
    md={'Entrys':[{'Key':'H','EntityType':'HeadEntity','Fields':[
        {'Key':'FGroup','ElementType':33,'LookUpObjectFormId':'BOS_FORMGROUP'}]}]}
    assert diagnostics.inspect_references(Inspector(),md,{'Model':{'FGroup':{'FNumber':'01'}}})['status']=='unverified'


@pytest.mark.parametrize('element,actual,expected', [
    (1,' ','verified'),(6,'','verified'),(36,[{'Key':2052,'Value':' '}],'verified'),
    (1,'NONEMPTY','mismatch'),(1,0,'mismatch'),(1,False,'mismatch'),
    (36,[{'Key':1033,'Value':' '}],'unverified')])
def test_only_target_declared_nullable_text_can_normalize_blank(diagnostics,element,actual,expected):
    md={'Entrys':[{'Key':'H','EntityType':'HeadEntity','Fields':[
        {'Key':'FValue','PropertyName':'Value','FieldType':231,'ElementType':element}]}]}
    result=diagnostics.compare_saved_model(md,{'Model':{'FValue':None}},{'Value':actual},locale=2052)
    assert result['status']==expected
    if expected=='verified':assert result['normalizations'][0]['rule']=='null_text_to_target_blank'


def test_numeric_or_unknown_type_never_uses_blank_normalization(diagnostics):
    md={'Entrys':[{'Key':'H','EntityType':'HeadEntity','Fields':[
        {'Key':'FValue','PropertyName':'Value','FieldType':106,'ElementType':7}]}]}
    result=diagnostics.compare_saved_model(md,{'Model':{'FValue':None}},{'Value':' '},locale=2052)
    assert result['status']=='mismatch' and not result['normalizations']


def test_scalar_only_master_has_no_references_to_resolve(diagnostics):
    meta={'Entrys':[{'Key':'H','EntityType':'HeadEntity','Fields':[{'Key':'FNumber'},{'Key':'FName'}]}]}
    result=diagnostics.inspect_references(object(),meta,{'Model':{'FNumber':'A','FName':'组'}})
    assert result['status']=='verified' and result['no_references_required']
    assert result['references']==[]


@pytest.mark.parametrize('model', [{}, {'Missing':'A'}, {'FNumber':{'Value':'A'}}, {'FNumber':['A']}])
def test_empty_or_unknown_reference_structure_still_fails_closed(diagnostics, model):
    meta={'Entrys':[{'Key':'H','EntityType':'HeadEntity','Fields':[{'Key':'FNumber'}]}]}
    assert diagnostics.inspect_references(object(),meta,{'Model':model})['status']=='unverified'


def test_scalar_reference_cannot_skip_resolution(diagnostics):
    meta={'Entrys':[{'Key':'H','EntityType':'HeadEntity','Fields':[{'Key':'FUnitId','LookUpObjectFormId':'BD_UNIT'}]}]}
    assert diagnostics.inspect_references(object(),meta,{'Model':{'FUnitId':'m'}})['status']=='unverified'


def test_group_save_contract_uses_group_fields_not_material_model(diagnostics):
    sent={'GroupFieldKey':'FMaterialGroup','FNumber':'G','FName':'组','FParentId':42,'FDescription':None}
    observed={'FID':8,'FNUMBER':'G','FNAME':'组','FPARENTID':42,'FDESCRIPTION':' '}
    result=diagnostics.compare_saved_group(sent,observed,queried_group_field='FMaterialGroup')
    assert result['status']=='verified' and len(result['normalizations'])==1
    observed['FPARENTID']=0
    assert diagnostics.compare_saved_group(sent,observed,queried_group_field='FMaterialGroup')['status']=='mismatch'
    assert diagnostics.compare_saved_group(sent,observed,queried_group_field='Other')['status']=='unverified'
    del observed['FPARENTID']
    assert diagnostics.compare_saved_group(sent,observed,queried_group_field='FMaterialGroup')['status']=='unverified'


@pytest.mark.parametrize('form,code,path_field,expected', [
    ('BD_UNIT','NEW','FCurrentUnitId','verified'),
    ('BD_UNIT','OTHER','FCurrentUnitId','blocked'),
    ('BD_UNIT','NEW','FDestUnitId','blocked'),
    ('BD_MATERIAL','NEW','FCurrentUnitId','blocked')])
def test_only_exact_new_unit_current_reference_can_wait_for_save(diagnostics,form,code,path_field,expected):
    class Inspector:
        def business_info(self, form):return {'Entrys':[{'Fields':[{'Key':'FNumber'}]}]}
        def _request(self,*args):return []
    meta={'Id':form,'Entrys':[
        {'Key':'H','EntityType':'HeadEntity','Fields':[{'Key':'FNumber'}]},
        {'Key':'SubHeadEntity','EntityType':'SubHeadEntity','Fields':[{'Key':path_field,'LookUpObjectFormId':'BD_UNIT'}]}]}
    payload={'Model':{'FNumber':'NEW','SubHeadEntity':{path_field:{'FNumber':code}}}}
    result=diagnostics.inspect_references(Inspector(),meta,payload)
    assert result['status']==expected
    if expected=='verified':assert result['references'][0]['status']=='deferred_self_create'
