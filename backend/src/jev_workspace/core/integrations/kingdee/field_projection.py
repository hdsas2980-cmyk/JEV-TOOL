"""Generic Kingdee payload projections of target-owned field observations.

A codec describes what JEV can assemble, never which business fields a target is
allowed to have. No business-object field whitelist is consulted for Save fields.
"""
from __future__ import annotations

import re
from collections import Counter
from copy import deepcopy

from .entry_links import link_fields
from .inspection import OBSERVED_TASK_FORMS
from .metadata import normalize_business_info
from .value_codecs import LinkedDefinitions, reference_identity

# Transport codecs, not business field identities. Complex/multiple references
# require a different assembler and remain visible with an explicit limitation.
_COMPLEX_ELEMENTS = {24, 1011, 60015, 60523}
_SCALAR_ELEMENTS = {1, 2, 3, 4, 5, 6, 8, 9, 12, 20, 21, 22, 26, 28, 36, 40, 47, 50, 51, 55}


def _codec(field):
    evidence = field['type_evidence']
    try:
        element = int(evidence['element_type']) if evidence['element_type'] is not None else None
    except (ValueError, TypeError):
        element = None
    if element in _COMPLEX_ELEMENTS or evidence['storage_hint'] == 'binary':
        return None, 'unsupported', 'JEV暂未提供此复合/多值/二进制字段的报文组装器。'
    if field['shape'] == 'reference':
        return 'text', 'reference_number', ''
    if element == 8:
        return 'boolean', 'scalar', ''
    if field['shape'] == 'enum':
        return evidence['storage_hint'] or 'text', 'scalar', ''
    if element in _SCALAR_ELEMENTS and evidence['storage_hint'] in {'text','integer','decimal','date','datetime','boolean'}:
        return evidence['storage_hint'], 'scalar', ''
    # Older providers may omit the type code. Preserve the field, but do not
    # assert a target API type. An explicit mapping controls local conversion.
    return None, 'explicit_conversion', '目标未提供可识别的接口类型；填充类型是任务选择的转换方式，不是目标类型证明。'


def operation_evidence(observed):
    """Operation names are evidence of presence, never of write permission or fields."""
    operations = observed['operations']
    names = [row['OperationNumber'].strip() for row in operations
             if isinstance(row, dict) and isinstance(row.get('OperationNumber'), str)
             and row['OperationNumber'].strip().casefold() not in {'', 'none'}] if isinstance(operations, list) else []
    counts = Counter(name.casefold() for name in names)
    heads = [e for e in observed['entities'] if e['entity_type'].casefold() == 'headentity']
    pk = observed['form_properties'].get('PkFieldName')
    if (len(heads) != 1 or heads[0]['path'] != 'Model' or not isinstance(pk, str)
            or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', pk)
            or str(heads[0]['primary_key']['key'] or pk).casefold() != pk.casefold()):
        pk = None
    return {
        'form_id': observed['form_id'], 'head_primary_key': pk,
        'operation_numbers': [n for n in names if counts[n.casefold()] == 1],
        'ambiguous_operations': sorted(k for k, v in counts.items() if v > 1),
    }


def project_save_catalog(metadata, *, observation=None, reader=None, selected_paths=None):
    linked = LinkedDefinitions(reader, selected_paths)
    observed = observation if observation is not None else normalize_business_info(metadata)
    fields, enum_parameters = [], []
    for item in observed['fields']:
        value_type, codec, reason = _codec(item)
        supported = item['projectable_identity'] and codec != 'unsupported'
        if not item['projectable_identity']:
            reason = '目标字段身份/实体关系存在歧义，无法确定报文路径：' + '、'.join(item['issues'])
        path = item['path']
        identity = None
        if path and codec == 'reference_number':
            identity, role = reference_identity(item['reference']['form_id'], item['key'])
            path += '.' + identity
            if identity != 'FNumber':
                codec = 'reference_identity'
                value_type = 'integer' if identity == 'FUserID' else 'text'
        enums = [{'value':deepcopy(v['value']),'label':v['label']} for v in item['enums'] if v['invalid'] is not True]
        requirement = deepcopy(item['requirement'])
        field = {
            'path':path, 'metadata_path':item['path'], 'observation_id':item['observation_id'],
            'label':item['label'], 'entity':item['entity'], 'key':item['key'],
            'value_type':value_type, 'scope':item['scope'], 'available':True,
            'mapping_supported':bool(supported), 'mapping_limitation':reason,
            'codec':codec, 'type_status':'conversion_hint' if value_type else 'unknown',
            'required':requirement['hard_required'], 'requirement':requirement,
            'metadata_required':requirement['form_required'],
            'metadata_default':deepcopy(item['default_evidence']['value']),
            'default_evidence':deepcopy(item['default_evidence']),
            'reference_form':item['reference']['form_id'], 'enum_values':enums,
            'collection_paths':list(item['collection_paths']), 'ui':deepcopy(item['ui']),
            'source':'Kingdee.QueryBusinessInfo', 'metadata_discovered':True,
        }
        if codec == 'reference_identity' and supported:
            field.update(label=item['label']+' · '+role, reference_identity=identity,
                         type_status='codec_defined')
            linked.check_reference(field, identity)
        fields.append(field)
        if (item['projectable_identity'] and str(item['type_evidence']['element_type']) == '60523'
                and item['type_evidence']['storage_hint'] != 'binary'):
            fields.extend(linked.dimensions(item, field, _codec))
        if enums:
            enum_parameters.append({
                'path':path, 'entity':item['entity'], 'key':item['key'], 'label':item['label'],
                'scope':item['scope'], 'required':field['required'],
                'visible':item['ui']['new_visible'], 'locked':item['ui']['new_locked'],
                'editable':bool(supported), 'default':field['metadata_default'],
                'must_input':field['metadata_required'], 'values':enums,
                'source':'Kingdee.QueryBusinessInfo',
                'description':'枚举来自当前目标账套；填充传值，不传显示名称。',
            })
    fields.extend(link_fields(metadata, observed["entities"]))
    # Primary-key descriptors may live outside Fields. They are target evidence,
    # not guessed FID/FEntryID fields from a local per-object catalogue.
    identities = []
    properties = observed['form_properties']
    if properties.get('PkFieldName'):
        identities.append(('Model', properties['PkFieldName'], properties.get('PkFieldType'), []))
    for entity in observed['entities']:
        if entity['path'] and entity['primary_key']['key']:
            identities.append((entity['path'], entity['primary_key']['key'], entity['primary_key']['type'], entity['collection_paths']))
    existing = {f['path'].casefold(): f for f in fields if f['path']}
    for parent, key, type_name, collections in identities:
        # Use the same identifier rules as field normalization for all metadata
        # identities, including synthetic descriptors from the target PK slots.
        if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',key):
            continue
        path = parent + '.' + key
        if path.casefold() in existing:
            existing[path.casefold()]['primary_key_descriptor'] = True
            continue
        fields.append({'path':path,'metadata_path':path,'label':'目标内码 · '+key,
            'value_type':'integer' if 'int' in str(type_name).casefold() else None,
            'scope':'detail' if collections else 'header','available':True,
            'mapping_supported':True, 'mapping_limitation':'',
            'required':False,'requirement':{'level':'unknown','hard_required':False,'api_required':None},
            'metadata_required':None,'metadata_default':None,'collection_paths':list(collections),
            'source':'Kingdee.QueryBusinessInfo.PrimaryKey','codec':'scalar','enum_values':[],
            'metadata_discovered':True,'primary_key_descriptor':True})
        existing[path.casefold()] = fields[-1]
    # A PK can appear as an ordinary field, as a separate descriptor or both.
    # Keep it visible, but don't advertise an editable override for task IDs.
    if str(observed['form_id']).casefold() in {f.casefold() for f in OBSERVED_TASK_FORMS.values()}:
        for field in fields:
            if field.get('primary_key_descriptor'):
                field.update(mapping_supported=False,
                             mapping_limitation='目标主键由原单和来源内码定位，不可手工映射。')
    return {
        'operation_evidence': operation_evidence(observed),
        'fields':fields, 'additional_required':[], 'unavailable_fields':[], 'deprecated_fields':[],
        'collection_labels':{e['path']: e['label'] for e in observed['entities']
                             if e['path'] and e['path'].endswith('[]')},
        'metadata_field_count':observed['coverage']['raw_field_count'],
        'metadata_digest':observed['metadata_digest'], 'field_coverage':observed['coverage'],
        'enum_parameters':enum_parameters,
        'discovered_enum_fields':[{'path':p['path'],'label':p['label'],'count':len(p['values']),
                                  'editable':p['editable'],'visible':p['visible'],'locked':p['locked']} for p in enum_parameters],
        'mode':'target_observed_fields', 'field_authority':'target',
        'operation_schema_status':observed['operation_schema_status'],
        'warnings':['字段来源为当前目标元数据；表单必录、隐藏和锁定不等同于接口必填或可写权限。',
                    '引用按目标身份字段组装；仓位和辅助属性按已返回的维度填写。'],
    }


def group_parameter_hints(metadata):
    """Project GroupSave's documented input, not the parent form's properties.

    Vendor WebAPI V6.0 section 5.1.15 defines this protocol. Account-specific
    group identifiers still come from QueryBusinessInfo. This definition is not
    a closed whitelist for target extensions, nor a claim of live operation-schema
    discovery. Existing extra paths stay intact for target-side validation.
    """
    observed = normalize_business_info(metadata)
    group_fields = [f for f in observed['fields'] if f['raw'].get('GroupFieldTableName')
                    or str(f['reference'].get('form_id') or '').casefold() == 'bos_formgroup']
    if not group_fields:
        raise ValueError('当前账套未提供分组字段，请检查目标对象。')
    source = 'Kingdee.WebAPI.V6.0.section5.1.15'
    documentation = 'https://vip.kingdee.com/article/490771221039228672'
    # Protocol parameters are from the vendor operation specification, not
    # catalog.target_fields and not a projection of BD_MATERIAL's full form.
    definitions = (
        ('GroupFieldKey', '分组类别', 'text', False),
        ('FNumber', '分组编码', 'text', True),
        ('FName', '分组名称', 'text', True),
        ('FParentId', '父级分组', 'integer', False),
        ('FDescription', '分组说明', 'text', False),
    )
    fields = []
    for path, label, value_type, required in definitions:
        field = {'path':path, 'label':label, 'value_type':value_type, 'scope':'header',
                 'required':required, 'available':True, 'mapping_supported':True,
                 'source':source, 'type_status':'target_operation_defined',
                 'requirement':{'level':'interface_required' if required else 'optional',
                                'hard_required':required, 'api_required':required,
                                'form_required':None, 'source':source},
                 'collection_paths':[], 'metadata_default':None,
                 'default_evidence':{'api_omission_allowed':not required, 'operation_source':source}}
        if path == 'GroupFieldKey':
            field['requirement']['recommended'] = True
            field['default_evidence'].update(kind='target_rule', value=None,
                rule='target_default_group_or_first', description='不传时由金蝶选择默认分组')
            field['enum_values'] = [{'value':f['key'], 'label':f['label']} for f in group_fields]
            if len(group_fields) == 1:
                field['suggested_value'] = group_fields[0]['key']
        fields.append(field)
    return {'fields':fields, 'additional_required':[], 'unavailable_fields':[],
            'metadata_field_count':observed['coverage']['raw_field_count'],
            'metadata_digest':observed['metadata_digest'], 'field_coverage':observed['coverage'],
            'grouping_fields':[{'key':f['key'], 'label':f['label'], 'entity':f['entity'],
                               'source':'Kingdee.QueryBusinessInfo'} for f in group_fields],
            'enum_parameters':[{'path':'GroupFieldKey', 'label':'分组类别',
                                'values':[{'value':f['key'], 'label':f['label']} for f in group_fields],
                                'source':'Kingdee.QueryBusinessInfo', 'editable':True}],
            'mode':'documented_operation_parameters', 'field_authority':'target_operation_documentation',
            'operation_schema_status':'vendor_documented_with_live_group_binding',
            'operation':'GroupSave', 'operation_source':source, 'operation_documentation':documentation,
            'warnings':[]}
