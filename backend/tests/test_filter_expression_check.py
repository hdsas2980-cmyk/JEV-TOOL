import pytest

from jev_workspace.core.integrations.expression import ExpressionSyntaxError
from jev_workspace.management import ExpressionRequest, expression_parse

FIELDS = {"MMPO.tmp": "nvarchar", "MMPO.ReportStatus": "int", "MMPO.RecordID": "int", "MMPOD.RecordID": "int"}


def check(expression, fields=FIELDS, variables=None):
    return expression_parse(ExpressionRequest(
        expression=expression, filter_context={"source_fields": fields, "shared_variables": variables or {}},
    ))


def test_screenshot_is_a_literal_not_a_field_and_warns_without_changing_the_ast():
    text = "MMPO.tmp = '[MMPOD.RecordID]采购订单' 并且 MMPO.ReportStatus >= 1"
    prior = expression_parse(ExpressionRequest(expression=text))
    current = check(text)
    assert prior["node"] == current["node"]
    assert "check" not in prior
    assert current["check"]["status"] == "warning"
    assert "引号内的 [MMPOD.RecordID] 会按文本处理" in current["check"]["message"]
    assert current["node"]["args"][0]["args"][1] == {"kind": "constant", "value": "[MMPOD.RecordID]采购订单"}


@pytest.mark.parametrize(("expression", "near"), [
    ("MMPO.Missing = '采购订单'", "MMPO.Missing"),
    ("RecordID > 0", "多个来源表"),
    ("MMPO.ReportStatus + 1", "必须返回真或假"),
    ("MMPO.ReportStatus = '1'", "比较双方类型必须一致"),
    ("MMPO.ReportStatus 并且 真", "MMPO.ReportStatus"),
    ("任务.未知 = 1", "任务.未知"),
])
def test_reports_configuration_errors(expression, near):
    result = check(expression)["check"]
    assert result["status"] == "error"
    assert near in result["message"]


def test_filter_check_accepts_nx_conditions_and_unique_unqualified_fields():
    assert check("MMPO.tmp = '采购订单' 并且 ReportStatus >= 1")["check"]["status"] == "valid"
    assert check("MMPO.ReportStatus >= 任务.状态", variables={"任务.状态": "number"})["check"]["status"] == "valid"


def test_missing_catalog_is_not_reported_as_a_pass_or_as_field_not_found():
    assert check("MMPO.ReportStatus >= 1", None)["check"]["status"] == "warning"
    assert check("MMPO.ReportStatus >= 1", {})["check"]["status"] == "error"
    assert check("1", None)["check"]["status"] == "error"


def test_syntax_error_is_unchanged():
    with pytest.raises(ExpressionSyntaxError, match="第"):
        check("MMPO.ReportStatus >=")
