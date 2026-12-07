"""NX spelling compatibility does not switch the persisted JEV evaluator."""
import pytest

from jev_workspace.core.integrations.evaluation import evaluate
from jev_workspace.core.integrations.expression import parse_expression, resolve_type
from jev_workspace.core.integrations.expression_assistance import analyze_expression


@pytest.mark.parametrize("text,expected", [
    ("IF(1=1,7,1/0)", 7),
    ("if(1=0,7,9)", 9),
    ("1=1 and 2=2 Or 3=4", True),
    ("TRUE", True), ("FALSE", False), ("NULL", None),
    ("[WMMG.kdCode2] + 1", 10),
])
def test_safe_spellings(text, expected):
    assert evaluate(parse_expression(text), {"WMMG.kdCode2": 9}, {}) == expected

@pytest.mark.parametrize("text", ["[WMMG.code*]", "[a+b]", "set x=1", "UNKNOWN(1)"])
def test_host_or_program_syntax_is_not_silently_translated(text):
    with pytest.raises(ValueError):
        parse_expression(text)

def test_bracket_field_still_requires_binding():
    with pytest.raises(ValueError, match="字段"):
        resolve_type(parse_expression("[Missing.code]"), {})

def test_no_implicit_numeric_or_null_coercion():
    for text in ["'1'+2", "NULL+1"]:
        with pytest.raises(ValueError, match="数字"):
            parse_expression(text)

def test_legacy_field_ast_is_not_reparsed_as_new_keyword():
    from jev_workspace.core.integrations.configuration import ExpressionNode
    node = ExpressionNode.from_dict({"kind": "field", "value": "NULL"})
    assert evaluate(node, {"NULL": 5}, {}) == 5

def test_highlighting_uses_same_aliases_as_parser():
    result = analyze_expression("if([s.code]=NULL,1,2)", fields={"s.code":"text"})
    assert result.status != "error"
    assert any(h.kind == "function" for h in result.highlights)
    assert any(h.kind == "keyword" for h in result.highlights)


def test_keyword_field_format_roundtrip():
    from jev_workspace.core.integrations.configuration import ExpressionNode
    from jev_workspace.core.integrations.expression import format_expression
    for name in ("NULL", "TRUE", "当前日期", "任务.code"):
        node = ExpressionNode("field", name)
        assert parse_expression(format_expression(node)) == node


def test_editor_spelling_survives_publish_and_discard_without_runtime_effect(admin, config):
    from copy import deepcopy
    repo = admin.app.state.kingdee_service.configurations
    editor = {"step":"filters", "filter_dirty": False, "filter_text":" [s.code] = NULL ",
              "filter_ast":"display-only", "mapping_texts":[{"target":"Model.Code", "ast":"display-only", "text":"IF(TRUE,1,2)"}]}
    draft = repo.save_draft(dict(config, editor_state=editor), create=True)
    published = repo.publish(config["id"], expected_version=draft["version"], expected_revision=draft["revision"])
    assert published["editor_state"] == editor
    runtime = deepcopy(repo.get(config["id"]))
    assert "editor_state" not in runtime
    changed = repo.save_draft(dict(published, remark="temporary", editor_state=dict(editor, filter_text="other")))
    restored = repo.discard_draft(config["id"], expected_version=changed["version"], expected_revision=changed["revision"])
    assert restored["editor_state"] == editor
    assert repo.get(config["id"]) == runtime

@pytest.mark.parametrize("text", ["a-(b-c)", "a/(b*c)", "(a=b)=(b=c)", "a>b 或者 b=c 并且 c=2", "IF(a>b,a,b)"])
def test_formatter_preserves_evaluation(text):
    from jev_workspace.core.integrations.expression import format_expression
    before = parse_expression(text)
    after = parse_expression(format_expression(before))
    assert evaluate(before, {"a":12,"b":6,"c":2}, {}) == evaluate(after, {"a":12,"b":6,"c":2}, {})
