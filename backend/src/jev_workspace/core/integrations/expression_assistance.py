"""Pure editor diagnostics. Uses the execution parser/type checker, never evaluates data."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from jev_workspace.core.integrations.configuration import ExpressionNode
from jev_workspace.core.integrations.expression import (
    ExpressionTypeError,
    infer_type,
    parse_expression,
    resolve_type,
    tokenize,
)
from jev_workspace.core.integrations.expression_catalog import (
    FUNCTION_ALIASES,
    FUNCTION_BY_NAME,
    SQL_FIELD_TYPES,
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


_QUOTED_FIELD = re.compile(r"\[([^\[\]\r\n]+\.[^\[\]\r\n]+)\]")


def check_filter(node: ExpressionNode, source_fields: dict[str, str] | None,
                 shared_variables: dict[str, str]) -> dict[str, str]:
    """Check the editor's current metadata snapshot, without reading rows or changing the AST."""
    def walk(item):
        yield item
        for child in item.args:
            yield from walk(child)

    items = list(walk(node))
    references = list(dict.fromkeys(str(item.value) for item in items if item.kind == "field"))
    quoted = next((match.group(0) for item in items if item.kind == "constant" and isinstance(item.value, str)
                   if (match := _QUOTED_FIELD.search(item.value))), None)
    hint = (f"引号内的 {quoted} 会按文本处理，不会读取字段。若要引用字段，请把它移到引号外。"
            if quoted else "")
    labels = {"unknown": "未知类型", "number": "数值", "text": "文本", "null": "空值", "date": "日期", "datetime": "日期时间",
              "time": "时间", "mixed": "混合类型"}

    def require_condition(kind):
        if kind != "boolean":
            raise ExpressionTypeError(f"筛选条件必须返回真或假，当前返回{labels.get(kind, kind)}。请补写比较条件，例如「字段 >= 1」。")

    try:
        for item in items:
            if item.kind == "variable" and str(item.value).startswith("任务.") and item.value not in shared_variables:
                raise ExpressionTypeError(f"任务变量「{item.value}」不存在，请从变量目录重新选择。")
        kind = infer_type(node, shared_variables)
        if kind != "unknown":
            require_condition(kind)
        if references and source_fields is None:
            return {"status": "warning", "message": "来源字段未核对。请在第二步读取来源目录后再检查。" + hint}
        qualified = source_fields or {}
        names = Counter(path.rsplit(".", 1)[-1] for path in qualified)
        field_types = {path: SQL_FIELD_TYPES.get(sql_type.lower(), "unknown") for path, sql_type in qualified.items()}
        for path in qualified:
            name = path.rsplit(".", 1)[-1]
            if names[name] == 1:
                field_types[name] = field_types[path]
        for ref in references:
            if names[ref] > 1:
                raise ExpressionTypeError(f"「{ref}」在多个来源表中存在，请使用「别名.字段」指定来源。")
            if ref not in field_types:
                raise ExpressionTypeError(f"来源字段「{ref}」不存在，请从左侧来源树重新选择。")
            if field_types[ref] == "unknown":
                raise ExpressionTypeError(f"无法识别来源字段「{ref}」的数据类型，请在第二步核对该字段。")
        try:
            require_condition(resolve_type(node, field_types, shared_variables))
        except ExpressionTypeError as error:
            location = f"涉及来源字段：{'、'.join(references)}。" if references else ""
            raise ExpressionTypeError(f"{error}{location}") from error
    except ExpressionTypeError as error:
        return {"status": "error", "message": str(error) + hint}
    if hint:
        return {"status": "warning", "message": hint}
    return {"status": "valid", "message": "筛选条件检查通过"}
