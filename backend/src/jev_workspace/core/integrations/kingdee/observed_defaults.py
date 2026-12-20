"""Source-independent defaults resolved only from one account's observed metadata."""
from __future__ import annotations

from jev_workspace.core.integrations.configuration import ExpressionNode, FieldMapping
from jev_workspace.core.integrations.kingdee.field_projection import (
    project_save_catalog,
)
from jev_workspace.core.integrations.kingdee.inspection import OBJECTS


def observed_default_mapping(kind, metadata, bill_types=(), *, catalog_kind=None):
    """Suggest group field / account-default bill type, never units or organization.

    Callers must fetch metadata and bill_types through the SAME bound account.
    This does not remove pending NX confirmations or authorize Save/Submit/Audit.
    Material has no source-independent data mapping: even its default unit can
    be incompatible with source quantities, so no mapping is returned for it.
    """
    expected_forms = {OBJECTS[kind][0].casefold()} if kind in OBJECTS else set()
    if kind == "production_return":
        expected_forms.add("stk_miscellaneous")
    if kind not in OBJECTS or str(metadata.get("Id", "")).casefold() not in expected_forms:
        raise ValueError("默认值元数据不属于当前目标对象。")
    heads = [e for e in metadata.get("Entrys", []) if e.get("EntityType") == "HeadEntity"]
    if len(heads) != 1:
        raise ValueError("目标表头不唯一，不能选择默认值。")
    if kind in {"customer", "department", "material", "supplier", "warehouse", "unit_group", "unit"}:
        return None
    if kind == "material_group":
        fields = [f for f in heads[0].get("Fields", []) if f.get("GroupFieldTableName")
                  or str(f.get("LookUpObjectFormId") or "").casefold() == "bos_formgroup"]
        if len(fields) != 1:
            raise ValueError("目标分组字段不存在或不唯一，不能自动选择分组参数。")
        path, value = "GroupFieldKey", fields[0]["Key"]
    else:
        fields = [f for f in heads[0].get("Fields", []) if f.get("LookUpObjectFormId") == "BOS_BillType"]
        if len(fields) != 1:
            raise ValueError("目标单据类型字段不唯一，不能选择默认值。")
        field = fields[0]
        default = field.get("DefValue")
        if not isinstance(default, str) or not default.strip():
            return None
        matches = [t for t in bill_types if str(t.get("FBILLTYPEID", "")).casefold() == default.casefold()]
        if len(matches) != 1:
            raise ValueError("默认单据类型未唯一匹配当前账套枚举；不猜测编码。")
        path, value = "Model." + field["Key"] + ".FNumber", matches[0].get("FNumber")
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError("默认单据类型缺少有效编码。")
    if kind == "material_group":
        # A confirmed grouping reference supplies a routing parameter, not a
        # GroupSave operation schema or an unconditional mandatory field.
        return FieldMapping(path, ExpressionNode("constant", value), "text", False, "header")
    fields = project_save_catalog(metadata)["fields"]
    matches = [f for f in fields if str(f.get("path") or "").casefold() == path.casefold()]
    if len(matches) != 1 or not matches[0]["mapping_supported"]:
        raise ValueError("目标默认字段无法唯一投影为可组装路径。")
    target = matches[0]
    return FieldMapping(target["path"], ExpressionNode("constant", value), "text",
                        target["required"], target["scope"])
