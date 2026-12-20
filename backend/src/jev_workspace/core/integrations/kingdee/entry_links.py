"""One target-confirmed upstream association per mapped document line."""

from __future__ import annotations

PARENT = "Model.FInStockEntry[]"
ENTITY = "FInStockEntry_Link"
PREFIX = f"{PARENT}.{ENTITY}[]."
COLUMNS = {
    "FRuleId": ("转换规则", "text"),
    "FSTableName": ("来源分录表", "text"),
    "FSBillId": ("来源单据内码", "integer"),
    "FSId": ("来源分录内码", "integer"),
}
PATHS = {PREFIX + ENTITY + "_" + key for key in COLUMNS}


RETURN_PARENT = "Model.FPURMRBENTRY[]"
RETURN_ENTITY = "FPURMRBENTRY_Link"
RETURN_PREFIX = f"{RETURN_PARENT}.{RETURN_ENTITY}[]."
RETURN_PATHS = {RETURN_PREFIX + RETURN_ENTITY + "_" + key for key in COLUMNS}
ALL_PATHS = PATHS | RETURN_PATHS
LINKS = {
    "stk_instock": (PARENT, ENTITY),
    "pur_mrb": (RETURN_PARENT, RETURN_ENTITY),
}
BY_ENTRY = {parent[6:-2]: entity for parent, entity in LINKS.values()}


def link_fields(metadata, entities):
    # Only expose the tested Save codec for the actual target's LinkSet.
    spec = LINKS.get(str(metadata.get("Id")).casefold())
    if not spec:
        return
    parent, entity = spec
    prefix = f"{parent}.{entity}[]."
    links = metadata.get("LinkSet") or {}
    if (
        not isinstance(links, dict)
        or links.get("IsNeedLinkTable") is not True
        or not any(e["path"] == parent for e in entities)
    ):
        return
    matches = [
        e
        for e in links.get("LinkEntitys") or []
        if isinstance(e, dict)
        and e.get("ParentEntityKey") == parent[6:-2]
        and e.get("Key") == entity
    ]
    if len(matches) != 1:
        return
    for suffix, (label, kind) in COLUMNS.items():
        key = entity + "_" + suffix
        yield {
            "path": prefix + key,
            "metadata_path": prefix + key,
            "label": "上游关联 · " + label,
            "entity": entity,
            "key": key,
            "value_type": kind,
            "scope": "detail",
            "available": True,
            "mapping_supported": True,
            "type_status": "target_operation_defined",
            "required": False,
            "requirement": {
                "level": "optional",
                "hard_required": False,
                "api_required": False,
            },
            "metadata_required": False,
            "metadata_default": None,
            "collection_paths": [parent, prefix[:-1]],
            "source": "Kingdee.QueryBusinessInfo.LinkSet",
            "codec": "scalar",
            "enum_values": [],
            "metadata_discovered": True,
        }


def validate_links(config):
    selected = {m.target: m for m in config.mappings if m.target in ALL_PATHS}
    if not selected:
        return
    expected = {"purchase_in_stock": PATHS, "purchase_return": RETURN_PATHS}.get(
        config.target_type
    )
    if set(selected) != expected:
        raise ValueError(
            "当前单据的上游关联须同时映射转换规则、来源分录表、单据内码和分录内码。"
        )
    for path, mapping in selected.items():
        label, kind = COLUMNS[path.rsplit("_", 1)[1]]
        if mapping.use_target_default or mapping.target_type != kind:
            raise ValueError(
                f"上游关联的{label}需显式映射为{kind}，不能委托目标默认值。"
            )


def put_link(detail, path, value, row):
    entity = RETURN_ENTITY if path in RETURN_PATHS else ENTITY
    key = path.rsplit(".", 1)[1]
    label, kind = COLUMNS[key.rsplit("_", 1)[1]]
    if value is None or not str(value).strip() or (kind == "integer" and value <= 0):
        if entity == RETURN_ENTITY:
            raise ValueError(
                f"第 {row} 行退货关联缺少有效{label}；请核对 IOD.SourceID 对应的采购入库 IOID、入库 kdCode 和 kdEntryID。"
            )
        raise ValueError(
            f"第 {row} 行上游关联缺少有效{label}；核对 IOD.POID 与采购订单回填内码，"
            "无订单入库请使用普通采购入库任务。"
        )
    detail.setdefault(entity, [{}])[0][key] = value


def keep_existing_link(row, previous, entry_id, entity=ENTITY):
    """Save appends a second Link for an existing line even with IsDeleteEntry=false."""
    label_prefix = "退货" if entity == RETURN_ENTITY else "入库"
    if entity not in row:
        return
    current = previous.get(entity) if previous else None
    if current == []:
        return  # An explicitly unlinked line can receive its first association.
    proposed = row[entity][0]
    if (
        not isinstance(current, list)
        or len(current) != 1
        or not isinstance(current[0], dict)
    ):
        raise ValueError(
            f"{label_prefix}分录 {entry_id} 未能核对唯一原关联，请查询金蝶原单的来源分录。"
        )
    for suffix, (label, _) in COLUMNS.items():
        old = str(current[0].get(suffix[1:]) or "").strip()
        new = str(proposed.get(entity + "_" + suffix) or "").strip()
        if not old or old != new:
            raise ValueError(
                f"{label_prefix}分录 {entry_id} 的{label}与原关联不同（原值 {old}，本次 {new}），请核对原始来源行或新增分录。"
            )
    del row[entity]
