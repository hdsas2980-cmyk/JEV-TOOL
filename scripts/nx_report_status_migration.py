"""Explicit user-approved NX source eligibility migration; never a runtime rewrite."""
from copy import deepcopy


def transform(task):
    """Change one root ReportStatus=1 gate to >=1, preserving every other rule."""
    result = deepcopy(task)
    if (result.get('editor_state') or {}).get('filter_dirty'):
        raise ValueError('Resolve unsaved filter text before migration')
    root = result['source_entities'][0]
    alias = root.get('alias') or root['name']
    field = alias + '.ReportStatus'
    # Only a standalone AND predicate is safe; never rewrite an OR branch.
    found = [node for node in result.get('filters', [])
             if node.get('kind') == 'comparison'
             and len(node.get('args', [])) == 2
             and node['args'][0] == {'kind': 'field', 'value': field}]
    if len(found) != 1:
        raise ValueError('Expected exactly one standalone root status predicate')
    node = found[0]
    if node['args'][1] != {'kind': 'constant', 'value': 1} or node.get('value') not in ('eq', '=', 'ge', '>='):
        raise ValueError('Unreviewed status predicate')
    node['value'] = 'ge'
    contract = result.setdefault('target_options', {}).setdefault('source_contract', {})
    contract.pop('required_report_status', None)
    contract['report_status'] = {'operator': 'ge', 'value': 1, 'saved': 1, 'audited': 2,
                               'confirmed_on': '2026-12-07'}
    editor = result.get('editor_state') or {}
    editor.pop('filter_text', None)
    editor.pop('filter_ast', None)
    return result
