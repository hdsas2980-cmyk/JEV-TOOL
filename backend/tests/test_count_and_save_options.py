"""Save-only options and NX stock-count result routing, without a live ERP."""
from datetime import datetime
import json

import pytest
from test_delivery_trigger_regression import task

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.preview import ReadPlan, identity_source, preview_rows
from jev_workspace.core.integrations.stock_count_tasks import count_result_drafts
from jev_workspace.core.services.kingdee import KingdeeService


def preview(cfg, rows, op=None, **kw):
    cols = tuple(rows[0])
    plan = ReadPlan('', cols, {k: k for k in cols}, 50)
    return preview_rows(cfg, plan, rows, operation=op, **kw)


@pytest.mark.parametrize('op', [None, 'insert', 'update', 'save', 'auto', 'delete', 'submit', 'audit', 'unaudit', 'withdraw'])
@pytest.mark.parametrize('enabled', [False, True])
def test_only_save_includes_boolean_option(op, enabled):
    cfg = task()
    cfg.target_options['action_options'] = {'verify_base_data': enabled, 'IsAutoSubmitAndAudit': True}
    saving = op in (None, 'insert', 'update', 'save', 'auto')
    result = preview(cfg if saving else identity_source(cfg), [{'MMPO.RecordID': 1, 'MMPO.kdCode': 7}], op)
    data = result['documents'][0]['data']
    assert data == ({'Model': {'FBillNo': 'x'}, 'ValidateFlag': True, 'NumberSearch': True, 'IsVerifyBaseDataField': enabled} if saving else {})


def test_group_and_legacy_do_not_change_wire_protocol():
    cfg = task()
    rows = [{'MMPO.RecordID': 1}]
    assert 'IsVerifyBaseDataField' not in preview(cfg, rows)['documents'][0]['data']
    cfg.target_options['action_options'] = {'verify_base_data': 'false'}
    with pytest.raises(ValueError, match='校验基础资料'):
        cfg.validate()
    cfg.target_type, cfg.target_actions = 'material_group', ['Save']
    cfg.target_options['action_options']['verify_base_data'] = True
    assert 'IsVerifyBaseDataField' not in preview(cfg, rows)['documents'][0]['data']


def test_draft_switch_only_changes_published_behavior_on_publish():
    repo = KingdeeService.in_memory().configurations
    cfg = task()
    repo.save(cfg.to_dict())
    draft = repo.get_draft(cfg.id)
    draft['target_options']['action_options'] = {'verify_base_data': True, 'delete_missing_entries': True}
    saved = repo.save_draft(draft)
    assert 'action_options' not in repo.get(cfg.id)['target_options']
    assert saved['version'] == cfg.version
    repo.publish(cfg.id, expected_version=saved['version'], expected_revision=saved['revision'])
    assert repo.get(cfg.id)['target_options']['action_options']['verify_base_data'] is True
    assert repo.get(cfg.id)['target_options']['action_options']['delete_missing_entries'] is True


def test_count_drafts_split_rows_and_keep_separate_document_ids():
    tasks = count_result_drafts(source_id='src', database='YP', target_profile_id='target', account_id='acct',
                                organization='100', template_id=189)
    repo = KingdeeService.in_memory().configurations
    rows = []
    for i, (book, actual) in enumerate([(9, 10), (315, 300), (8, 0), (9, 9), (4, 8), (4, 8), (4, 8)]):
        rows.append({'IO.RecordID': 1, 'IO.RTID': 181 if i == 4 else 189, 'IO.ReportStatus': 0 if i == 5 else 2,
                     'IO.toNo': 'PD1', 'IO.cDate': datetime(2026, 12, 14), 'IO.dStatus': '归档' if i == 6 else '',
                     'IO.kdCode': 11, 'IO.kdCode2': 12, 'IOD.IOID': i + 1, 'IOD.invQty': book, 'IOD.planQty': actual,
                     'IOD.mID': 'M', 'IOD.whID': 'W', 'UNITTABLE.UnitID': 'EA', 'UNITTABLE.BaseID': 'EA',
                     'IOD.kdEntryID': 101 + i})
    for cfg in tasks:
        draft = repo.save_draft(cfg.to_dict(), create=True)
        assert not draft['enabled'] and draft['published_version'] is None and repo.get(cfg.id) is None
        c = IntegrationConfig.from_dict(draft)
        gain = c.target_type == 'stock_gain'
        assert c.target_actions == ['Save'] and c.execution_mode == 'manual'
        # Only the external value directory is replaced in this offline test.
        from jev_workspace.core.integrations.configuration import ExpressionNode, FieldMapping
        mappings = []
        for m in c.mappings:
            e = m.expression
            if e.kind == 'target_parameter' and e.value.startswith('target.'):
                value = '100' if 'organization:' in e.value else json.loads(e.value.split(':', 1)[1])[1]
                e = ExpressionNode('constant', value)
            mappings.append(FieldMapping(m.target, e, m.target_type, m.required, m.scope))
        c.mappings = mappings
        doc = preview(c, rows, 'auto', organizations=[{'number':'100'}])['documents'][0]
        assert doc['identity']['fid'] == (11 if gain else 12)
        assert doc['identity']['entries'] == ([101] if gain else [102, 103])
        assert doc['data']['IsVerifyBaseDataField'] is True
        model = doc['data']['Model']
        assert model['FBillNo'] == ('PD1-PY' if gain else 'PD1-PK')
        qty = 'FGainQty' if gain else 'FLossQty'
        assert [entry[qty] for entry in model['FBillEntry']] == ([1] if gain else [15, 8])
        assert not preview(c, rows[3:], organizations=[{'number':'100'}])['documents']
        for action in ('submit', 'delete'):
            identity = preview(identity_source(c), rows, action, organizations=[{'number':'100'}])['documents'][0]
            assert identity['identity']['fid'] == doc['identity']['fid'] and identity['data'] == {}

@pytest.mark.parametrize('value', ['false', 'true', 1, None])
def test_delete_option_must_be_explicit_boolean(value):
    cfg = task()
    cfg.target_options['action_options'] = {'delete_missing_entries': value}
    with pytest.raises(ValueError, match='删除未传入的分录'):
        cfg.validate()


@pytest.mark.parametrize('model', [{}, {'FRows': []}, {'FOther': [{}]}])
def test_delete_option_never_clears_absent_collection(model):
    from jev_workspace.core.integrations.kingdee.save_policy import apply_save_options
    data = {'Model': model}
    apply_save_options(data, {'delete_missing_entries': True}, updating=True, entry_path='Model.FRows')
    assert data['IsDeleteEntry'] is False


def test_purchase_receipt_exposes_source_detail_keys_not_push_actions():
    from jev_workspace.core.integrations.kingdee.catalog import target_action_chains, target_field_paths
    from jev_workspace.core.integrations.kingdee.client import KingdeeClient
    fields = set(target_field_paths('kingdee', 'purchase_in_stock'))
    assert {'Model.FInStockEntry[].'+k for k in ('FPOOrderNo','FPOORDERENTRYID','FSRCBILLTYPEID','FSRCBillNo','FSRCRowId')} <= fields
    assert target_action_chains('kingdee', 'purchase_in_stock') == (('Save',), ('Save','Submit'), ('Save','Submit','Audit'))
    assert not hasattr(KingdeeClient, 'push')
