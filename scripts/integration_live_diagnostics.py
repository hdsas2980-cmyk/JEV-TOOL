"""Read-only, target-metadata-driven acceptance helpers for real regression.

Never infer a unit role from equal values; never turn an unverified field into a pass.
"""
from __future__ import annotations

from collections import Counter

from jev_workspace.core.integrations.master_comparison import (
    _lookup,
    compare_saved_group,
    compare_saved_model,
)
from jev_workspace.core.kingdee.source_reader import identifier

__all__ = ["classify_target_errors", "compare_saved_group", "compare_saved_model", "inspect_references",
           "recorded_diagnostics", "source_filter_diagnostics"]


def source_filter_diagnostics(reader, source, config, metadata):
    """Observe root filter value distributions; do NOT relax executable filters."""
    root = config.source_entities[0]
    alias = root.alias or root.name
    fields = []
    for node in config.filters:
        if (node.kind == 'comparison' and str(node.value) in {'=', '==', 'eq'}
                and len(node.args) == 2 and node.args[0].kind == 'field'
                and node.args[1].kind == 'constant'):
            parts = str(node.args[0].value).split('.')
            if len(parts) == 2 and parts[0] == alias and parts[1] not in fields:
                fields.append(parts[1])
    if not fields:
        return {'status': 'no_simple_root_predicates', 'execution_filters_changed': False}
    selected = ','.join(identifier(f) for f in fields)
    sql = (f'SELECT TOP 101 {selected}, COUNT(*) AS observed_count FROM '
           f'{identifier(root.schema)}.{identifier(root.name)} GROUP BY {selected} ORDER BY {selected}')
    with reader.connection(source) as connection, connection.cursor() as cursor:
        cursor.execute(sql)
        rows = cursor.fetchall()
    return {'status': 'observed', 'fields': fields, 'groups': rows[:100],
            'truncated': len(rows) > 100, 'execution_filters_changed': False}


def classify_target_errors(response):
    """Explain target validation errors, never infer retry safety from text."""
    result = response.get('Result', response) if isinstance(response, dict) else {}
    status = result.get('ResponseStatus', {}) if isinstance(result, dict) else {}
    errors = status.get('Errors', []) if isinstance(status, dict) else []
    rows = []
    for error in errors if isinstance(errors, list) else []:
        if not isinstance(error, dict):
            continue
        text = str(error.get('Message', ''))
        category = 'target_validation'
        if '关账' in text:
            category = 'accounting_period_closed'
        elif '结案' in text or '已关闭' in text:
            category = 'document_closed'
        elif '库存' in text and any(x in text for x in ('不足', '负库存', '不允许负')):
            category = 'stock_constraint'
        elif any(x in text for x in ('不存在', '找不到', '未审核', '被禁用')):
            category = 'reference_or_status'
        elif any(x in text for x in ('必录', '必填', '不能为空')):
            category = 'required_value'
        rows.append({'field': error.get('FieldName'), 'row': error.get('DIndex'),
                     'category': category, 'message': text,
                     'severity': 'warning' if status.get('IsSuccess') is True else 'error'})
    return {'operation_success': status.get('IsSuccess'), 'errors': rows, 'categories': dict(Counter(r['category'] for r in rows)),
            'retry_authorized': False}


def inspect_references(inspector, metadata, payload):
    """Read exact target codes before Save; never replace a source code by a name."""
    entries = metadata.get('Entrys', [])
    all_fields = {e['Key'].casefold(): {f['Key'].casefold(): f for f in e.get('Fields', [])} for e in entries}
    heads = [e for e in entries if e.get('EntityType') == 'HeadEntity']
    if len(heads) != 1:
        return {'status': 'unverified', 'references': []}
    entity_map = {e['Key'].casefold(): e for e in entries}
    references = []
    def visit(value, entity, path):
        if isinstance(value, list):
            for index, child in enumerate(value): visit(child, entity, path + '[' + str(index) + ']')
            return
        if not isinstance(value, dict): return
        for key, child in value.items():
            if key.casefold() in entity_map:
                visit(child, entity_map[key.casefold()], path + '.' + key)
                continue
            field = all_fields[entity['Key'].casefold()].get(key.casefold(), {})
            if isinstance(child, dict) and set(child) == {'FNumber'}:
                form = field.get('LookUpObjectFormId')
                if field.get('ElementType') == 16:
                    # Dynamic references use their target-declared type controller,
                    # NOT the BOS_ItemClass design-time placeholder.
                    try:
                        form = _lookup(value, field['ControlFieldKey'])
                        if not isinstance(form, str): form = None
                    except (ValueError, KeyError):
                        form = None
                reference = {'path': path + '.' + key + '.FNumber',
                             'form': form, 'code': child['FNumber']}
                if form == 'BOS_FORMGROUP' and field.get('ElementType') == 33:
                    reference.update(group_owner=metadata.get('Id'), group_field=field.get('Key'))
                references.append(reference)
    visit(payload.get('Model'), heads[0], 'Model')
    cache = {}
    for ref in references:
        form, code = ref['form'], ref['code']
        ck = (form, str(code), ref.get('group_owner'), ref.get('group_field'))
        if ck not in cache:
            try:
                if (not form or not isinstance(code, str) or not code.strip() or len(code) > 128
                        or any(ord(c) < 32 for c in code)):
                    raise ValueError('Reference form or code unavailable')
                from jev_workspace.core.integrations.kingdee.inspection import (
                    _identifier,
                )
                _identifier(form)
                if form == 'BOS_FORMGROUP':
                    owner, group_field = ref.get('group_owner'), ref.get('group_field')
                    if not owner or not group_field:
                        raise ValueError('Group reference requires target-declared owner and field')
                    groups = inspector.group_records(owner, group_field)
                    values = [{str(k).casefold(): v for k, v in row.items()} for row in groups
                              if next((v for k, v in row.items() if k.casefold() == 'fnumber'), None) == code]
                    status = 'not_found' if not values else 'ambiguous' if len(values) != 1 else 'resolved'
                    cache[ck] = {'status': status, 'matches': values, 'query_method': 'QueryGroupInfo'}
                    ref.update(cache[ck])
                    continue
                meta = inspector.business_info(form)
                fields = {f['Key'].casefold(): f for e in meta['Entrys'] for f in e['Fields']}
                if 'fnumber' not in fields: raise ValueError('No number metadata')
                selected = [fields[k]['Key'] for k in ['fnumber', 'fname', 'fdocumentstatus', 'fforbidstatus'] if k in fields]
                for field in selected: _identifier(field)
                found = inspector._request('ExecuteBillQuery', {
                    'FormId': form, 'FieldKeys': ','.join(selected),
                    'FilterString': fields['fnumber']['Key'] + " = '" + code.replace("'", "''") + "'",
                    'OrderString': '', 'TopRowCount': 3, 'StartRow': 0, 'Limit': 3,
                })
                if not isinstance(found, list) or any(not isinstance(r, list) or len(r) != len(selected) for r in found):
                    raise ValueError('Invalid reference query response')
                values = [{k.casefold(): v for k, v in zip(selected, row, strict=True)} for row in found]
                if not values: status = 'not_found'
                elif len(values) != 1: status = 'ambiguous'
                elif values[0].get('fnumber') != code: status = 'unverified'
                elif values[0].get('fdocumentstatus', 'C') != 'C' or values[0].get('fforbidstatus', 'A') != 'A': status = 'inactive'
                else: status = 'resolved'
                cache[ck] = {'status': status, 'matches': values}
            except Exception as error:  # noqa: BLE001 - preserve unknown query results, never treat as absence
                cache[ck] = {'status': 'unverified', 'error_type': type(error).__name__}
        ref.update(cache[ck])
        # BD_UNIT's conversion subhead refers to the unit being created by the
        # same Save. Only this exact self-reference may be deferred; the base
        # unit and group MUST already resolve. Real Save/readback still decides.
        if (metadata.get('Id') == 'BD_UNIT' and form == 'BD_UNIT'
                and ref['path'] == 'Model.SubHeadEntity.FCurrentUnitId.FNumber'
                and code == payload.get('Model', {}).get('FNumber')
                and ref['status'] == 'not_found'):
            ref.update(status='deferred_self_create', verification='requires_Save_and_View')
    bad = any(r['status'] in {'not_found', 'inactive', 'ambiguous'} for r in references)
    unknown = any(r['status'] == 'unverified' for r in references)
    # A scalar-only master (e.g. unit group or warehouse) may genuinely have
    # no references. Do not confuse that with missing/unsupported metadata.
    model = payload.get('Model')
    head_fields = all_fields[heads[0]['Key'].casefold()]
    no_references_required = bool(model) and isinstance(model, dict) and all(
        key.casefold() in head_fields
        and not isinstance(value, (dict, list))
        and not head_fields[key.casefold()].get('LookUpObjectFormId')
        for key, value in model.items()
    )
    status = ('blocked' if bad else 'unverified' if unknown else
              'verified' if references or no_references_required else 'unverified')
    return {'status': status, 'references': references, 'changed_values': False,
            'no_references_required': bool(no_references_required and not references)}


def recorded_diagnostics(stored):
    """Retain warnings on idempotent hits; no new HTTP call is needed."""
    response = stored.get('response', {})
    if not isinstance(response, dict): return []
    return [{'operation': name, **classify_target_errors(value)} for name, value in response.items()
            if name in {'save', 'submit', 'audit', 'push'} and isinstance(value, dict)]
