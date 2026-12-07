"""Read-only, target-metadata-driven acceptance helpers for real regression.

Never infer a unit role from equal values; never turn an unverified field into a pass.
"""
from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal, InvalidOperation

from jev_workspace.core.kingdee.source_reader import identifier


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


def _lookup(obj, name):
    if not isinstance(obj, dict):
        raise ValueError('Expected object')  # noqa: TRY004 - malformed target evidence stays unverified
    keys = [k for k in obj if k.casefold() == name.casefold()]
    if len(keys) != 1:
        raise ValueError('Missing or ambiguous property: ' + name)
    return obj[keys[0]]


def _reference_number(value):
    if not isinstance(value, dict):
        raise ValueError('Reference did not return an object')  # noqa: TRY004 - evidence validation
    keys = [k for k in value if k.casefold() in {'number', 'fnumber'}]
    if len(keys) != 1:
        raise ValueError('Reference number missing or ambiguous')
    return value[keys[0]]


def _canonical(value):
    if value is None:
        return ('null', '')
    if isinstance(value, bool):
        return ('bool', str(value))
    if isinstance(value, (int, float, Decimal)):
        number = Decimal(str(value))
        if not number.is_finite():
            raise ValueError('Nonfinite number')
        return ('number', str(number.normalize()))
    if isinstance(value, str):
        return ('text', value)
    raise ValueError('Complex value requires explicit acceptance rule')


def _normalize_actual(expected, actual):
    if isinstance(expected, bool):
        return actual
    if isinstance(expected, (int, float, Decimal)) and isinstance(actual, str):
        try:
            return Decimal(actual)
        except InvalidOperation:
            return actual
    # Date-only source intentionally has no time. Do not truncate datetime expectations.
    if (isinstance(expected, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', expected)
            and isinstance(actual, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}[T ]00:00:00(?:\.0+)?', actual)):
        return actual[:10]
    return actual


def compare_saved_model(metadata, payload, target_model, *, locale=None):
    """Compare submitted fields via live EntryName/PropertyName, including row identity.

    Compare detail row multisets (all submitted fields together), not independent
    column sets: swapped units/quantities between materials MUST fail. Defaults
    omitted from the request are not claimed verified. Unsupported fields block
    complete acceptance but do not invent a business mismatch.
    """
    entries = metadata.get('Entrys', [])
    heads = [e for e in entries if e.get('EntityType') == 'HeadEntity']
    if len(heads) != 1 or not isinstance(payload.get('Model'), dict):
        return {'status': 'unverified', 'checks': [], 'unsupported': ['head/model missing']}
    checks, unsupported, normalizations = [], [], []
    head = heads[0]
    entry_map = {e['Key'].casefold(): e for e in entries if isinstance(e.get('Key'), str)}
    if len(entry_map) != len(entries):
        return {'status': 'unverified', 'checks': [], 'unsupported': ['ambiguous entity metadata']}

    def row_signature(entity, sent, actual):
        fs = entity.get('Fields', [])
        fields = {f['Key'].casefold(): f for f in fs}
        if len(fields) != len(fs):
            raise ValueError('Ambiguous field metadata')
        before, after = [], []
        for key, value in sorted(sent.items()):
            field = fields.get(key.casefold())
            if not field or not field.get('PropertyName'):
                raise ValueError('No target property metadata: ' + key)
            observed = _lookup(actual, field['PropertyName'])
            if (isinstance(value, str) or value is None) and field.get('ElementType') == 36 and isinstance(observed, list):
                localized = [x for x in observed if isinstance(x, dict) and x.get('Key') == locale]
                if locale is None or len(localized) != 1 or not isinstance(localized[0].get('Value'), str):
                    raise ValueError('Localized text requires a unique configured language')
                observed = localized[0]['Value']
            if isinstance(value, dict):
                if set(value) != {'FNumber'} or not field.get('LookUpObjectFormId'):
                    raise ValueError('Unsupported structured field: ' + key)
                value, observed = value['FNumber'], _reference_number(observed)
            # The bound target returns nullable text as a blank/one-space value.
            # Restrict this to null requests and target-declared nvarchar text;
            # never equate numeric zero, references or nonblank defaults to null.
            if (value is None and field.get('FieldType') == 231
                    and field.get('ElementType') in (1, 6, 36)
                    and isinstance(observed, str) and observed in ('', ' ')):
                normalizations.append({'entity': entity['Key'], 'field': key,
                                       'rule': 'null_text_to_target_blank', 'observed': observed})
                observed = None
            before.append((key, _canonical(value)))
            after.append((key, _canonical(_normalize_actual(value, observed))))
        return tuple(before), tuple(after)

    model = payload['Model']
    header = {k: v for k, v in model.items() if k.casefold() not in entry_map or entry_map[k.casefold()] is head}
    for key, value in header.items():
        try:
            expected, actual = row_signature(head, {key: value}, target_model)
            checks.append({'path': 'Model.' + key, 'expected': expected, 'actual': actual, 'passed': expected == actual})
        except ValueError as error:
            unsupported.append({'path': 'Model.' + key, 'reason': str(error)})
    for key, value in model.items():
        entity = entry_map.get(key.casefold())
        if entity is None or entity is head:
            continue
        path = 'Model.' + key
        try:
            returned = _lookup(target_model, entity['EntryName'])
            sent_rows = value if isinstance(value, list) else [value]
            actual_rows = returned if isinstance(returned, list) else [returned]
            if not sent_rows or any(not isinstance(x, dict) for x in sent_rows + actual_rows):
                raise ValueError('Empty or malformed entity')
            # A heterogeneous list needs explicit per-row identity rules; do not guess.
            if any(set(row) != set(sent_rows[0]) for row in sent_rows):
                raise ValueError('Heterogeneous rows need explicit identity')
            expected = []
            for row in sent_rows:
                signature = []
                for field, val in sorted(row.items()):
                    signature.append((field, _canonical(val['FNumber'] if isinstance(val, dict) and set(val) == {'FNumber'} else val)))
                expected.append(tuple(signature))
            actual = [row_signature(entity, sent_rows[0], row)[1] for row in actual_rows]
            checks.append({'path': path, 'expected_rows': len(sent_rows), 'actual_rows': len(actual_rows),
                           'fields_per_row': len(sent_rows[0]), 'passed': Counter(expected) == Counter(actual),
                           'expected': expected, 'actual': actual})
        except (ValueError, KeyError) as error:
            unsupported.append({'path': path, 'reason': str(error)})
    status = 'mismatch' if any(not c['passed'] for c in checks) else 'unverified' if unsupported or not checks else 'verified'
    return {'status': status, 'checks': checks, 'unsupported': unsupported,
            'normalizations': normalizations, 'scope': 'submitted_fields_only_not_omitted_defaults'}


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


def compare_saved_group(payload, model, *, queried_group_field):
    """GroupSave is an operation contract, not a BD_MATERIAL Model payload.

    Caller must query the bound owner and GroupFieldKey, then select one FID.
    Never accept invented group fields or treat a missing property as a default.
    """
    allowed = {'FNumber', 'FName', 'FDescription', 'FParentId'}
    checks, unsupported, normalizations = [], [], []
    if (not isinstance(payload, dict) or not isinstance(model, dict)
            or not queried_group_field or payload.get('GroupFieldKey') != queried_group_field
            or not {'FNumber', 'FName'}.issubset(payload)):
        return {'status':'unverified','checks':[], 'unsupported':['group query binding missing']}
    for key, value in payload.items():
        if key == 'GroupFieldKey': continue
        if key not in allowed:
            unsupported.append(key);continue
        try:
            actual = _lookup(model, key)
            if key == 'FDescription' and value is None and actual in ('', ' '):
                normalizations.append({'field':key,'rule':'group_null_description_to_observed_blank','actual':actual})
                actual = None
            actual = _normalize_actual(value, actual)
            checks.append({'field':key,'expected':value,'actual':actual,'matches':_canonical(value)==_canonical(actual)})
        except ValueError as error:
            unsupported.append(str(error))
    return {'status':'unverified' if unsupported else 'verified' if checks and all(c['matches'] for c in checks) else 'mismatch',
            'checks':checks,'unsupported':unsupported,'normalizations':normalizations,
            'scope':'submitted_group_fields_from_bound_QueryGroupInfo'}
