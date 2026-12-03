"""Small, closed SQL subset: bound values, never request-supplied SQL fragments."""
from __future__ import annotations

import re
from dataclasses import dataclass


class GatewayError(Exception):
    def __init__(self, message, status=400, code="gateway_error", *, retry_after=None):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code
        self.retry_after = retry_after


@dataclass(frozen=True)
class SQLPlan:
    statements: tuple[str, ...]
    names: tuple[str, ...]
    statement_names: tuple[tuple[str, ...], ...]
    mode: str


WHERE_MARKER = "/*JEV_WHERE*/"
AND_MARKER = "/*JEV_AND*/"
FIELD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*){0,2}\Z")
CONDITION_OPERATORS = {"=", "<>", ">", ">=", "<", "<=", "LIKE", "IN", "NOT IN"}


def _quoted_field(value: str, driver: str) -> str:
    if not FIELD_RE.fullmatch(value):
        raise GatewayError("动态条件字段仅允许1～3段普通标识符。", 422, "invalid_condition")
    quote = (lambda item: f"[{item}]") if driver == "sqlserver" else (
        (lambda item: f"`{item}`") if driver == "mysql" else (lambda item: f'"{item}"')
    )
    return ".".join(quote(item) for item in value.split("."))


def dynamic_sql(sql: str, driver: str, conditions, active_names=None) -> str:
    """Render only validated predicates into an explicit WHERE/AND marker."""
    conditions = [dict(item) for item in (conditions or [])]
    markers = sql.count(WHERE_MARKER) + sql.count(AND_MARKER)
    if conditions and markers != 1:
        raise GatewayError(
            "配置动态条件时，SQL须且只能包含一个 /*JEV_WHERE*/ 或 /*JEV_AND*/ 标记。",
            422,
            "invalid_condition",
        )
    if not conditions:
        return sql.replace(WHERE_MARKER, "").replace(AND_MARKER, "")
    seen = set()
    predicates = []
    active = None if active_names is None else set(active_names)
    for item in conditions:
        name = item.get("parameter", "")
        operator = str(item.get("operator", "")).upper()
        if name in seen or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name):
            raise GatewayError("动态条件参数重复或无效。", 422, "invalid_condition")
        seen.add(name)
        if operator not in CONDITION_OPERATORS:
            raise GatewayError("动态条件操作符不受支持。", 422, "invalid_condition")
        if active is not None and name not in active:
            continue
        placeholder = f"(:{name})" if operator in {"IN", "NOT IN"} else f":{name}"
        predicates.append(
            f"{_quoted_field(str(item.get('field', '')), driver)} {operator} {placeholder}"
        )
    clause = " AND ".join(predicates)
    if WHERE_MARKER in sql:
        return sql.replace(WHERE_MARKER, (" WHERE " + clause) if clause else "")
    return sql.replace(AND_MARKER, (" AND " + clause) if clause else "")


def active_condition_names(conditions, definitions, values) -> set[str]:
    specs = {item["name"]: item for item in definitions}
    active = set()
    for item in conditions or []:
        name = item["parameter"]
        spec = specs.get(name, {})
        value = values[name] if name in values else spec.get("default")
        if value is not None:
            active.add(name)
    return active


def compile_endpoint_sql(
    sql: str,
    driver="sqlite",
    mode="query",
    *,
    multiple_queries=False,
    array_lengths=None,
    conditions=None,
    active_names=None,
) -> SQLPlan:
    rendered = dynamic_sql(sql, driver, conditions, active_names)
    return compile_sql(
        rendered,
        driver,
        mode,
        multiple_queries=multiple_queries,
        array_lengths=array_lengths,
    )


def compile_sql(sql: str, driver="sqlite", mode="query", *, multiple_queries=False, array_lengths=None) -> SQLPlan:
    if not isinstance(sql, str) or not sql.strip() or len(sql) > 32000:
        raise GatewayError("SQL 必填且不能超过 32000 字符。")
    if driver not in {"sqlite", "sqlserver", "mysql"} or mode not in {"query", "command"}:
        raise GatewayError("不支持的数据库或执行类型。")
    if multiple_queries and mode != "query":
        raise GatewayError("同源多查询只用于只读查询，不能与写入事务混用。")
    # Tokenize quoted strings/identifiers and comments before recognizing parameters.
    pattern = re.compile(r"--[^\r\n]*|/\*[\s\S]*?\*/|'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|`(?:``|[^`])*`|\[(?:\]\]|[^\]])*\]|:[A-Za-z_][A-Za-z0-9_]*|[A-Za-z_][A-Za-z0-9_]*|[^\s]", re.MULTILINE)
    array_lengths = array_lengths or {}
    if any(type(n) is not int or not 1 <= n <= 100 for n in array_lengths.values()):
        raise GatewayError("数组须包含1～100项。", 422, "invalid_parameters")
    tokens = list(pattern.finditer(sql))
    significant = [m for m in tokens if not m.group().startswith(("--", "/*"))]
    positions = {m.start(): i for i, m in enumerate(significant)}
    chunks, names, words, all_statements, all_names = [], [], [], [], []
    cursor = 0
    blocked = {"attach", "detach", "pragma", "exec", "execute", "drop", "alter", "create", "truncate", "grant", "revoke", "backup", "restore", "openrowset", "opendatasource", "openquery", "bulk", "waitfor", "commit", "rollback", "begin", "declare", "use", "load_extension", "xp_cmdshell"}

    def finish():
        if not words:
            if ''.join(chunks).strip():
                raise GatewayError("SQL 语句结构不受支持。")
            return
        first = words[0]
        if any(w in blocked for w in words):
            raise GatewayError("首版不支持 DDL、过程调用、事务控制或外部数据访问。")
        if mode == "query":
            if first not in {"select", "with"} or any(w in {"insert", "update", "delete", "merge", "into", "replace"} for w in words):
                raise GatewayError("查询接口只允许 SELECT / 查询 CTE；写入请使用受控写入接口。")
        elif first not in {"insert", "update", "delete"}:
            raise GatewayError("写入接口仅支持 INSERT / UPDATE / DELETE，事务由网关管理。")
        if "returning" in words or "output" in words:
            raise GatewayError("首版写入不支持 OUTPUT / RETURNING。")
        all_statements.append(''.join(chunks).strip())
        all_names.append(tuple(names))

    for match in tokens:
        chunks.append(sql[cursor:match.start()].replace('%', '%%') if driver in {"sqlserver", "mysql"} else sql[cursor:match.start()])
        token = match.group()
        if sql.startswith("/*", match.start()) and (not token.endswith("*/") or "/*" in token[2:]):
            raise GatewayError("SQL 注释未闭合或存在嵌套注释，请先修正。")
        cursor = match.end()
        if token.startswith(("--", "/*")):
            chunks.append(" ")
            continue
        if token in {"'", '"', "[", "`", "\\"} or token == "#":
            raise GatewayError("SQL 引号未闭合或使用了不支持的模板语法；参数请使用 :名称。")
        if token == ";":
            finish()
            chunks, names, words = [], [], []
            continue
        if token.startswith(":") and len(token) > 1:
            name = token[1:]
            count = array_lengths.get(name, 1)
            if name in array_lengths:
                i = positions[match.start()]
                if (i < 2 or i + 1 >= len(significant) or significant[i-2].group().lower() != "in"
                        or significant[i-1].group() != "(" or significant[i+1].group() != ")"):
                    raise GatewayError(f"数组参数 {name} 只能作为 IN (:名称) / NOT IN (:名称) 的唯一列表项。", 422, "invalid_parameters")
            names.extend([name] * count)
            chunks.append(", ".join(["%s" if driver in {"sqlserver", "mysql"} else "?"] * count))
        else:
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token):
                words.append(token.lower())
            chunks.append(token.replace('%', '%%') if driver in {"sqlserver", "mysql"} else token)
    finish()
    if not all_statements or len(all_statements) > 8:
        raise GatewayError("每个接口支持 1～8 条 SQL。")
    if mode == "query" and not multiple_queries and len(all_statements) != 1:
        raise GatewayError("单查询只允许一条 SQL；请在高级配置启用同源多查询。")
    unique = tuple(dict.fromkeys(n for ns in all_names for n in ns))
    if len(unique) > 50:
        raise GatewayError("接口参数不能超过 50 个。")
    if array_lengths and sum(map(len, all_names)) > 900:
        raise GatewayError("全部语句绑定参数合计不能超过900项（重复引用计入）。", 422, "invalid_parameters")
    return SQLPlan(tuple(all_statements), unique, tuple(all_names), mode)


def parameter_values(definitions, values, names):
    if not isinstance(values, dict) or set(values) - set(names):
        raise GatewayError("请求包含未声明参数。", 422, "invalid_parameters")
    specs = {v["name"]: v for v in definitions}
    result, array_total = {}, 0
    for name in names:
        spec = specs.get(name, {"type": "string", "required": True})
        value = values.get(name, spec.get("default"))
        kind = spec.get("type", "string")
        if kind.startswith("array_"):
            from .sql_arrays import validate_array
            converted = validate_array(name, kind, value)
            array_total += len(converted)
            if array_total > 500:
                raise GatewayError("请求数组元素合计不能超过500项。", 422, "invalid_parameters")
            result[name] = converted
            continue
        if value is None:
            if spec.get("required", True):
                raise GatewayError(f"缺少参数：{name}", 422, "invalid_parameters")
            result[name] = None
            continue
        kind = spec.get("type", "string")
        try:
            if kind == "date":
                from datetime import date
                if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                    raise ValueError()
                value = date.fromisoformat(value)
            elif kind == "integer":
                if isinstance(value, bool) or not re.fullmatch(r"-?\d{1,19}", str(value)):
                    raise ValueError()
                value = int(value)
                if not -(2**63) <= value < 2**63:
                    raise ValueError()
            elif kind == "number":
                from decimal import Decimal
                if isinstance(value, bool) or len(str(value)) > 80:
                    raise ValueError()
                value = Decimal(str(value))
                if not value.is_finite() or abs(value.adjusted()) > 38:
                    raise ValueError()
            elif kind == "boolean":
                if value not in (True, False, "true", "false", "1", "0", 1, 0):
                    raise ValueError()
                value = value in (True, "true", "1", 1)
            else:
                if not isinstance(value, str) or len(value) > 4000:
                    raise ValueError()
            result[name] = value
        except (ValueError, TypeError, ArithmeticError):
            raise GatewayError(f"参数 {name} 的类型或范围不正确。", 422, "invalid_parameters") from None
    return result
