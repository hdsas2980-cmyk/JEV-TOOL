"""Read-only source dependency review; never invent or erase business references."""

from __future__ import annotations

from jev_workspace.core.integrations.configuration import ExpressionNode
from jev_workspace.core.integrations.expression import infer_type, parse_expression
from jev_workspace.core.integrations.expression_catalog import VARIABLES


def dependency_review(config: dict) -> dict:
    def malformed(message):
        return {
            "shared_nodes": {},
            "issues": [{"step": "basic", "field": "configuration", "message": message}],
            "target_written": False,
            "source_fields": [],
        }

    for name in ("source_entities", "mappings", "filters", "joins"):
        value = config.get(name) or []
        if not isinstance(value, list) or any(
            not isinstance(row, dict) for row in value
        ):
            return malformed(f"{name} 必须为配置对象列表，不能跳过检查。")
    if config.get("target_options") is not None and not isinstance(
        config["target_options"], dict
    ):
        return malformed("任务选项必须为对象。")
    options = config.get("target_options") or {}
    for name in (
        "shared_context",
        "action_parameters",
        "action_options",
        "business_parameters",
        "route_review",
        "yp_review",
    ):
        if options.get(name) is not None and not isinstance(options[name], dict):
            return malformed(f"{name} 必须为配置对象，不能跳过检查。")
    parameters = options.get("business_parameters") or {}
    if any(not isinstance(value, dict) for value in parameters.values()):
        return malformed("业务参数分组必须为配置对象。")
    context = options.get("shared_context") or {}
    if not isinstance(context, dict):
        return malformed("共享配置必须为对象。")
    shared = context.get("variables") or {}
    constants = context.get("constants") or {}
    if (
        not isinstance(shared, dict)
        or not isinstance(constants, dict)
        or any(
            not isinstance(item, dict)
            for item in (*shared.values(), *constants.values())
        )
    ):
        return malformed("共享常量或变量格式不正确，请通过共享值编辑器修正。")
    nodes, issues = {}, []
    if len(shared) > 200:
        return {
            "shared_nodes": {},
            "issues": [
                {
                    "step": "basic",
                    "field": "shared_context",
                    "message": "共享变量超过200项，请拆分任务。",
                }
            ],
            "target_written": False,
            "source_fields": [],
        }
    source_fields = set()
    aliases = {
        str(e.get("alias") or e.get("name") or "").casefold()
        for e in config.get("source_entities") or []
    }
    known_variables = {v.name for v in VARIABLES} | {
        f"任务.{name}" for name in constants
    }

    def add(step, key, message):
        item = {"step": step, "field": key, "message": message}
        if item not in issues:
            issues.append(item)

    for name, item in shared.items():
        try:
            text = str(item.get("expression", "")).strip()
            if not text or len(text) > 20000:
                raise ValueError("表达式不能为空或超过20000字")
            nodes[name] = parse_expression(text).to_dict()
        except (ValueError, TypeError, KeyError) as error:
            add("basic", "shared_context", f"共享变量 {name} 无法解析：{error}")

    def walk(node, step, key, label, stack=()):
        if not isinstance(node, dict):
            add(step, key, f"{label} 表达式节点格式无效，不能跳过检查。")
            return
        kind, value = node.get("kind"), str(node.get("value") or "")
        if not isinstance(kind, str) or kind not in ExpressionNode.KINDS:
            add(step, key, f"{label} 含不支持的表达式节点：{kind or '未指定'}。")
        args = node.get("args", [])
        if not isinstance(args, list):
            add(step, key, f"{label} 的表达式参数必须为列表。")
            args = []
        if kind == "field":
            if value and "." in value and value.split(".", 1)[0].casefold() in aliases:
                alias, field_name = value.split(".", 1)
                if field_name:
                    source_fields.add((alias.casefold(), field_name.casefold()))
            else:
                add(
                    step,
                    key,
                    f"{label} 引用失效来源字段：{value or '未选择'}。请重新选择，不会忽略。",
                )
        if kind == "variable" and value not in known_variables:
            name = value.removeprefix("任务.") if value.startswith("任务.") else value
            if name in stack:
                add(
                    step,
                    key,
                    f"{label} 存在共享变量循环引用：{' → '.join((*stack, name))}。",
                )
            elif name not in shared:
                add(step, key, f"{label} 引用了未定义变量：{value}。")
            elif name in nodes:
                walk(nodes[name], step, key, label, (*stack, name))
            else:
                add(step, key, f"{label} 使用了无法解析的共享变量：{name}。")
        for child in args:
            walk(child, step, key, label, stack)

    for name, node in nodes.items():
        walk(node, "basic", "shared_context", f"共享变量 {name}", (name,))
    for i, row in enumerate(config.get("mappings") or []):
        if row.get("use_target_default"):
            continue
        walk(row.get("expression"), "mapping", f"map-{i}", f"第{i + 1}行填充")
    for node in config.get("filters") or []:
        walk(node, "filters", "filter", "筛选条件")
        # Syntax alone is not a valid WHERE predicate. Reuse domain typing; fields
        # still need live metadata/value validation during source preflight.
        try:
            types = {f"任务.{name}": ("number" if item.get("type") in {"integer", "decimal"} else item.get("type", "unknown"))
                     for name, item in {**constants, **shared}.items()}
            result_type = infer_type(ExpressionNode.from_dict(node), types)
            if result_type not in {"boolean", "unknown"}:
                add("filters", "filter", f"筛选条件返回 {result_type}，必须返回布尔值；语法通过不能代替筛选校验。")
        except (ValueError, TypeError, AttributeError):
            add("filters", "filter", "筛选条件节点无效，无法校验返回类型。")

    # Scan every source-dependent option (including nested future action parameters).
    # Expression ASTs are walked as ASTs; scalar strings are treated as fields only
    # when their property name makes that contract explicit.
    def scan_option_dependencies(value, path=()):
        if isinstance(value, dict):
            kind = value.get("kind")
            if isinstance(kind, str) and kind in ExpressionNode.KINDS and ("value" in value or "args" in value):
                walk(value, "basic", "target_options/" + "/".join(path), "配置表达式")
                return
            for key, child in value.items():
                child_path = (*path, str(key))
                key_name = str(key).casefold()
                if key_name.endswith("_source_field") or key_name in {
                    "source_field",
                }:
                    if isinstance(child, str) and child.strip():
                        walk(
                            {"kind": "field", "value": child},
                            "basic",
                            "target_options/" + "/".join(child_path),
                            f"来源参数 {'.'.join(child_path)}",
                        )
                    elif isinstance(child, list):
                        for index, field_value in enumerate(child):
                            if isinstance(field_value, str) and field_value.strip():
                                walk(
                                    {"kind": "field", "value": field_value},
                                    "basic",
                                    "target_options/"
                                    + "/".join((*child_path, str(index))),
                                    f"来源参数 {'.'.join(child_path)}",
                                )
                    continue
                scan_option_dependencies(child, child_path)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                scan_option_dependencies(child, (*path, str(index)))

    for option_name in ("action_parameters", "action_options"):
        option_value = options.get(option_name)
        if option_value is not None:
            scan_option_dependencies(option_value, (option_name,))
    for group, entries in parameters.items():
        for key, value in entries.items():
            if value and (
                key.endswith("_source_field")
                or (group == "source" and key == "business_field")
            ):
                walk(
                    {"kind": "field", "value": value},
                    "basic",
                    f"target_options/business_parameters/{group}/{key}",
                    (
                        "业务编号字段（当前业务参数 business_parameters.source.business_field）"
                        if group == "source" and key == "business_field"
                        else f"业务参数 {group}.{key}"
                    ),
                )
    return {
        "shared_nodes": nodes,
        "issues": issues,
        "target_written": False,
        "source_fields": sorted([list(item) for item in source_fields]),
    }


def trigger_configuration_review(config: dict) -> list[str]:
    """Check trigger input and stable record identity as separate concerns."""
    options = config.get("target_options") or {}
    selector = options.get("trigger_selector")
    if selector not in {"record_id", "business_no"}:
        return ["请先选择触发参数类型：RecordID 或业务编号。"]
    entities = config.get("source_entities") or []
    root = entities[0] if entities and isinstance(entities[0], dict) else {}
    if not str(root.get("key") or "").strip():
        return [
            "来源主表尚未配置记录唯一键；触发字段找到记录后仍须用该键稳定读取，不能启用。"
        ]
    for entity in entities[1:]:
        if not isinstance(entity, dict) or not str(entity.get("key") or "").strip():
            label = entity.get("name") if isinstance(entity, dict) else "(未命名)"
            return [f"来源实体 {label} 尚未配置记录唯一键；明细和关联表同样须配置，不能预检或启用。"]
    if selector == "business_no":
        parameters = options.get("business_parameters") or {}
        source_parameters = parameters.get("source") or {}
        business_field = source_parameters.get("business_field")
        if not isinstance(business_field, str) or not business_field.strip():
            return [
                "触发参数类型选择了业务编号，但没有配置业务编号字段；请先在第一步选择来源主表字段。"
            ]
        root_alias = str(root.get("alias") or root.get("name") or "").casefold()
        if "." not in business_field:
            return ["业务编号字段必须使用“来源别名.字段名”格式。"]
        selected_alias = business_field.rsplit(".", 1)[0].casefold()
        if selected_alias != root_alias:
            return ["业务编号字段必须来自来源主表，不能选择明细表或关联表字段。"]
    return []


def source_catalog_review(config: dict, source_service) -> list[str]:
    """Compare every configured SQL entity/column dependency with live read-only metadata."""
    errors = []
    source_id = str(config.get("source_id") or "")
    try:
        source = next(
            (item for item in source_service.sources() if item.get("id") == source_id),
            None,
        )
    except Exception:  # noqa: BLE001
        return ["无法读取来源连接配置，请检查工作台配置存储后重试。"]
    if source is None:
        return ["来源连接不存在，不能启用。"]
    if (
        str(source.get("database") or "").casefold()
        != str(config.get("source_database") or "").casefold()
    ):
        return ["任务来源库与所选来源连接的数据库不一致，不能启用。"]
    if not source.get("password_saved"):
        return ["来源连接未保存只读凭据，不能读取实时目录或启用任务。"]

    entities = config.get("source_entities") or []
    options = config.get("target_options") or {}
    selector = options.get("trigger_selector")
    source_parameters = (options.get("business_parameters") or {}).get("source") or {}
    business_path = str(source_parameters.get("business_field") or "").strip()
    entity_by_alias = {}
    table_rows = None
    try:
        table_rows = source_service.tables(source_id)
    except Exception:  # noqa: BLE001
        return [
            "无法读取来源表/视图目录；请在来源连接中测试连接并确认只读账号有目录读取权限。"
        ]
    for entity_index, entity in enumerate(entities):
        kind = str(entity.get("kind") or "")
        if kind not in {"table", "view"}:
            errors.append(
                f"来源实体 {entity.get('name') or '(未命名)'} 的类型不支持实时SQL目录校验，不能启用。"
            )
            continue
        schema, name = str(entity.get("schema") or ""), str(entity.get("name") or "")
        found = any(
            str(row.get("schema") or "").casefold() == schema.casefold()
            and str(row.get("table") or "").casefold() == name.casefold()
            and str(row.get("kind") or "").casefold() == kind.casefold()
            for row in table_rows
        )
        label = f"{schema}.{name}"
        if not found:
            errors.append(
                f"来源{'表' if kind == 'table' else '视图'} {label} 已不存在或类型已变化，不能启用。"
            )
            continue
        try:
            columns = source_service.columns(source_id, schema, name)
        except Exception:  # noqa: BLE001
            errors.append(
                f"无法读取来源实体 {label} 的字段目录；请检查连接和只读目录权限。"
            )
            continue
        column_names = {str(column.get("name") or "").casefold() for column in columns}
        alias = str(entity.get("alias") or entity.get("name") or "").casefold()
        entity_by_alias[alias] = (entity, column_names)
        if options.get("org_routes") and config.get("target_type") in {"purchase_order", "purchase_in_stock"}:
            if entity_index == 0 and not {"orgid", "kdcode"} <= column_names:
                errors.append(f"按组织投递主表 {label} 必须同时具备 orgID、kdCode。")
            if alias == (config.get("detail_entity") or "").casefold() and "kdentryid" not in column_names:
                errors.append(f"按组织投递明细 {label} 缺少 kdEntryID。")
        configured_key = str(entity.get("key") or "").strip()
        if not configured_key:
            errors.append(
                f"来源实体 {label} 尚未配置记录唯一键；稳定读取和去重依赖该字段，不能启用。"
            )
        elif kind == "table":
            try:
                candidates = source_service.key_candidates(source_id, schema, name)
            except Exception:  # noqa: BLE001
                errors.append(
                    f"无法核实来源表 {label} 的主键/唯一索引；请检查目录读取权限，不能启用。"
                )
            else:
                single_keys = {
                    str(candidate.get("columns") or "").strip().casefold()
                    for candidate in candidates
                    if "," not in str(candidate.get("columns") or "")
                    and (candidate.get("is_primary_key") or candidate.get("is_unique"))
                }
                if configured_key.casefold() not in single_keys:
                    errors.append(
                        f"来源表 {label} 的记录唯一键 {configured_key} 不是单字段主键或唯一索引；"
                        "请从实时唯一键目录重新选择，不能启用。"
                    )
        for role, field_name in (
            ("记录唯一键", entity.get("key")),
            ("变更检测", entity.get("version_column")),
        ):
            if field_name and str(field_name).casefold() not in column_names:
                errors.append(
                    f"来源实体 {label} 的{role}字段 {field_name} 已不存在，不能启用。"
                )
        if entity_index == 0 and selector == "record_id" and "recordid" not in column_names:
            errors.append(
                f"触发参数类型为 RecordID，但来源主表 {label} 不存在 RecordID 字段；"
                "请选择业务编号触发，或修正来源主表。"
            )
        if entity_index == 0 and selector == "business_no" and business_path:
            if "." not in business_path:
                errors.append("业务编号字段必须使用“来源别名.字段名”格式，不能启用。")
            else:
                business_alias, business_field = business_path.rsplit(".", 1)
                if business_alias.casefold() != alias:
                    errors.append(
                        f"业务编号字段必须来自来源主表 {alias}；当前选择 {business_path}，不能启用。"
                    )
                elif business_field.casefold() not in column_names:
                    errors.append(
                        f"来源主表 {label} 的业务编号字段 {business_field} 已不存在，不能启用。"
                    )

    for join in config.get("joins") or []:
        for side in ("left", "right"):
            alias = str(join.get(f"{side}_entity") or "").casefold()
            field_name = str(join.get(f"{side}_field") or "")
            entity_data = entity_by_alias.get(alias)
            if entity_data and field_name.casefold() not in entity_data[1]:
                errors.append(f"多表关联字段 {alias}.{field_name} 已不存在，不能启用。")

    reviewed = dependency_review(config)
    for alias, field_name in reviewed.get("source_fields", []):
        entity_data = entity_by_alias.get(alias)
        if entity_data and field_name not in entity_data[1]:
            errors.append(
                f"任务表达式引用的来源字段 {alias}.{field_name} 已不存在，不能启用。"
            )
    return list(dict.fromkeys(errors))


class ConfigurationReviewError(ValueError):
    """Only controlled, credential-free review explanations."""


def confirmation_binding(value: dict) -> dict:
    """Return the business-significant configuration reviewed by an owner."""
    options = value.get("target_options") or {}
    route = options.get("route_review") or {}
    return {
        "source_id": value.get("source_id"),
        "source_database": value.get("source_database"),
        "source_entities": value.get("source_entities"),
        "joins": value.get("joins"),
        "detail_entity": value.get("detail_entity"),
        **({"org_routes": options["org_routes"]} if options.get("org_routes") else {}),
        **({"collection_sources": options["collection_sources"].copy()} if isinstance(options.get("collection_sources"), dict) and options["collection_sources"] else {}),
        "filters": value.get("filters"),
        "mappings": [
            {
                "target": row.get("target"),
                "scope": row.get("scope"),
                "expression": row.get("expression"),
                "use_target_default": bool(row.get("use_target_default")),
            }
            for row in value.get("mappings") or []
            if isinstance(row, dict)
        ],
        "target_profile_id": value.get("target_profile_id"),
        "target_account": value.get("target_account"),
        "target_system": value.get("target_system"),
        "target_type": value.get("target_type"),
        "target_actions": value.get("target_actions"),
        "business_parameters": options.get("business_parameters"),
        "route_review": {
            key: route.get(key)
            for key in ("form_id", "bill_type")
        },
        "shared_context": options.get("shared_context"),
        "action_parameters": options.get("action_parameters"),
        "action_options": options.get("action_options"),
        "trigger_selector": options.get("trigger_selector"),
    }


def preserve_confirmation_audit(old: dict | None, proposed: dict) -> dict:
    """Require an explicit current-binding review before clearing business gates."""
    import json
    from copy import deepcopy
    from datetime import UTC, datetime

    result = deepcopy(proposed)
    old = deepcopy(old or {})
    options = result.setdefault("target_options", {})
    route = options.get("route_review")
    if isinstance(route, dict):
        # Task status is the only lifecycle gate. Keep route data only for the
        # target object identifiers required by the adapter.
        route.pop("state", None)
    before = old.get("target_options") or {}
    records = options.get("confirmation_records") or []
    if not isinstance(records, list) or len(records) > 200:
        raise ConfigurationReviewError("业务确认记录必须为列表且不超过200项。")
    key = lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True)
    existing_keys = {key(row.get("item")) for row in records if isinstance(row, dict)}
    for previous in before.get("confirmation_records", []):
        if key(previous.get("item")) not in existing_keys:
            records.append(deepcopy(previous))
    indexed = {}
    old_records = {
        key(row.get("item")): row for row in before.get("confirmation_records", [])
    }
    for row in records:
        if (
            not isinstance(row, dict)
            or "item" not in row
            or type(row.get("confirmed")) is not bool
        ):
            raise ConfigurationReviewError("业务确认记录格式无效。")
        identity = key(row["item"])
        if identity in indexed:
            raise ConfigurationReviewError("同一业务确认项不能重复。")
        evidence = str(row.get("evidence") or "").strip()
        if row["confirmed"] and not evidence:
            raise ConfigurationReviewError("解除业务确认门禁必须逐项填写确认依据。")
        previous = old_records.get(identity, {})
        row.update(evidence=evidence)
        if row["confirmed"]:
            row["confirmed_at"] = (
                previous.get("confirmed_at")
                if previous.get("confirmed") and previous.get("evidence") == evidence
                else datetime.now(UTC).isoformat(timespec="seconds")
            )
            row["confirmed_by"] = "administrator"
        indexed[identity] = row

    pending = options.get("pending_confirmations") or []
    if not isinstance(pending, list):
        raise ConfigurationReviewError("待确认项格式无效，必须为列表。")
    pending_keys = {key(item) for item in pending}
    prior_pending_keys = {
        key(item) for item in before.get("pending_confirmations") or []
    }
    removed_pending_keys = prior_pending_keys - pending_keys
    for identity in removed_pending_keys:
        if not indexed.get(identity, {}).get("confirmed"):
            raise ConfigurationReviewError(
                "待确认项不能直接删除；请在业务确认界面逐项填写依据并确认。"
            )
    for identity, row in indexed.items():
        if row["confirmed"] and identity in pending_keys:
            raise ConfigurationReviewError("同一事项不能同时为已确认和待确认。")
        if not row["confirmed"] and identity not in pending_keys:
            pending.append(deepcopy(row["item"]))
            pending_keys.add(identity)

    current_binding = confirmation_binding(result)
    binding_changed = old is not None and confirmation_binding(old) != current_binding
    marker_matches = options.get("confirmation_review_binding") == current_binding
    newly_confirmed = {
        identity
        for identity, row in indexed.items()
        if row["confirmed"]
        and (
            identity in prior_pending_keys
            or not old_records.get(identity, {}).get("confirmed", False)
        )
    }
    requires_review = (
        binding_changed
        or bool(removed_pending_keys)
        or (old is None and any(row["confirmed"] for row in records))
    )
    if requires_review and not marker_matches:
        invalidated = (
            {identity for identity, row in indexed.items() if row["confirmed"]}
            if binding_changed or old is None
            else newly_confirmed
        )
        for identity in invalidated:
            row = indexed.get(identity)
            if not row or not row.get("confirmed"):
                continue
            row["confirmed"] = False
            row.pop("confirmed_at", None)
            row.pop("confirmed_by", None)
            if identity not in pending_keys:
                pending.append(deepcopy(row["item"]))
                pending_keys.add(identity)
        options.pop("confirmation_review_binding", None)
    elif marker_matches:
        options["confirmation_review_binding"] = current_binding
    elif old is not None and not binding_changed and not newly_confirmed:
        # Backfill a review marker for unchanged legacy confirmations only.
        if any(row["confirmed"] for row in records):
            options["confirmation_review_binding"] = current_binding
        else:
            options.pop("confirmation_review_binding", None)
    else:
        options.pop("confirmation_review_binding", None)

    if records or "confirmation_records" in options:
        options["confirmation_records"] = records
    if pending or "pending_confirmations" in options:
        options["pending_confirmations"] = pending
    return result
