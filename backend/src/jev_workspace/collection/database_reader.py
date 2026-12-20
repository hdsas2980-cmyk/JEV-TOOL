"""Read-only keyset query planning for database sources.

No connection, execution, arbitrary SQL, DML or watermark commit is performed here.
A runner must verify unique keys and schema, then commit the sink before progress.
"""
import math
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from .contracts import DatabaseSource


@dataclass(frozen=True)
class ReadPage:
    sql: str
    parameters: tuple
    ordered_fields: tuple[str, ...]


def quote_identifier(value, engine):
    if not value or not (value[0].isalpha() or value[0] == "_") or not value.isascii() or any(not (c.isalnum() or c == "_") for c in value):
        raise ValueError("来源标识符无效。")
    if engine == "mssql":
        return "[" + value + "]"
    mark = chr(96) if engine == "mysql" else chr(34)
    return mark + value + mark


def _cursor(values, fields):
    if values is None:
        return None
    if not isinstance(values, (tuple, list)) or len(values) != len(fields):
        raise ValueError("游标维度与来源排序字段不一致。")
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal, date, datetime, bytes)):
            raise ValueError("来源游标必须为非空可排序标量；不接受对象或空值。")  # noqa: TRY004 - safe validation error at API boundary
        if isinstance(value, float) and not math.isfinite(value) or isinstance(value, Decimal) and not value.is_finite():
            raise ValueError("来源游标不能包含非有限数值。")
    return tuple(values)


def page_query(source: DatabaseSource, engine: Literal["sqlite", "mssql", "mysql"], *, after=None, through=None):
    source = DatabaseSource.model_validate(source)
    if engine not in {"sqlite", "mssql", "mysql"}:
        raise ValueError("不支持的来源数据库类型。")
    order = source.cursor_fields if source.mode == "incremental" else source.key_fields
    lower, upper = _cursor(after, order), _cursor(through, order)
    marker = "?" if engine == "sqlite" else "%s"
    names = [quote_identifier(name, engine) for name in order]
    table = quote_identifier(source.table, engine)
    namespace = source.namespace or ("dbo" if engine == "mssql" else None)
    if namespace:
        table = quote_identifier(namespace, engine) + "." + table
    order_by = ",".join(name + " ASC" for name in names)
    parameters = []
    conditions = []
    # For a run of equal ticks, SQLite can otherwise walk the entire prefix
    # again on every page (notably with an INTEGER PRIMARY KEY tie-breaker).
    # Only use exact integer equality; string collation belongs to the database.
    if engine == "sqlite" and lower and upper:
        prefix = 0
        while (prefix < len(names) - 1 and type(lower[prefix]) is int
               and type(upper[prefix]) is int and lower[prefix] == upper[prefix]):
            conditions.append(names[prefix] + "=?")
            parameters.append(lower[prefix])
            prefix += 1
        names = names[prefix:]
        lower, upper = lower[prefix:], upper[prefix:]
    for values, is_lower in ((lower, True), (upper, False)):
        if values is None:
            continue
        if engine == "sqlite" and len(names) > 1:
            # Seek on a matching compound index. Cursor columns must be non-null.
            comparison = ">" if is_lower else "<="
            placeholders = ",".join([marker] * len(names))
            conditions.append("(" + ",".join(names) + ")" + comparison + "(" + placeholders + ")")
            parameters.extend(values)
            continue
        terms = []
        for index, name in enumerate(names):
            comparison = ">" if is_lower else "<=" if index == len(names) - 1 else "<"
            pieces = [names[previous] + "=" + marker for previous in range(index)] + [name + comparison + marker]
            terms.append("(" + " AND ".join(pieces) + ")")
            parameters.extend(values[:index + 1])
        conditions.append("(" + " OR ".join(terms) + ")")
    projection = ",".join(quote_identifier(name, engine) for name in source.columns)
    limit = source.batch_size
    top = f"TOP ({limit}) " if engine == "mssql" else ""
    sql = "SELECT " + top + projection + " FROM " + table
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    sql += " ORDER BY " + order_by
    if engine != "mssql":
        sql += " LIMIT " + marker
        parameters.append(limit)
    return ReadPage(sql, tuple(parameters), tuple(order))
