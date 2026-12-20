"""Small, safe expression language shared by filters and target mappings."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from jev_workspace.core.integrations.configuration import ExpressionNode
from jev_workspace.core.integrations.expression_catalog import (
    FUNCTION_ALIASES,
    FUNCTION_BY_NAME,
    VARIABLE_TYPES,
)


class ExpressionSyntaxError(ValueError):
    """Raised when a configured expression is not in the supported grammar."""


class ExpressionTypeError(ValueError):
    """Raised when a configured expression violates the registered type rules."""


_TOKEN = re.compile(
    r'''(?P<space>\s+)|(?P<string>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")|'''
    r"(?P<bracket_field>\[[^\]\r\n]+\])|(?P<number>\d+(?:\.\d+)?)|(?P<operator><>|!=|==|>=|<=|[=<>+*/-])|"
    r"(?P<name>[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff.$]*)|(?P<comma>,)|(?P<lparen>\()|(?P<rparen>\))"
)

_OPERATORS = {
    "等于": "eq", "不等于": "ne", "大于": "gt", "小于": "lt",
    "大于等于": "ge", "小于等于": "le", "包含": "contains", "不包含": "not_contains",
    "且": "and", "并且": "and", "AND": "and", "或": "or", "或者": "or", "OR": "or",
    "非": "not", "NOT": "not",
}
_SYMBOLS = {
    "=": "eq", "==": "eq", "<>": "ne", "!=": "ne", ">": "gt", "<": "lt",
    ">=": "ge", "<=": "le", "+": "add", "-": "sub", "*": "mul", "/": "div",
}
_FUNCTIONS = FUNCTION_ALIASES
_VARIABLE_TYPES = VARIABLE_TYPES


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str
    position: int


def tokenize(text: str, *, tolerant: bool = False) -> list[_Token]:
    tokens: list[_Token] = []
    position = 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if not match:
            if tolerant:
                tokens.append(_Token("error", text[position], position))
                position += 1
                continue
            raise ExpressionSyntaxError(f"表达式第 {position + 1} 个字符无法识别。")
        kind = match.lastgroup or ""
        value = match.group(kind)
        position = match.end()
        if kind != "space":
            tokens.append(_Token(kind, value, match.start()))
    tokens.append(_Token("eof", "", len(text)))
    return tokens


class _Parser:
    def __init__(self, text: str, variable_types=None) -> None:
        self.text = text
        self.variable_types = dict(VARIABLE_TYPES)
        self.variable_types.update(variable_types or {})
        self.tokens = tokenize(text)
        self.index = 0

    def current(self) -> _Token:
        return self.tokens[self.index]

    def take(self, kind: str | None = None) -> _Token:
        token = self.current()
        if kind is not None and token.kind != kind:
            raise ExpressionSyntaxError(f"表达式第 {token.position + 1} 个字符应为 {kind}。")
        self.index += 1
        return token

    def parse(self) -> ExpressionNode:
        node = self.parse_or()
        if self.current().kind != "eof":
            token = self.current()
            raise ExpressionSyntaxError(f"表达式第 {token.position + 1} 个字符后存在多余内容。")
        validate_expression(node)
        return node

    def parse_or(self) -> ExpressionNode:
        node = self.parse_and()
        while self._is_word_operator("or"):
            self.take()
            node = ExpressionNode("logical", "or", (node, self.parse_and()))
        return node

    def parse_and(self) -> ExpressionNode:
        node = self.parse_compare()
        while self._is_word_operator("and"):
            self.take()
            node = ExpressionNode("logical", "and", (node, self.parse_compare()))
        return node

    def parse_compare(self) -> ExpressionNode:
        node = self.parse_additive()
        token = self.current()
        operator = self._operator(token)
        if operator in {"eq", "ne", "gt", "lt", "ge", "le", "contains", "not_contains"}:
            self.take()
            node = ExpressionNode("comparison", operator, (node, self.parse_additive()))
        return node

    def parse_additive(self) -> ExpressionNode:
        node = self.parse_multiplicative()
        while self.current().kind == "operator" and self.current().value in {"+", "-"}:
            operator = _SYMBOLS[self.take().value]
            node = ExpressionNode("function", operator, (node, self.parse_multiplicative()))
        return node

    def parse_multiplicative(self) -> ExpressionNode:
        node = self.parse_unary()
        while self.current().kind == "operator" and self.current().value in {"*", "/"}:
            operator = _SYMBOLS[self.take().value]
            node = ExpressionNode("function", operator, (node, self.parse_unary()))
        return node

    def parse_unary(self) -> ExpressionNode:
        if self._is_word_operator("not") and self.tokens[self.index + 1].kind != "lparen":
            self.take()
            return ExpressionNode("logical", "not", (self.parse_unary(),))
        if self.current().kind == "operator" and self.current().value == "-":
            self.take()
            return ExpressionNode("function", "取负", (self.parse_unary(),))
        return self.parse_primary()

    def parse_primary(self) -> ExpressionNode:
        token = self.current()
        if token.kind == "bracket_field":
            self.take()
            name = token.value[1:-1].strip()
            if not re.fullmatch(r"[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff.$]*", name):
                raise ExpressionSyntaxError("方括号仅支持单值字段引用；NX整列、数组或宿主表达式不能作为JEV单值映射。")
            return ExpressionNode("field", name)
        if token.kind == "number":
            self.take()
            value = float(token.value) if "." in token.value else int(token.value)
            if Decimal(str(value)) != Decimal(token.value):
                raise ExpressionSyntaxError("数字常量超过安全精度，禁止静默舍入。")
            return ExpressionNode("constant", value)
        if token.kind == "string":
            self.take()
            return ExpressionNode("constant", self._unquote(token.value))
        if token.kind == "lparen":
            self.take()
            node = self.parse_or()
            self.take("rparen")
            return node
        if token.kind == "name":
            self.take()
            name = token.value
            function_name = _FUNCTIONS.get(name) or _FUNCTIONS.get(name.upper())
            if self.current().kind == "lparen":
                if name == "目标参数":
                    self.take()
                    argument = self.current()
                    if argument.kind != "string":
                        raise ExpressionSyntaxError("目标参数引用必须使用字符串参数身份。")
                    self.take()
                    self.take("rparen")
                    return ExpressionNode("target_parameter", self._unquote(argument.value))
                if function_name is None:
                    raise ExpressionSyntaxError(f"函数 {name} 不在内置函数目录中。")
                self.take()
                args: list[ExpressionNode] = []
                if self.current().kind != "rparen":
                    while True:
                        args.append(self.parse_or())
                        if self.current().kind != "comma":
                            break
                        self.take()
                self.take("rparen")
                if name == "非" and len(args) == 1:
                    return ExpressionNode("logical", "not", tuple(args))
                return ExpressionNode("function", function_name, tuple(args))
            if name == "真" or name.casefold() == "true":
                return ExpressionNode("constant", True)
            if name == "假" or name.casefold() == "false":
                return ExpressionNode("constant", False)
            if name == "空" or name.casefold() in {"null", "none"}:
                return ExpressionNode("constant", None)
            if name in self.variable_types or name.startswith("任务."):
                return ExpressionNode("variable", name)
            return ExpressionNode("field", name)
        raise ExpressionSyntaxError(f"表达式第 {token.position + 1} 个字符不是合法值。")

    def _is_word_operator(self, expected: str) -> bool:
        token = self.current()
        return token.kind == "name" and _OPERATORS.get(token.value.upper()) == expected

    @staticmethod
    def _operator(token: _Token) -> str | None:
        if token.kind == "operator":
            return _SYMBOLS.get(token.value)
        if token.kind == "name":
            return _OPERATORS.get(token.value.upper())
        return None

    @staticmethod
    def _unquote(value: str) -> str:
        return re.sub(r"\\([\\'\"])", lambda match: match.group(1), value[1:-1])


def parse_expression(text: str, *, variable_types=None) -> ExpressionNode:
    text = str(text or "").strip()
    if not text:
        raise ExpressionSyntaxError("表达式不能为空。")
    if len(text) > 4096:
        raise ExpressionSyntaxError("表达式不能超过 4096 个字符。")
    try:
        return _Parser(text, variable_types).parse()
    except RecursionError:
        raise ExpressionSyntaxError("表达式嵌套过深，请拆分规则。") from None


def infer_type(node: ExpressionNode, variable_types=None) -> str:
    if node.kind == "constant":
        if node.value is None:
            return "null"
        if isinstance(node.value, bool):
            return "boolean"
        if isinstance(node.value, (int, float)):
            return "number"
        return "text"
    if node.kind == "field":
        return "unknown"
    if node.kind == "variable":
        return (variable_types or {}).get(str(node.value), _VARIABLE_TYPES.get(str(node.value), "unknown"))
    if node.kind == "target_parameter":
        return (variable_types or {}).get(f"目标参数:{node.value}", "text")
    if node.kind == "comparison" or node.kind == "logical":
        return "boolean"
    if node.kind != "function":
        return "unknown"
    name = str(node.value)
    if name in {"并且", "或者", "非", "组织包含"}:
        return "boolean"
    if name == "日期加减" and node.args:
        return infer_type(node.args[0], variable_types)
    if name == "日期":
        return "date"
    if name == "当前日期":
        return "date"
    if name == "当前日期时间":
        return "datetime"
    if name == "日期间隔":
        return "number"
    if name in {"四舍五入", "取整", "绝对值", "add", "sub", "mul", "div", "取负"}:
        return "number"
    if name == "条件取值" and len(node.args) == 3:
        return _merge_types(infer_type(node.args[1], variable_types), infer_type(node.args[2], variable_types))
    if name == "空值取代" and node.args:
        return _merge_types(*(infer_type(item, variable_types) for item in node.args))
    if name == "日期格式化" or name in {"去空格", "拼接", "目标单位编码", "金蝶单位编码"}:
        return "text"
    return "unknown"


def _merge_types(*types: str) -> str:
    known = {item for item in types if item not in {"unknown", "null"}}
    if len(known) <= 1:
        return next(iter(known), "unknown")
    return "mixed"


def validate_expression(node: ExpressionNode, variable_types=None) -> str:
    for child in node.args:
        validate_expression(child, variable_types)
    if node.kind == "function":
        name = str(node.value)
        spec = FUNCTION_BY_NAME.get(name)
        if spec and not spec.minimum <= len(node.args) <= spec.maximum:
            raise ExpressionTypeError(f"函数 {name} 参数数量不正确，需要 {(spec.minimum, spec.maximum)} 个参数。")
        if name in {"add", "sub", "mul", "div", "取负", "四舍五入", "取整", "绝对值"}:
            if any(infer_type(item, variable_types) not in {"number", "unknown"} for item in node.args):
                raise ExpressionTypeError(f"函数 {name} 只接受数字参数。")
        elif name == "组织包含":
            if any(infer_type(item, variable_types) not in {"text", "null", "unknown"} for item in node.args):
                raise ExpressionTypeError("组织包含只接受文本或空值参数。")
        elif name == "条件取值":
            if len(node.args) != 3:
                raise ExpressionTypeError("条件取值需要条件、真值和假值三个参数。")
            if infer_type(node.args[0], variable_types) not in {"boolean", "unknown"}:
                raise ExpressionTypeError("条件取值的第一个参数必须是判断结果。")
            if _merge_types(infer_type(node.args[1], variable_types), infer_type(node.args[2], variable_types)) == "mixed":
                raise ExpressionTypeError("条件取值的两个返回分支类型不一致。")
        elif name not in _FUNCTIONS.values():
            raise ExpressionSyntaxError(f"函数 {name} 不在内置函数目录中。")
    if node.kind == "comparison" and (len(node.args) != 2 or node.value not in {
        "eq", "ne", "gt", "lt", "ge", "le", "contains", "not_contains",
    }):
        raise ExpressionSyntaxError("比较表达式必须包含左右两个值。")
    if node.kind == "logical" and (
        node.value not in {"and", "or", "not"} or len(node.args) != (1 if node.value == "not" else 2)
    ):
        raise ExpressionSyntaxError("逻辑表达式参数数量不正确。")
    if node.kind in {"field", "constant", "variable", "target_parameter"} and node.args:
        raise ExpressionSyntaxError("值节点不能包含子表达式。")
    if node.kind == "conditional":
        raise ExpressionSyntaxError("请使用条件取值函数。")
    if node.kind == "variable" and node.value not in _VARIABLE_TYPES and not str(node.value).startswith("任务."):
        raise ExpressionSyntaxError("变量不在内置目录中。")
    if node.kind == "target_parameter" and not str(node.value).startswith(("jev:", "target.enum:", "target.reference:", "target.organization:", "target.bill_type:")):
        raise ExpressionSyntaxError("目标参数引用身份不在受控目录中。")
    return infer_type(node, variable_types)


def format_expression(node: ExpressionNode) -> str:
    """Explicit presentation only; precedence and evaluation order are preserved."""
    validate_expression(node)

    def print_node(item):
        if item.kind == "constant":
            value = item.value
            if value is None:
                return "空", 100
            if isinstance(value, bool):
                return ("真" if value else "假"), 100
            if isinstance(value, str):
                return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'", 100
            return str(value), 100
        if item.kind in {"field", "variable"}:
            value = str(item.value)
            if item.kind == "field" and (value.casefold() in {"true", "false", "null", "none"}
                    or value in {"真", "假", "空"} or value in VARIABLE_TYPES or value.startswith("任务.")):
                value = "[" + value + "]"
            return value, 100
        if item.kind == "target_parameter":
            value = str(item.value).replace("\\", "\\\\").replace("'", "\\'")
            return f"目标参数('{value}')", 100
        args = [print_node(child) for child in item.args]

        def wrap(arg, precedence, equal=False):
            text, level = arg
            return "(" + text + ")" if level < precedence or (equal and level == precedence) else text

        if item.kind == "comparison":
            operator = {"eq": "=", "ne": "<>", "gt": ">", "lt": "<", "ge": ">=", "le": "<=",
                        "contains": "包含", "not_contains": "不包含"}[item.value]
            return f"{wrap(args[0], 30, True)} {operator} {wrap(args[1], 30, True)}", 30
        logic = item.value if item.kind == "logical" else {"并且": "and", "或者": "or", "非": "not"}.get(item.value)
        if logic:
            if logic == "not":
                return f"非 ({args[0][0]})", 60
            precedence = 20 if logic == "and" else 10
            separator = " 并且 " if logic == "and" else " 或者 "
            return separator.join(wrap(arg, precedence) for arg in args), precedence
        if item.value in {"add", "sub", "mul", "div"}:
            operator = {"add": "+", "sub": "-", "mul": "*", "div": "/"}[item.value]
            precedence = 40 if item.value in {"add", "sub"} else 50
            return f"{wrap(args[0], precedence)} {operator} {wrap(args[1], precedence, True)}", precedence
        if item.value == "取负":
            return "-" + wrap(args[0], 60, True), 60
        return f"{item.value}({', '.join(arg[0] for arg in args)})", 100

    return print_node(node)[0]


def resolve_type(node: ExpressionNode, fields: dict[str, str], variable_types=None) -> str:
    """Validate all branches against source and task-shared metadata."""
    validate_expression(node, variable_types)
    if node.kind == "field":
        kind = fields.get(str(node.value), "unknown")
        if kind == "unknown":
            raise ExpressionTypeError(f"字段类型未知或当前不支持：{node.value}")
        return kind
    if node.kind in {"constant", "variable", "target_parameter"}:
        return infer_type(node, variable_types)
    types = [resolve_type(child, fields, variable_types) for child in node.args]
    name = str(node.value)

    def require(actual, allowed):
        if any(kind not in allowed for kind in actual):
            raise ExpressionTypeError(f"表达式 {name} 参数类型不符合规则：{actual}")

    if node.kind == "comparison":
        if name in {"contains", "not_contains"}:
            require(types, {"text"})
        elif ("null" not in types or name not in {"eq", "ne"}) and (len(set(types)) != 1 or "null" in types):
            raise ExpressionTypeError("比较双方类型必须一致；文本不能隐式转换成日期或数字。")
        return "boolean"
    if node.kind == "logical" or name in {"并且", "或者", "非"}:
        require(types, {"boolean"})
        return "boolean"
    if name == "组织包含":
        require(types, {"text", "null"})
        return "boolean"
    if name == "条件取值":
        require(types[:1], {"boolean"})
        kind = _merge_types(*types[1:])
        if kind == "mixed":
            raise ExpressionTypeError("条件取值的两个返回分支类型不一致。")
        return kind
    if name == "空值取代":
        kind = _merge_types(*types)
        if kind == "mixed":
            raise ExpressionTypeError("空值取代的候选值类型不一致。")
        return kind
    if name in {"add", "sub", "mul", "div", "取负", "四舍五入", "取整", "绝对值"}:
        require(types, {"number"})
        return "number"
    if name in {"拼接", "去空格", "目标单位编码", "金蝶单位编码"}:
        require(types, {"text"})
        return "text"
    if name == "日期":
        require(types, {"date", "datetime", "text"})
        return "date"
    if name in {"日期格式化", "日期加减", "日期间隔"}:
        require(types[:1], {"date", "datetime"})
        require(types[-1:], {"text"})
        if name == "日期格式化":
            return "text"
        if name == "日期间隔":
            require(types[1:2], {types[0]})
            return "number"
        require(types[1:2], {"number"})
        return types[0]
    return infer_type(node, variable_types)
