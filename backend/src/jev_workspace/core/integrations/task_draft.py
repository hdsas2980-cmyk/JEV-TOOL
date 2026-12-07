"""Draft-only storage contract: incomplete work is not executable configuration."""
import json
from copy import deepcopy
from dataclasses import asdict


def normalize_task_draft(value: dict) -> dict:
    from .configuration import IntegrationConfig, _config_id

    if not isinstance(value, dict):
        raise ValueError("任务草稿必须为对象。")
    _config_id(value.get("id", ""))
    version = value.get("version", 1)
    if type(version) is not int or version < 1:
        raise ValueError("配置版本必须是正整数。")
    # Keep the canonical representation for complete configurations. Relax only
    # completeness for drafts, never the strict execution/publish model itself.
    raw = deepcopy(value)
    editor = raw.pop("editor_state", {})
    if not isinstance(editor, dict):
        raise ValueError("草稿编辑状态必须为对象。")
    if editor.get("step", "basic") not in {"basic", "source", "filters", "mapping", "preview"}:
        raise ValueError("草稿步骤无效。")
    if not isinstance(editor.get("filter_text", ""), str) or type(editor.get("filter_dirty", False)) is not bool:
        raise ValueError("草稿筛选编辑状态格式无效。")
    editor = {key: editor[key] for key in ("step", "filter_text", "filter_dirty", "filter_ast", "mapping_texts") if key in editor}
    if "filter_ast" in editor and not isinstance(editor["filter_ast"], str):
        raise ValueError("筛选原文绑定格式无效。")
    if "mapping_texts" in editor:
        items = editor["mapping_texts"]
        if not isinstance(items, list) or any(not isinstance(item, dict) or
                set(item) != {"target", "ast", "text"} or
                any(not isinstance(v, str) for v in item.values()) for item in items):
            raise ValueError("映射表达式原文格式无效。")
    for key in ("source_entities", "joins", "filters", "mappings"):
        if not isinstance(raw.get(key, []), list) or any(not isinstance(item, dict) for item in raw.get(key, [])):
            raise ValueError(f"草稿 {key} 必须为对象列表。")
    if not isinstance(raw.get("target_options", {}), dict):
        raise ValueError("目标参数必须为对象。")
    if not isinstance(raw.get("target_actions", []), list) or any(not isinstance(x, str) for x in raw.get("target_actions", [])):
        raise ValueError("目标动作必须为字符串列表。")
    def expression(node, depth=0):
        if depth > 40 or not isinstance(node, dict) or not isinstance(node.get("args", []), list):
            raise ValueError("草稿表达式结构无效或嵌套过深。")
        for child in node.get("args", []):
            expression(child, depth + 1)
    for node in raw.get("filters", []):
        expression(node)
    for row in raw.get("mappings", []):
        expression(row.get("expression", {}))
        for key in ("target", "scope", "target_type"):
            if key in row and not isinstance(row[key], str):
                raise ValueError("草稿映射字段格式无效。")
    for row in raw.get("source_entities", []) + raw.get("joins", []):
        if any(not isinstance(v, str) for v in row.values()):
            raise ValueError("草稿来源与关联字段必须为文本。")
    try:
        result = IntegrationConfig.from_dict(dict(raw, enabled=False, status="saved")).to_dict()
    except ValueError:
        result = asdict(IntegrationConfig(id=raw["id"], name="", target_system="kingdee", target_type="",
                                   source_id="", source_database="", target_account=""))
        for key in result:
            if key in raw:
                if isinstance(result[key], str) and not isinstance(raw[key], str):
                    raise ValueError(f"草稿 {key} 必须为文本。")
                result[key] = raw[key]
        entity_defaults = dict(kind="table", schema="dbo", name="", alias="", key="", version_column="")
        result["source_entities"] = [dict(entity_defaults, **row) for row in result["source_entities"]]
        mapping_defaults = dict(target="", expression={"kind": "field", "value": ""}, scope="header",
                                target_type="text", required=False, use_target_default=False)
        result["mappings"] = [dict(mapping_defaults, **row) for row in result["mappings"]]
    result.update(enabled=False, status="saved", version=version)
    if editor:
        result["editor_state"] = editor
    if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")) > 2_000_000:
        raise ValueError("任务草稿过大，请缩减后保存。")
    return result
