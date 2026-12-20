from types import SimpleNamespace

import pytest

from jev_workspace.core.integrations.configuration import ExpressionNode
from jev_workspace.core.integrations.evaluation import evaluate
from jev_workspace.core.integrations.expression import format_expression, parse_expression, resolve_type
from jev_workspace.core.integrations.target_parameters import parameter_values_for_preview, resolve_target_parameter


def config(org=""):
    return SimpleNamespace(target_profile_id="target-a", target_account="100", target_options={
        "business_parameters": {"target": {"organization_code": org}}
    })


def catalog(values):
    return {"profile_id": "target-a", "account_id": "100", "source": "Kingdee.QueryBusinessInfo",
            "enum_parameters": [{"path": "Model.FStatus", "values": values}], "reference_parameters": []}


def test_reference_and_same_text_literal_are_distinct_and_round_trip():
    reference = parse_expression("目标参数('target.enum:[\"Model.FStatus\",\"Active\"]')")
    literal = parse_expression("'Active'")
    assert reference.kind == "target_parameter"
    assert reference.value == 'target.enum:["Model.FStatus","Active"]'
    assert literal.kind == "constant"
    assert parse_expression(format_expression(reference)) == reference


def test_reference_resolves_from_current_bound_catalog():
    cfg = config()
    metadata = catalog([{"value": "B", "label": "Active"}, {"value": "C", "label": "Closed"}])
    key = 'target.enum:["Model.FStatus","Active"]'
    assert resolve_target_parameter(key, cfg, metadata) == "B"
    metadata["enum_parameters"][0]["values"][0]["value"] = "1"
    assert resolve_target_parameter(key, cfg, metadata) == "1"


def test_reference_fails_for_missing_ambiguous_or_stale_binding():
    cfg = config()
    key = 'target.enum:["Model.FStatus","Active"]'
    with pytest.raises(ValueError, match="缺失或不唯一"):
        resolve_target_parameter(key, cfg, catalog([]))
    with pytest.raises(ValueError, match="缺失或不唯一"):
        resolve_target_parameter(key, cfg, catalog([{"value": "1", "label": "Active"}, {"value": "2", "label": "Active"}]))
    stale = catalog([{"value": "B", "label": "Active"}]); stale["account_id"] = "200"
    with pytest.raises(ValueError, match="不一致"):
        resolve_target_parameter(key, cfg, stale)


def test_organization_reference_tracks_selected_task_parameter_and_rejects_blank():
    cfg = config("200")
    values = parameter_values_for_preview(cfg, None, [{"number": "200", "name": "Org"}])
    ref = ExpressionNode("target_parameter", "target.organization:selected")
    assert evaluate(ref, {}, values) == "200"
    cfg.target_options["business_parameters"]["target"]["organization_code"] = ""
    with pytest.raises(ValueError, match="尚未从当前账套目录选择"):
        resolve_target_parameter("target.organization:selected", cfg, None, [{"number": "200"}])


def test_same_value_manual_constant_never_changes_with_parameter_context():
    node = ExpressionNode("constant", "100")
    values = parameter_values_for_preview(config("200"), None, [{"number": "200"}])
    assert evaluate(node, {}, values) == "100"
    assert node.kind == "constant"


def test_reference_mapping_type_is_text():
    node = parse_expression("目标参数('jev:kingdee.stock_status_code')")
    assert resolve_type(node, {}, {}) == "text"


def test_organization_code_reference_requires_current_account_directory_membership():
    cfg = config()
    key = "target.organization:number:100"
    values = parameter_values_for_preview(cfg, None, [{"number": "100", "name": "Org A"}])
    assert evaluate(ExpressionNode("target_parameter", key), {}, values) == "100"
    values = parameter_values_for_preview(cfg, None, [{"number": "200", "name": "Org B"}])
    with pytest.raises(ValueError, match="无法解析参数引用"):
        evaluate(ExpressionNode("target_parameter", key), {}, values)


def test_bill_type_reference_tracks_the_live_form_directory():
    cfg = config()
    cfg.target_options["route_review"] = {"form_id": "PUR_PurchaseOrder"}
    metadata = catalog([])
    metadata.update(form_id="PUR_PurchaseOrder", bill_types=[{"value":"CGDD01_SYS","label":"标准采购订单"}])
    values = parameter_values_for_preview(cfg, metadata)
    identity = 'target.bill_type:["PUR_PurchaseOrder","标准采购订单"]'
    assert evaluate(ExpressionNode("target_parameter", identity), {}, values) == "CGDD01_SYS"
    wrong_form = dict(metadata, form_id="PUR_PurchaseReturn")
    with pytest.raises(ValueError, match="不一致"):
        parameter_values_for_preview(cfg, wrong_form)


def test_bill_type_reference_rejects_stale_target_binding_and_blank_code():
    cfg = config()
    metadata = catalog([])
    metadata.update(form_id="PUR_PurchaseOrder", bill_types=[{"value": "CGDD01_SYS", "label": "标准采购订单"}])
    identity = 'target.bill_type:["PUR_PurchaseOrder","标准采购订单"]'
    stale = dict(metadata, account_id="200")
    with pytest.raises(ValueError, match="不一致"):
        resolve_target_parameter(identity, cfg, stale)
    blank_code = dict(metadata, bill_types=[{"value": "", "label": "标准采购订单"}])
    with pytest.raises(ValueError, match="没有可提交编码"):
        resolve_target_parameter(identity, cfg, blank_code)


def test_default_org_follows_directory_never_guesses_or_reuses_previous_account():
    key = 'target.organization:default'
    orgs = [{'number': '100'}, {'number': '300'}]
    for org in orgs:
        assert resolve_target_parameter(key, config(), None, [org]) == org['number']
        values = parameter_values_for_preview(config(), None, [org])
        assert evaluate(ExpressionNode('target_parameter', key), {}, values) == org['number']
    assert resolve_target_parameter(key, config('300'), None, orgs) == '300'
    for directory in (None, [], orgs):
        with pytest.raises(ValueError, match='默认组织'):
            resolve_target_parameter(key, config(), None, directory)
    with pytest.raises(ValueError, match='缺失或不唯一'):
        resolve_target_parameter(key, config('200'), None, orgs)
