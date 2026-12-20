"""Read-only planning and sample validation; intentionally has no target client."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from jev_workspace.core.integrations import collection_assembler as assembler
from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    IntegrationConfig,
)
from jev_workspace.core.integrations.evaluation import boolean, evaluate, number
from jev_workspace.core.integrations.expression import (
    format_expression,
    resolve_type,
    validate_expression,
)
from jev_workspace.core.integrations.expression_catalog import SQL_FIELD_TYPES
from jev_workspace.core.integrations.kingdee import entry_links
from jev_workspace.core.integrations.kingdee.catalog import (
    effective_target_type,
    target_action_chains,
)
from jev_workspace.core.integrations.kingdee.inspection import OBSERVED_TASK_FORMS
from jev_workspace.core.integrations.kingdee.save_policy import apply_save_options
from jev_workspace.core.integrations.shared_context import (
    evaluate_shared_context,
    shared_variable_types,
)
from jev_workspace.core.integrations.target_parameters import (
    parameter_values_for_preview,
)
from jev_workspace.core.integrations.trigger_guard import IDENTITY_ONLY
from jev_workspace.core.kingdee.source_reader import identifier


class SourceWindowError(ValueError):
    """Fixed, user-facing errors for temporary batch filters."""


@dataclass(frozen=True)
class SourceWindow:
    column: str
    start: date | None
    end: date | None

    def predicates(self, root, columns):
        # Only source headers participate, never a joined table's timestamp.
        terms, params = [], []
        if self.start or self.end:
            label = {"CreateTime": "创建日期", "LastEditTime": "修改日期"}[self.column]
            matches = [c for c in columns if c["name"].casefold() == self.column.casefold()]
            if len(matches) != 1 or matches[0]["type"].lower() not in {"date", "datetime", "datetime2", "smalldatetime"}:
                raise SourceWindowError(f"来源主表没有可用的{label}字段 {self.column}，请更换日期类型或清空日期。")
            field = f"{identifier(root)}.{identifier(matches[0]['name'])}"
            if self.start:
                terms.append(f"{field} >= %s")
                params.append(self.start.strftime("%Y%m%d"))
            if self.end:
                terms.append(f"{field} < %s")
                params.append((self.end + timedelta(days=1)).strftime("%Y%m%d"))
        return terms, tuple(params)


@dataclass(frozen=True)
class ReadPlan:
    sql: str
    fields: tuple[str, ...]
    references: dict[str, str]
    limit: int
    params: tuple = ()


def catalog_target_type(config) -> str:
    return effective_target_type(config.target_type, config.target_options)


def field_references(node: ExpressionNode) -> set[str]:
    validate_expression(node)
    result = {str(node.value)} if node.kind == "field" else set()
    for child in node.args:
        result.update(field_references(child))
    return result


def validate_target(config: IntegrationConfig, *, check_defaults: bool = True, field_catalog: dict | None = None) -> None:
    """Validate payload structure; only a server-acquired catalog supplies fields.

    Without a catalog this is NOT remote field validation. Entry points that
    publish, preview, execute or reconcile must obtain a bound target catalog.
    Task-supplied target_metadata_review is never an alternate field whitelist.
    """
    config.validate()
    if config.target_options.get("push"):
        raise ValueError("采购下推已移除，请删除下推配置并选择直接保存动作链。")
    if not config.mappings:
        raise ValueError("发布或预览至少需要一项目标字段映射；未完成配置可保存草稿。")
    if check_defaults and any(mapping.use_target_default for mapping in config.mappings):
        from jev_workspace.core.integrations.target_defaults import default_errors
        review = field_catalog or config.target_options.get("target_metadata_review") or {}
        if (review.get("code") not in (None, config.target_type)
                or review.get("account_id") != config.target_account
                or review.get("profile_id") != config.target_profile_id
                or review.get("source") != "Kingdee.QueryBusinessInfo"):
            raise ValueError("目标默认值缺少当前账套核对依据，请刷新目标字段并保存草稿后重新发布。")
        errors = default_errors([mapping.to_dict() for mapping in config.mappings],
                                review)
        if errors:
            raise ValueError("；".join(errors))
    if "integration_guard" in config.target_options:
        raise ValueError("旧来源状态门禁尚未迁移；请将条件移至第三步筛选条件后重新保存。")
    entry_links.validate_links(config)
    seen: set[str] = set()
    for mapping in config.mappings:
        path = mapping.target.casefold()
        if path in seen:
            raise ValueError(f"目标字段重复填充：{mapping.target}")
        if any(path.startswith((old + ".", old + "[]")) or old.startswith((path + ".", path + "[]")) for old in seen):
            raise ValueError(f"目标字段同时配置了对象和值，存在路径冲突：{mapping.target}")
        seen.add(path)
        if "[]" in path and "[]." not in path:
            raise ValueError(f"目标集合必须映射到具体字段，不能把标量填入整个集合：{mapping.target}")
        assembler.collections(mapping.target)
        if ("[]." in path) != (mapping.scope == "detail"):
            raise ValueError(f"目标路径的集合结构与填充层级不一致：{mapping.target}")
        if not mapping.use_target_default:
            validate_expression(mapping.expression)
    if field_catalog is not None:
        from jev_workspace.target_catalog import target_constraint_errors
        if (field_catalog.get("account_id") != config.target_account
                or field_catalog.get("profile_id") != config.target_profile_id
                or field_catalog.get("code") != config.target_type
                or field_catalog.get("source") != "Kingdee.QueryBusinessInfo"):
            raise ValueError("目标字段观测与当前任务绑定不一致，请重新读取目标目录。")
        if config.target_type in OBSERVED_TASK_FORMS:
            _check_observed_adapter(config, field_catalog)
        errors = target_constraint_errors(config.to_dict(), field_catalog)
        if errors:
            raise ValueError("；".join(errors))
    layout = collection_layout(config, field_catalog)
    if len(layout) > 2 and (config.target_options.get("action_options") or {}).get("delete_missing_entries"):
        raise ValueError("多个明细集合不能共用整单删除策略，请在第一步取消“删除未传入的分录”，保留未传行。")
    supported_actions = target_action_chains(config.target_system, catalog_target_type(config))
    if tuple(config.target_actions) not in supported_actions:
        choices = "、".join(" → ".join(chain) for chain in supported_actions) or "适配器未提供"
        raise ValueError(f"目标动作链不受当前适配器支持，可选：{choices}。")


def _check_observed_adapter(config, catalog):
    form = OBSERVED_TASK_FORMS[config.target_type]
    evidence = catalog.get("operation_evidence") or {}
    if (catalog.get("form_id") != form or str(evidence.get("form_id")).casefold() != form.casefold()
            or catalog.get("field_authority") != "target" or not catalog.get("metadata_field_count")
            or not evidence.get("head_primary_key")):
        raise ValueError(f"{form} 缺少当前目标的表头、主键或字段依据，请重新核对。")
    operations = {name.casefold() for name in evidence.get("operation_numbers", [])}
    missing = [name for name in config.target_actions if name.casefold() not in operations]
    if missing:
        raise ValueError(f"{form} 的目标操作未返回或不唯一：{'、'.join(missing)}。")


def collection_layout(config, field_catalog=None):
    paths = [m.target for m in config.mappings if not m.use_target_default]
    bindings = config.target_options.get("collection_sources", {})
    keys = {e.alias or e.name: e.key for e in config.source_entities}
    default = config.detail_entity
    if not bindings and len({c for p in paths for c in assembler.collections(p)}) == 1:
        entity = detail_source(config)
        default = entity.alias or entity.name
    wire_paths = None
    if field_catalog is not None and config.target_type in OBSERVED_TASK_FORMS:
        wire_paths = {f["path"].casefold(): f["path"] for f in field_catalog.get("fields", [])
                      if f.get("path") and f.get("mapping_supported")}
    return assembler.compile_layout(paths, bindings, keys, default_source=default, wire_paths=wire_paths)


def detail_source(config: IntegrationConfig):
    """Explicit row identity for detail plus arbitrary lookup joins; no inferred deduplication."""
    if config.detail_entity:
        return next(entity for entity in config.source_entities
                    if (entity.alias or entity.name) == config.detail_entity)
    if len(config.source_entities) > 2:
        raise ValueError("多实体报文必须明确选择报文明细实体，不能猜测哪个关联实体代表明细行。")
    # Preserve the first skeleton's one-entity / header-detail configuration semantics.
    return config.source_entities[-1]


def _identity_column(config):
    from .org_routing import MASTER_TYPES

    # A routed master is identified by its JEV binding, never by the old NX header.
    if config.target_options.get("org_routes") and config.target_type in MASTER_TYPES:
        return None
    # A mixed NX count can create two documents. Never use one direction's
    # bound document ID as the other direction's update/delete target.
    if config.target_type in {"stock_gain", "stock_loss"}:
        return (config.target_options.get("action_options") or {}).get("stock_fid_column", "kdCode")
    return "kdCode"


def identity_source(config):
    """Keep the task's selection predicate, not Save-only joins or expressions."""
    root = config.source_entities[0]
    prefix = (root.alias or root.name) + "."
    refs = {ref for node in config.filters for ref in field_references(node)}
    root_only = (all(ref.startswith(prefix) for ref in refs)
                 and not (config.target_options.get("shared_context") or {}).get("variables"))
    # Only this ephemeral read projection has no write mappings. The published
    # task stays enabled and is checked again immediately before dispatch.
    return replace(config, enabled=False, status="draft", mappings=[], detail_entity="",
                   source_entities=[root] if root_only else config.source_entities,
                   joins=[] if root_only else config.joins,
                   target_actions=["Save"], target_options={k: v for k, v in config.target_options.items() if k not in {"push", "business_parameters", "collection_sources"}})


def build_read_plan(config: IntegrationConfig, metadata: dict[str, list[dict]], *, limit: int = 50,
                    record_key: Any = None, after_key: Any = None, row_limit: int | None = None,
                    read_identity: bool = False, source_window: SourceWindow | None = None) -> ReadPlan:
    config.validate()
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("预览上限必须为 1~200 行。")
    if row_limit is not None:
        if type(row_limit) is not int or not 1 <= row_limit <= 5000:
            raise ValueError("单页来源读取上限必须为 1~5000 行。")
        limit = row_limit
    if record_key is not None and after_key is not None:
        raise ValueError("指定单据主键与分页游标不能同时使用。")
    entities = {entity.alias or entity.name: entity for entity in config.source_entities}
    known: dict[str, str] = {}
    field_types: dict[str, str] = {}
    sql_types = SQL_FIELD_TYPES
    bare: dict[str, list[str]] = {}
    fields: set[str] = set()
    for alias, entity in entities.items():
        if entity.kind not in {"table", "view"}:
            raise ValueError("当前只读预览适配器仅支持表和视图。")
        columns = metadata.get(alias, [])
        if not columns:
            raise ValueError(f"来源实体不存在或无字段权限：{alias}")
        for column in columns:
            name = column["name"]
            qualified = f"{alias}.{name}"
            known[qualified] = f"{identifier(alias)}.{identifier(name)}"
            field_types[qualified] = sql_types.get(column.get("type", "").lower(), "unknown")
            bare.setdefault(name, []).append(qualified)
        if not entity.key:
            raise ValueError(f"来源实体必须配置唯一键以稳定预览：{alias}")
        for name in (entity.key, entity.version_column):
            if name:
                qualified = f"{alias}.{name}"
                if qualified not in known:
                    raise ValueError(f"来源记录唯一键/变更检测字段不存在：{qualified}")
                fields.add(qualified)
    references = {key: key for key in known}
    references.update({key: values[0] for key, values in bare.items() if len(values) == 1})
    expressions = [*config.filters, *(mapping.expression for mapping in config.mappings
                                     if not mapping.use_target_default)]
    for node in expressions:
        for ref in field_references(node):
            if ref not in references:
                raise ValueError(f"字段不存在或同名歧义，请使用别名.字段：{ref}")
            fields.add(references[ref])
    expression_types = {ref: field_types[qualified] for ref, qualified in references.items()}
    variable_types = shared_variable_types(config.target_options.get("shared_context"))
    for node in config.filters:
        if resolve_type(node, expression_types, variable_types) != "boolean":
            raise ValueError("筛选表达式必须返回布尔值。")
    for mapping in config.mappings:
        if mapping.use_target_default:
            continue
        actual = resolve_type(mapping.expression, expression_types, variable_types)
        expected = "number" if mapping.target_type in {"integer", "decimal"} else mapping.target_type
        if actual != expected and not (actual == "null" and not mapping.required):
            raise ValueError(f"目标 {mapping.target} 类型不匹配：来源 {actual}，目标 {expected}。")
    root = next(iter(entities))
    first = entities[root]
    sql_from = f"{identifier(first.schema)}.{identifier(first.name)} AS {identifier(root)}"
    joined = {root}
    for join in config.joins:
        if join.left_entity not in joined or join.right_entity in joined:
            raise ValueError("关联必须按已有左实体 → 新右实体排列，不能循环或重复。")
        left, right = f"{join.left_entity}.{join.left_field}", f"{join.right_entity}.{join.right_field}"
        if left not in known or right not in known:
            raise ValueError("关联字段不在来源元数据中。")
        if field_types[left] == "unknown" or field_types[left] != field_types[right]:
            raise ValueError(f"关联字段类型不兼容：{left} 与 {right}；禁止依赖数据库隐式转换。")
        entity = entities[join.right_entity]
        sql_from += (f" {join.join_type.upper()} JOIN {identifier(entity.schema)}.{identifier(entity.name)}"
                     f" AS {identifier(join.right_entity)} ON {known[left]} = {known[right]}")
        joined.add(join.right_entity)
    if joined != set(entities):
        raise ValueError("存在未关联实体，禁止隐式笛卡尔积。")
    if read_identity:
        # Never take the current document identity from a joined reference table.
        aliases = {branch.source for path, branch in collection_layout(config).items() if path}
        if config.target_options.get("org_routes") and any(m.target in entry_links.PATHS for m in config.mappings):
            upstream = [m.expression for m in config.mappings if m.target == entry_links.PREFIX + entry_links.ENTITY + "_FSBillId"]
            if len(upstream) != 1 or upstream[0].kind != "field" or "." not in str(upstream[0].value):
                raise ValueError("关联入库必须从上游采购订单主表直接读取 kdCode。")
            owner, column = upstream[0].value.rsplit(".", 1)
            orgs = [col["name"] for col in metadata.get(owner, []) if col["name"].casefold() == "orgid"]
            if owner == root or column.casefold() != "kdcode" or len(orgs) != 1:
                raise ValueError("无法核对上游采购订单的 orgID 和 kdCode。")
            fields.add(f"{owner}.{orgs[0]}")
        for alias in aliases | {root}:
            names = {"kdentryid"} if alias in aliases else set()
            if alias == root:
                names.add("recordid")
                column = _identity_column(config)
                if column:
                    names.add(column.casefold())
                if column and config.target_options.get("org_routes"):
                    names.add("orgid")
            fields.update(f"{alias}.{col['name']}" for col in metadata[alias]
                          if col["name"].casefold() in names)
    ordered = tuple(sorted(fields))
    select = ", ".join(f"{known[key]} AS [c{index}]" for index, key in enumerate(ordered))
    order = ", ".join(known[f"{alias}.{entity.key}"] for alias, entity in entities.items())
    where = ""
    params = ()
    selected_key = record_key if record_key is not None else after_key
    if selected_key is not None:
        key_type = next(column["type"].lower() for column in metadata[root] if column["name"] == first.key)
        if key_type in {"int", "bigint", "smallint", "tinyint", "decimal", "numeric"}:
            numeric = number(selected_key)
            if key_type in {"int", "bigint", "smallint", "tinyint"} and numeric != int(numeric):
                raise ValueError("来源唯一键为整数，预览键不能为小数。")
        elif key_type in {"varchar", "nvarchar", "char", "nchar", "uniqueidentifier"}:
            if not isinstance(selected_key, str):
                raise ValueError("文本唯一键需要使用单引号或双引号。")
        else:
            raise ValueError("当前按键预览仅支持文本或数字唯一键。")
        operator = "=" if record_key is not None else ">"
        where = f" WHERE {known[f'{root}.{first.key}']} {operator} %s"
        params = (selected_key,)
    if source_window:
        terms, values = source_window.predicates(root, metadata[root])
        if terms:
            where += (" AND " if where else " WHERE ") + " AND ".join(terms)
            params += values
    return ReadPlan(f"SELECT TOP ({limit + 1}) {select} FROM {sql_from}{where} ORDER BY {order}",
                    ordered, references, limit, params)


def target_value(value: Any, kind: str, *, required: bool, preserve_decimals: bool = False) -> Any:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ValueError("必填值为空。")
        return None
    if kind == "text":
        if not isinstance(value, str):
            raise ValueError("文本目标必须使用文本值。")
        return value
    if kind in {"decimal", "integer"}:
        numeric = number(value)
        if kind == "integer":
            if numeric != int(numeric):
                raise ValueError("非整数不能回填到整数目标，请显式取整。")
            return int(numeric)
        if preserve_decimals:
            return numeric  # read-only comparison must not round through a Save JSON float
        result = float(numeric)
        if number(result) != numeric:
            raise ValueError("数值超出 JSON 数字安全精度，禁止静默损失精度。")
        return result
    if kind == "boolean":
        return boolean(value)
    if kind == "date" and type(value) is date:
        return value.isoformat()
    if kind == "datetime" and isinstance(value, datetime):
        return value.isoformat()
    raise ValueError("目标类型不匹配；文本日期请显式使用日期函数，日期时间转日期请显式截取。")


def _preview_value(value: Any) -> Any:
    """Return a JSON-safe source value without changing the mapping evaluator input."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _source_preview_row(row: dict, plan: ReadPlan) -> dict:
    return {
        field: _preview_value(row.get(field))
        for field in plan.fields
    }


def preview_rows(config: IntegrationConfig, plan: ReadPlan, rows: list[dict], *, now: datetime | None = None,
                 evaluation_id: str = "preview", preserve_decimals: bool = False, unit_snapshot=None, field_catalog=None, organizations=None, operation=None) -> dict:
    """A bounded sample is never a dispatch authorization or full-data validation."""
    if operation not in IDENTITY_ONLY:
        if config.target_type in OBSERVED_TASK_FORMS and field_catalog is None:
            raise ValueError("此目标组装要求当前账套的字段及操作目录，不能使用历史草稿代替。")
        validate_target(config, field_catalog=field_catalog)
    # Only target-operation interface requirements are JEV-side value blockers.
    # Business-required, recommended and ordinary optional fields are assembled
    # as-is and are validated by Kingdee during Save/Submit/Audit.
    required_paths = {str(field.get("path")).casefold() for field in (field_catalog or {}).get("fields", [])
                      if field.get("path") and (field.get("requirement", {}).get("hard_required") is True
                                                  or field.get("requirement", {}).get("level") == "interface_required")}
    clock = now or datetime.now().astimezone()
    variables = {"当前日期": clock.date(), "当前日期时间": clock, "当前时间": clock.time(),
                 "当前执行批次号": evaluation_id, "当前配置编号": config.id, "上次成功执行时间": None}
    variables.update(parameter_values_for_preview(config, field_catalog, organizations))
    if unit_snapshot is not None:
        from jev_workspace.core.integrations.kingdee.unit_resolution import UnitSnapshot
        if not isinstance(unit_snapshot, UnitSnapshot) or unit_snapshot.account_id != config.target_account:
            raise ValueError("单位目录与任务目标账套不一致，禁止预览/投递。")
        variables["_kingdee_unit_snapshot"] = unit_snapshot
    result: dict = {
        "mode": "preview_only", "status": "empty", "target_written": False,
        "dispatch_allowed": False, "config_id": config.id, "target_account": config.target_account,
        "target_actions": list(config.target_actions),
        "source_count": min(len(rows), plan.limit), "matched_count": 0,
        "truncated": len(rows) > plan.limit, "source_fields": list(plan.fields),
        "source_rows": [{"fields": _source_preview_row(row, plan), "matched": False}
                        for row in rows[:plan.limit]],
        "documents": [], "target_operations": [], "errors": [], "issues": [],
        "warnings": ["仅对限量来源样本在本地执行筛选；无匹配不代表数据库中不存在匹配记录。",
                     "字段存在、报文组装与目标业务校验是不同结论；预览通过不代表目标保存、提交或审核通过。"],
    }
    if result["truncated"]:
        result["status"] = "blocked"
        message = "来源样本超过上限，可能截断单据明细；已停止生成目标报文。"
        result["errors"].append(message)
        result["issues"].append({"code": "source_sample_limit", "stage": "source_validation", "message": message})
        return result
    layout = collection_layout(config, field_catalog) if operation not in IDENTITY_ONLY else assembler.compile_layout([], {}, {})
    omit_empty = {f["path"].casefold() for f in (field_catalog or {}).get("fields", [])
                  if f.get("path") and f.get("dimension_key")}
    mappings = {m.target: m for m in config.mappings}
    root = config.source_entities[0]
    root_key = f"{root.alias or root.name}.{root.key}"
    dispatch = operation is not None
    identity_only = operation in IDENTITY_ONLY
    identity_columns = {f.casefold(): f for f in plan.fields} if dispatch else {}
    def identity_field(entity, name):
        return identity_columns.get(f"{entity.alias or entity.name}.{name}".casefold()) if entity else None
    column = _identity_column(config)
    kd_code = identity_field(root, column) if column else None
    if dispatch and not kd_code and config.target_type in {"stock_gain", "stock_loss"}:
        raise ValueError(f"第一步目标内码来源列不存在：{root.alias or root.name}.{_identity_column(config)}。请核对盘点回填字段。")
    record_id = identity_field(root, "RecordID")
    org_column = identity_field(root, "orgID") if column and config.target_options.get("org_routes") else None
    upstream_org = None
    if org_column and operation not in IDENTITY_ONLY:
        for mapping in config.mappings:
            if mapping.target == entry_links.PREFIX + entry_links.ENTITY + "_FSBillId":
                owner = str(mapping.expression.value).rsplit(".", 1)[0]
                upstream_org = identity_columns.get(f"{owner}.orgid".casefold())
                if not upstream_org:
                    raise ValueError("无法核对上游采购订单组织。")
    id_columns = {path: identity_columns.get(f"{branch.source}.kdEntryID".casefold())
                  for path, branch in layout.items() if path}
    groups: dict[Any, dict] = {}
    for index, row in enumerate(rows, 1):
        try:
            result["source_rows"][index - 1]["source_key"] = _preview_value(row.get(root_key))
            fields = {ref: row[qualified] for ref, qualified in plan.references.items() if qualified in row}
            row_variables = evaluate_shared_context(config.target_options.get("shared_context"), fields, variables)
            rejected = next((node for node in config.filters if not boolean(evaluate(node, fields, row_variables))), None)
            if rejected is not None:
                if dispatch and "filter_miss" not in result:
                    result["filter_miss"] = {"expression": format_expression(rejected), "row": index,
                                             "values": {ref: _preview_value(fields.get(ref))
                                                        for ref in sorted(field_references(rejected))}}
                continue
            if upstream_org and (not row.get(upstream_org) or row[upstream_org] != row.get(org_column)):
                raise ValueError("上游采购订单组织与当前入库单不一致，禁止跨账套关联。")
            result["matched_count"] += 1
            result["source_rows"][index - 1]["matched"] = True
            key = row.get(root_key)
            if key is None:
                raise ValueError("主实体唯一键为空，不能将孤立明细组装成单据。")

            def project(path, fields=fields, row_variables=row_variables):
                mapping = mappings[path]
                try:
                    return target_value(evaluate(mapping.expression, fields, row_variables), mapping.target_type,
                                         # Business-required/nullability validation belongs to the
                                         # target operation. Only confirmed interface-required paths
                                         # are blocked before dispatch.
                                         required=mapping.target.casefold() in required_paths,
                                         preserve_decimals=preserve_decimals)
                except ValueError as error:
                    raise ValueError(f"目标 {mapping.target}：{error}") from error

            group = groups.setdefault(key, {"node": None, "fid": row.get(kd_code), "record_id": row.get(record_id)})
            if dispatch and (row.get(kd_code), row.get(record_id)) != (group["fid"], group["record_id"]):
                keys = f"RecordID 或 {column}" if column else "RecordID"
                raise ValueError(f"来源 {root_key}={key} 匹配多个 {keys}，请核对主表唯一键。")
            if org_column and group.setdefault("org_code", row.get(org_column)) != row.get(org_column):
                raise ValueError("单据来源存在多种 orgID。")
            group["node"] = assembler.append_row(group["node"], layout, row, project, index, id_columns,
                                                  result["warnings"], f"{root_key}={key}", omit_empty=omit_empty)
        except ValueError as error:
            message = f"样本第 {index} 行：{error}"
            result["errors"].append(message)
            result["issues"].append({"code": "source_row_invalid", "stage": "source_validation", "row": index, "message": message})
    if result["errors"]:
        result["status"] = "failed"
        return result
    for key, group in groups.items():
        data, identities = group["node"].render(layout, id_columns)
        if not identity_only and config.target_type in OBSERVED_TASK_FORMS and not data.get("Model"):
            result["status"] = "failed"
            result["documents"].clear()
            message = f"来源 {root_key}={key} 未生成任何目标字段，不能发送空 Model。"
            result["errors"].append(message)
            result["issues"].append({"code": "empty_target_model", "stage": "source_validation", "message": message})
            return result
        if not identity_only and config.target_system == "kingdee" and config.target_type != "material_group":
            apply_save_options(data, config.target_options.get("action_options") or {})
        result["documents"].append({"source_key": str(key), "data": data})
        if dispatch:
            result["documents"][-1]["identity"] = {
                "field": kd_code, "fid": group["fid"], "record_id": group["record_id"],
                **({"org_code": group.get("org_code")} if org_column else {}),
                "entry_field": None, "entries": [], "path": "",
                **({"collections": identities} if len(layout) > 2 else (identities[0] if identities else {})),
            }
    if result["documents"]:
        result["status"] = "sample_validated"
    return result


def preview_page(config: IntegrationConfig, plan: ReadPlan, rows: list[dict], *,
                 document_limit: int = 20, now: datetime | None = None, evaluation_id: str = "preview",
                 preserve_decimals: bool = False, unit_snapshot=None, field_catalog=None, organizations=None, operation=None) -> dict:
    """Consume only complete root-key groups; a keyset cursor never skips a partial document.

    SQL orders by root key then entity keys. The extra row proves whether the
    last group in the read window is complete. Any source mutation between
    page calls is outside this diagnostic preview's snapshot guarantees.
    """
    if operation not in IDENTITY_ONLY:
        validate_target(config, field_catalog=field_catalog)
    if type(document_limit) is not int or not 1 <= document_limit <= 100:
        raise ValueError("单页单据数必须为 1~100。")
    root = config.source_entities[0]
    root_key = f"{root.alias or root.name}.{root.key}"
    overflow = len(rows) > plan.limit
    window = rows[:plan.limit]
    groups: list[tuple[Any, list[dict]]] = []
    seen: set[Any] = set()
    boundary_error = ""
    for row in window:
        key = row.get(root_key)
        if key is None:
            boundary_error = "主实体唯一键为空；RIGHT JOIN 孤立行不能作为单据分页。"
            break
        if not groups or key != groups[-1][0]:
            if key in seen:
                boundary_error = "来源行未按唯一键连续分组，不能确定完整单据边界。"
                break
            seen.add(key)
            groups.append((key, []))
        groups[-1][1].append(row)
    deferred_partial = False
    # The next page starts after the last COMPLETE group, so the partial group
    # is read again from its beginning rather than skipped by the cursor.
    if not boundary_error and overflow and groups and rows[plan.limit].get(root_key) == groups[-1][0]:
        groups.pop()
        deferred_partial = True
    selected_groups = groups[:document_limit]
    selected = [row for _, group in selected_groups for row in group]
    result = preview_rows(config, replace(plan, limit=max(len(selected), 1)), selected, now=now, evaluation_id=evaluation_id,
                          preserve_decimals=preserve_decimals, unit_snapshot=unit_snapshot, field_catalog=field_catalog, organizations=organizations, operation=operation)
    has_more = overflow or len(groups) > document_limit
    if boundary_error or (overflow and not selected_groups):
        result.update(status="blocked", documents=[], matched_count=0)
        message = boundary_error or "单张单据超过单页行数上限，无法证明明细完整；请按主键检查或调整来源视图。"
        result["errors"].append(message)
        result["issues"].append({"code": "source_document_boundary", "stage": "source_validation", "message": message})
    can_continue = bool(selected_groups) and has_more and result["status"] in {"sample_validated", "empty"}
    result.update(
        source_document_count=len(selected_groups), source_count=len(selected),
        read_count=min(len(rows), plan.limit + 1), read_window_limit=plan.limit,
        document_limit=document_limit, has_more=has_more,
        next_key=selected_groups[-1][0] if can_continue else None,
        partial_document_deferred=deferred_partial, truncated=False,
        pagination_scope="independent_read_per_page",
    )
    result["warnings"][0] = "按完整单据分页读取，再本地筛选；本页无匹配不代表后续页无匹配。"
    result["warnings"].append("跨页不是冻结快照；来源变更后应重新预览，不能将本预览直接用于正式投递。")
    return result
