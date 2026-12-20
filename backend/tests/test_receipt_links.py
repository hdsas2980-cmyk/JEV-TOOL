import pytest
from test_count_and_save_options import preview
from test_delivery_trigger_regression import task

from jev_workspace.core.integrations.configuration import ExpressionNode, FieldMapping
from jev_workspace.core.integrations.kingdee import entry_links as lk
from jev_workspace.core.integrations.preview import validate_target


def linked():
    config = task()
    config.target_type = "purchase_in_stock"
    for suffix, (_, kind) in lk.COLUMNS.items():
        node = (
            ExpressionNode("field", "MMPO." + suffix)
            if kind == "integer"
            else ExpressionNode("constant", suffix)
        )
        config.mappings.append(
            FieldMapping(
                lk.PREFIX + lk.ENTITY + "_" + suffix, node, kind, False, "detail"
            )
        )
    return config


def test_link_codec_requires_target_descriptor():
    meta = {
        "Id": "STK_InStock",
        "LinkSet": {
            "IsNeedLinkTable": True,
            "LinkEntitys": [{"ParentEntityKey": "FInStockEntry", "Key": lk.ENTITY}],
        },
    }
    entities = [{"path": lk.PARENT}]
    assert {f["path"] for f in lk.link_fields(meta, entities)} == lk.PATHS
    assert not list(lk.link_fields(meta, []))
    meta["LinkSet"]["IsNeedLinkTable"] = False
    assert not list(lk.link_fields(meta, entities))


def test_link_group_only_when_complete_and_for_receipts():
    config = linked()
    validate_target(config)
    config.target_type = "purchase_order"
    with pytest.raises(ValueError, match="上游关联"):
        validate_target(config)
    config.target_type = "purchase_in_stock"
    config.mappings.pop()
    with pytest.raises(ValueError, match="上游关联"):
        validate_target(config)


@pytest.mark.parametrize("bad", [None, 0, -1])
def test_optional_receipt_path_does_not_silently_drop_broken_links(bad):
    cfg = linked()
    row = {"MMPO.RecordID": 10, "MMPO.FSBillId": 20, "MMPO.FSId": bad}
    result = preview(cfg, [row])
    assert not result["documents"] and "来源分录内码" in result["errors"][0]
    row["MMPO.FSId"] = 32
    doc = preview(cfg, [row])["documents"][0]["data"]["Model"]
    assert doc["FInStockEntry"][0][lk.ENTITY] == [
        {
            lk.ENTITY + "_" + k: v
            for k, v in {
                "FSBillId": 20,
                "FSId": 32,
                "FRuleId": "FRuleId",
                "FSTableName": "FSTableName",
            }.items()
        }
    ]


def test_update_keeps_existing_link_and_never_appends_duplicate():
    existing = {"RuleId": "rule", "STableName": "lines", "SBillId": "11", "SId": "22"}
    current = {lk.ENTITY: [existing]}
    row = {lk.ENTITY: [{lk.ENTITY + "_F" + k: v for k, v in existing.items()}], "FRealQty": 35}
    lk.keep_existing_link(row, {lk.ENTITY: []}, 1)
    assert lk.ENTITY in row
    with pytest.raises(ValueError, match="来源分录内码"):
        lk.keep_existing_link(row, {lk.ENTITY: [{**existing, "SId": "33"}]}, 1)
    with pytest.raises(ValueError, match="唯一原关联"):
        lk.keep_existing_link(row, {lk.ENTITY: [existing, existing]}, 1)
    lk.keep_existing_link(row, current, 1)
    assert row == {"FRealQty": 35}


def test_return_link_metadata_and_reverse_binding():
    meta = {'Id': 'PUR_MRB', 'LinkSet': {'IsNeedLinkTable': True, 'LinkEntitys': [
        {'ParentEntityKey': 'FPURMRBENTRY', 'Key': lk.RETURN_ENTITY}]}}
    fields = list(lk.link_fields(meta, [{'path': lk.RETURN_PARENT}]))
    assert {f['path'] for f in fields} == lk.RETURN_PATHS
    assert not list(lk.link_fields(meta, [{'path': lk.PARENT}]))
    original = {'RuleId': 'STK_InStock-PUR_MRB', 'STableName': 'T_STK_INSTOCKENTRY', 'SBillId': 10, 'SId': 20}
    line = {}
    for field, value in original.items():
        lk.put_link(line, lk.RETURN_PREFIX + lk.RETURN_ENTITY + '_F' + field, value, 1)
    assert list(line) == [lk.RETURN_ENTITY]
    with pytest.raises(ValueError, match='来源分录内码'):
        lk.keep_existing_link(line, {lk.RETURN_ENTITY: [dict(original, SId=21)]}, 2, lk.RETURN_ENTITY)
    lk.keep_existing_link(line, {lk.RETURN_ENTITY: [original]}, 2, lk.RETURN_ENTITY)
    assert line == {}
    with pytest.raises(ValueError, match='SourceID'):
        lk.put_link(line, lk.RETURN_PREFIX + lk.RETURN_ENTITY + '_FSId', 0, 3)
    cfg = linked()
    cfg.target_type = 'purchase_return'
    with pytest.raises(ValueError, match='上游关联'):
        validate_target(cfg)
