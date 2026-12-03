"""Bounded deterministic SELECTs over a configured read-only database.

SQLGlot supplies structural analysis, not an authorization or validity verdict.
The existing SQL binder, actual database metadata, strict result types and
whole-result key checks are separate boundaries. No HTTP-provided SQL executes.
"""
import hashlib
import json
import math
import re
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from ..sql_support import GatewayError, compile_sql, parameter_values
from .contracts import SourceQuery
from .database_reader import ReadPage, _cursor, quote_identifier

DIALECT = {"sqlite": "sqlite", "mssql": "tsql", "mysql": "mysql"}
TYPE = {"integer": "int", "decimal": "decimal", "number": "float", "boolean": "bit",
        "text": "varchar", "date": "date", "timestamp": "datetime"}
# Unknown functions are rejected, including UDFs and volatile context functions.
FUNCTIONS = {"ABS", "SUM", "MIN", "MAX", "COUNT", "AVG", "COALESCE", "CASE", "IF", "NULLIF",
             "LOWER", "UPPER", "LENGTH", "SUBSTRING", "TRIM", "LTRIM", "RTRIM", "ROUND",
             "FLOOR", "CEIL", "CAST", "TRY_CAST", "CONCAT", "CONCAT_WS", "REPLACE",
             "DATE_ADD", "DATE_SUB", "DATE_DIFF", "EXTRACT"}


def error(message):
    from .database_source import DatabaseReadError
    return DatabaseReadError(message)


@dataclass(frozen=True)
class QueryPlan:
    body: str
    prefix: str
    parameters: dict
    tables: tuple
    engine: str

    def statement(self, projection, *, where="", order="", limit=None, group="", having=""):
        q = lambda name: quote_identifier(name, self.engine)
        sql = self.prefix + "SELECT " + (f"TOP ({limit}) " if self.engine == "mssql" and limit is not None else "")
        sql += projection + " FROM (" + self.body + ") AS " + q("__jev_rows")
        if where:
            sql += " WHERE " + where
        if group:
            sql += " GROUP BY " + group
        if having:
            sql += " HAVING " + having
        if order:
            sql += " ORDER BY " + order
        if self.engine != "mssql" and limit is not None:
            sql += " LIMIT " + str(limit)
        return sql

    def bind(self, sql, internal=None):
        try:
            plan = compile_sql(sql, "sqlserver" if self.engine == "mssql" else self.engine)
            values = self.parameters | (internal or {})
            if not set(plan.names) <= values.keys():
                raise ValueError()
            bound = tuple(values[name] for name in plan.statement_names[0])
            if self.engine == "sqlite":
                # Native sqlite binds integers exactly; decimal/date filters use
                # canonical text, not lossy conversion to IEEE floating point.
                bound = tuple(str(v) if isinstance(v, Decimal) else v.isoformat() if isinstance(v, (date, datetime)) else v for v in bound)
            return plan.statements[0], bound
        except (GatewayError, ValueError):
            raise error("SQL参数绑定或查询大小不符合读取合同。") from None


def compile_query(query, engine, database):
    query = SourceQuery.model_validate(query)
    try:
        original = compile_sql(query.sql, "sqlserver" if engine == "mssql" else engine)
        names = {p.name for p in query.parameters}
        if names != set(original.names) or any(name.startswith("__jev_") for name in names):
            raise error("SQL参数须逐项声明且被使用，不能使用__jev_保留前缀。")
        values = parameter_values([{"name": p.name, "type": p.type, "required": p.value is not None} for p in query.parameters],
                                  {p.name: p.value for p in query.parameters}, original.names)
        trees = sqlglot.parse(query.sql, read=DIALECT[engine])
        if len(trees) != 1 or not isinstance(trees[0], (exp.Select, exp.Union, exp.Intersect, exp.Except)):
            raise error("SQL读取仅接受一条SELECT或非递归查询CTE。")
        tree = trees[0]
        output_names = [name for name in tree.named_selects if name and name != "*"]
        if len(output_names) != len({name.casefold() for name in output_names}):
            raise error("SQL结果名称重复，请使用唯一字段别名。")
        nodes = list(tree.walk())
        if len(nodes) > 2048:
            raise error("SQL结构超过2048节点上限，请简化查询。")
        forbidden = {"Into", "Lock", "Parameter", "SessionParameter", "Dot", "Window", "Qualify",
                     "Lateral", "Pivot", "Unpivot", "TableSample", "Hint", "QueryOption",
                     "Order", "Limit", "Offset", "Fetch", "Command", "Transaction"}
        for node in nodes:
            if type(node).__name__ in forbidden:
                raise error("SQL不接受排序分页、窗口、变量、锁提示或动态/远程调用；分页由JEV管理。")
            if isinstance(node, exp.Placeholder) and (not node.name or node.name not in values):
                raise error("SQL只接受已声明的:名称参数，不接受位置占位符。")
            if isinstance(node, exp.With) and (node.args.get("recursive") or node is not tree.args.get("with_")):
                raise error("仅支持最外层非递归CTE，不接受嵌套或递归WITH。")
            if isinstance(node, exp.Func) and not isinstance(node, (exp.And, exp.Or)) and (isinstance(node, exp.Anonymous) or node.sql_name() not in FUNCTIONS):
                raise error("SQL使用了未支持或非确定性函数；不能用于可恢复采集。")
        # Scope analysis distinguishes physical relations from CTE references.
        tables = set()
        for scope in traverse_scope(tree):
            for _, source in scope.selected_sources.values():
                if isinstance(source, exp.Table):
                    if not isinstance(source.this, exp.Identifier) or source.catalog:
                        raise error("SQL不接受表函数或跨数据库/服务器引用。")
                    namespace = source.db or ("dbo" if engine == "mssql" else database)
                    if engine != "mssql" and namespace != database:
                        raise error("SQL只能读取当前连接的数据库。")
                    quote_identifier(namespace, engine)
                    quote_identifier(source.name, engine)
                    tables.add((namespace, source.name))
        if len(tables) > 16:
            raise error("单个SQL来源最多引用16个表或视图。")
        with_clause = tree.args.get("with_")
        tree.set("with_", None)
        body = tree.sql(dialect=DIALECT[engine], unsupported_level=sqlglot.ErrorLevel.RAISE)
        prefix = with_clause.sql(dialect=DIALECT[engine]) + " " if with_clause else ""
        return QueryPlan(body, prefix, values, tuple(sorted(tables)), engine)
    except (GatewayError, sqlglot.errors.SqlglotError, RecursionError, KeyError, TypeError, ValueError) as exc:
        from .database_source import DatabaseReadError
        if isinstance(exc, DatabaseReadError):
            raise
        raise error("SQL解析或参数类型不符合只读查询合同；未执行来源语句。") from None


def mssql_result_metadata(reader, query, plan):
    # SQL Server 2012+ native metadata SELECT; do not execute user-supplied
    # procedures, or infer datetime2(7) as lossless just because Python is us.
    expression = sqlglot.parse_one(plan.statement("*", where="1=0"), read="tsql")
    expression = expression.transform(lambda node: exp.Parameter(this=exp.Var(this=node.name))
                                      if isinstance(node, exp.Placeholder) else node)
    declarations = []
    for parameter in query.parameters:
        kind = {"integer": "BIGINT", "string": "NVARCHAR(4000)", "boolean": "BIT", "date": "DATE"}.get(parameter.type)
        if kind is None:
            number = plan.parameters[parameter.name]
            digits, exponent = (len(number.as_tuple().digits), number.as_tuple().exponent) if number is not None else (1, 0)
            scale = max(-exponent, 0)
            precision = max(digits + max(exponent, 0), scale, 1)
            if precision > 38:
                raise error("SQL Server精确小数参数不能超过38位。")
            kind = f"DECIMAL({precision},{scale})"
        declarations.append("@" + parameter.name + " " + kind)
    with reader.connect() as db, closing(db.cursor()) as cursor:
        cursor.execute("SELECT name,system_type_name,is_nullable,error_number,max_length,precision,scale,collation_name "
                       "FROM sys.dm_exec_describe_first_result_set(%s,%s,0) ORDER BY column_ordinal",
                       (expression.sql(dialect="tsql"), ",".join(declarations) or None))
        rows = cursor.fetchmany(129)
    if not rows or len(rows) > 128 or any(row[3] is not None or not row[1] for row in rows):
        raise error("SQL Server无法确认查询输出类型，请检查只读权限和表达式。")
    for row in rows:
        kind = row[1].lower()
        precision = re.fullmatch(r"(?:datetime2|time|datetimeoffset)\((\d+)\)", kind)
        if precision and int(precision[1]) > 6 or kind.startswith(("datetimeoffset", "timestamp", "rowversion")):
            raise error("SQL输出包含无法无损读取的时间精度或二进制版本；请在SQL中显式转换并确认目标合同。")
    return [list(row) for row in rows]


def discover(reader, query):
    query = SourceQuery.model_validate(query)
    plan = compile_query(query, reader.engine, reader.profile.database)
    # Fingerprint all direct physical relations, including view definitions on
    # SQLite. A schema-only result is never called proof of row uniqueness.
    relations = [{"namespace": ns, "table": table, "fingerprint": reader.describe(ns, table)["fingerprint"]}
                 for ns, table in plan.tables]
    native_types = mssql_result_metadata(reader, query, plan) if reader.engine == "mssql" else None
    sql, values = plan.bind(plan.statement("*", where="1=0"))
    with reader.connect() as db, closing(db.cursor()) as cursor:
        cursor.execute(sql, values)
        description = cursor.description
    names = [column[0] for column in description or ()]
    if not 1 <= len(names) <= 128 or len({n.casefold() for n in names}) != len(names):
        raise error("SQL结果字段为空、超过128个或名称重复；请为表达式和同名字段指定唯一别名。")
    for name in names:
        try:
            quote_identifier(name, reader.engine)
        except ValueError:
            raise error("SQL结果名称重复或不是简单标识符，请使用唯一字段别名。") from None
    declared = query.result_columns
    if declared and [c.name for c in declared] != names:
        raise error("SQL结果名称或顺序与已确认字段不同，请重新发现并确认输出类型。")
    columns = [{"name": c.name, "type": TYPE[c.type], "nullable": c.nullable,
                "length": c.max_length if c.type == "text" else None,
                "precision": native_types[i][5] if native_types else description[i][4],
                "scale": native_types[i][6] if native_types else description[i][5], "collation": native_types[i][7] if native_types else None,
                "datetime_precision": 6 if c.type == "timestamp" else None} for i, c in enumerate(declared)]
    identity = {"query": query.model_dump(mode="json"), "engine": reader.engine,
                "database": reader.profile.database, "relations": relations,
                "output_names": names,
                "driver_types": [str(c[1]) for c in description], "native_types": native_types}
    fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {"columns": columns or [{"name": name, "type": "unconfirmed", "nullable": True} for name in names],
            "unique_keys": [], "fingerprint": fingerprint, "relations": relations,
            "requires_type_confirmation": not bool(declared), "query": True,
            "message": "仅发现结果字段；必须确认输出类型与分页唯一键，未证明键唯一，未读取/返回业务样例。"}


def validate(reader, spec):
    metadata = discover(reader, spec.query)
    columns = {c.name: c for c in spec.query.result_columns}
    if spec.schema_fingerprint != metadata["fingerprint"]:
        raise error("SQL、参数、来源结构或输出类型已变化，请重新发现字段并确认。")
    order = spec.cursor_fields if spec.mode == "incremental" else spec.key_fields
    if len(spec.query.parameters) + 2 * len(order) > 50:
        raise error("查询参数与分页游标参数合计超过50，请减少固定参数或排序字段。")
    identity_types = {"integer"} if reader.engine == "sqlite" else {"integer", "decimal", "date"}
    for name in spec.key_fields:
        if columns[name].type not in identity_types or columns[name].nullable:
            raise error("SQL分页唯一键必须非空；SQLite限整数，网络数据库支持整数/精确小数/日期。")
    for name in order:
        if columns[name].nullable or columns[name].type not in (identity_types | ({"timestamp"} if reader.engine != "sqlite" else set())):
            raise error("SQL水位字段必须为非空可精确排序类型。")
    if spec.mode == "incremental" and not spec.acknowledge_polling_limits:
        raise error("增量轮询须确认水位单调推进及无法自动识别删除/回填的限制。")
    plan = compile_query(spec.query, reader.engine, reader.profile.database)
    keys = [quote_identifier(name, reader.engine) for name in spec.key_fields]
    invalid = "COUNT(*)>1 OR " + " OR ".join(key + " IS NULL" for key in keys)
    sql, values = plan.bind(plan.statement("1", group=",".join(keys), having=invalid, limit=1))
    with reader.connect() as db, closing(db.cursor()) as cursor:
        cursor.execute(sql, values)
        if cursor.fetchone() is not None:
            raise error("SQL结果的声明分页键重复或为空；JOIN结果不能直接假定沿用来源表主键。")
    return metadata


def page(reader, spec, *, after=None, through=None, upper=False):
    plan = compile_query(spec.query, reader.engine, reader.profile.database)
    fields = spec.cursor_fields if spec.mode == "incremental" else spec.key_fields
    names = [quote_identifier(name, reader.engine) for name in fields]
    conditions, internal = [], {}
    for side, values in (("after", _cursor(after, fields)), ("through", _cursor(through, fields))):
        if values is None:
            continue
        markers = []
        for index, value in enumerate(values):
            name = f"__jev_{side}_{index}"
            internal[name] = value
            markers.append(":" + name)
        terms = []
        for i, name in enumerate(names):
            comparison = ">" if side == "after" else "<=" if i == len(names) - 1 else "<"
            terms.append("(" + " AND ".join([names[j]+"="+markers[j] for j in range(i)] + [name+comparison+markers[i]]) + ")")
        conditions.append("(" + " OR ".join(terms) + ")")
    selected = fields if upper else spec.columns
    projection = ",".join(quote_identifier(name, reader.engine) for name in selected)
    sql = plan.statement(projection, where=" AND ".join(conditions),
                         order=",".join(name + (" DESC" if upper else " ASC") for name in names), limit=1 if upper else spec.batch_size)
    statement, values = plan.bind(sql, internal)
    return ReadPage(statement, values, tuple(fields))


def validate_row(query, row, engine):
    columns = {c.name: c for c in query.result_columns}
    for name, value in row.items():
        column = columns[name]
        if value is None and column.nullable:
            continue
        kind = column.type
        valid = (kind == "integer" and type(value) is int and -(2**63) <= value < 2**63
                 or kind == "decimal" and isinstance(value, Decimal) and value.is_finite()
                 or kind == "number" and type(value) in {int, float} and math.isfinite(value)
                 or kind == "boolean" and type(value) in {bool, int} and value in (0, 1)
                 or kind == "text" and isinstance(value, str) and len(value.encode("utf-16-le")) // 2 <= column.max_length
                 or kind == "date" and isinstance(value, date) and not isinstance(value, datetime)
                 or kind == "timestamp" and isinstance(value, datetime))
        if not valid:
            raise error("SQL结果实际类型、空值或长度与已确认合同不一致；本批未写入，不自动猜测或截断。")
