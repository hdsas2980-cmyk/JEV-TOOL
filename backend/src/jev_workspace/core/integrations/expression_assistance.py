"""Pure editor diagnostics. Uses the execution parser/type checker, never evaluates data."""

from __future__ import annotations

from dataclasses import dataclass, field

from jev_workspace.core.integrations.expression import (
    infer_type,
    parse_expression,
    resolve_type,
    tokenize,
)
from jev_workspace.core.integrations.expression_catalog import (
    FUNCTION_ALIASES,
    FUNCTION_BY_NAME,
    VARIABLE_TYPES,
)


@dataclass(frozen=True)
class Highlight:
    start: int
    end: int
    kind: str


@dataclass
class ExpressionAnalysis:
    status: str = "empty"
    message: str = "输入表达式，或从中文函数/变量目录插入。"
    result_type: str = "unknown"
    highlights: list[Highlight] = field(default_factory=list)
    matching_brackets: tuple[int, int] | None = None
    function_name: str | None = None
    argument_index: int = 1


def analyze_expression(text: str, *, fields: dict[str, str] | None = None,
                       expected_type: str | None = None, allow_null: bool = False,
                       cursor: int | None = None, variable_types: dict[str, str] | None = None) -> ExpressionAnalysis:
    result = ExpressionAnalysis()
    if len(text) > 4096:
        result.status, result.message = "error", "表达式不能超过 4096 个字符。"
        return result
    cursor = len(text) if cursor is None else max(0, min(cursor, len(text)))
    tokens = tokenize(text, tolerant=True)
    stack, pairs, active = [], [], []
    keywords = {"真", "假", "空", "true", "True", "false", "False", "null", "None"}
    operators = {"且", "并且", "AND", "或", "或者", "OR", "非", "NOT", "等于", "不等于", "大于", "小于",
                 "大于等于", "小于等于", "包含", "不包含"}
    for index, token in enumerate(tokens):
        if token.kind == "eof":
            continue
        kind = token.kind
        if kind == "name":
            if tokens[index + 1].kind == "lparen":
                kind = "function" if (token.value in FUNCTION_ALIASES or token.value.upper() in FUNCTION_ALIASES) else "error"
            elif token.value in VARIABLE_TYPES:
                kind = "variable"
            elif token.value in keywords or token.value.casefold() in {"true", "false", "null", "none"}:
                kind = "keyword"
            elif token.value.upper() in operators:
                kind = "operator"
            else:
                kind = "field"
        if kind == "bracket_field":
            kind = "field"
        if kind == "string" and index >= 2 and tokens[index - 1].kind == "lparen" and tokens[index - 2].value == "日期":
            kind = "date"
        result.highlights.append(Highlight(token.position, token.position + len(token.value), kind))
        if token.kind == "lparen":
            name = FUNCTION_ALIASES.get(tokens[index - 1].value) or FUNCTION_ALIASES.get(tokens[index - 1].value.upper()) if index else None
            stack.append((token.position, name))
            if token.position < cursor:
                active.append([name, 1])
        elif token.kind == "rparen":
            if stack:
                opening, _ = stack.pop()
                pairs.append((opening, token.position))
            if token.position < cursor and active:
                active.pop()
        elif token.kind == "comma" and token.position < cursor and active:
            active[-1][1] += 1
    # Prefer the parenthesis immediately before the caret, then the one after it.
    for position in (cursor - 1, cursor):
        result.matching_brackets = next((pair for pair in pairs if position in pair), None)
        if result.matching_brackets:
            break
    for name, argument in reversed(active):
        if name in FUNCTION_BY_NAME:
            result.function_name, result.argument_index = name, argument
            break
    if not text.strip():
        return result
    try:
        node = parse_expression(text, variable_types=variable_types)
        references = []

        def visit(item):
            if item.kind == "field":
                references.append(str(item.value))
            for child in item.args:
                visit(child)

        visit(node)
        expected = "number" if expected_type in {"decimal", "integer"} else expected_type
        if references and fields is None:
            known_type = infer_type(node, variable_types)
            if expected and known_type not in {"unknown", expected}:
                raise ValueError(f"表达式返回 {known_type}，要求 {expected}；禁止隐式类型转换。")
            result.status = "pending_metadata"
            result.result_type = known_type
            result.message = "语法通过；请读取当前来源字段后校验类型（尚未验证）。"
            return result
        result.result_type = resolve_type(node, fields or {}, variable_types)
        if expected and result.result_type != expected and not (allow_null and result.result_type == "null"):
            raise ValueError(f"表达式返回 {result.result_type}，要求 {expected}；禁止隐式类型转换。")
        result.status = "valid"
        result.message = f"语法和类型通过：{result.result_type}；实际取值仍需来源预览校验。"
    except ValueError as error:
        result.status, result.message = "error", str(error)
    return result
