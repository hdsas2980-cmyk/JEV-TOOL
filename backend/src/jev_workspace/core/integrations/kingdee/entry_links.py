"""One explicit upstream line per incoming receipt line, never a second source table."""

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


def link_fields(metadata, entities):
    # Only expose the tested Save codec for the actual target's LinkSet.
    links = metadata.get("LinkSet") or {}
    if (
        str(metadata.get("Id")).casefold() != "stk_instock"
        or not isinstance(links, dict)
        or links.get("IsNeedLinkTable") is not True
        or not any(e["path"] == PARENT for e in entities)
    ):
        return
    matches = [
        e
        for e in links.get("LinkEntitys") or []
        if isinstance(e, dict)
        and e.get("ParentEntityKey") == "FInStockEntry"
        and e.get("Key") == ENTITY
    ]
    if len(matches) != 1:
        return
    for suffix, (label, kind) in COLUMNS.items():
        key = ENTITY + "_" + suffix
        yield {
            "path": PREFIX + key,
            "metadata_path": PREFIX + key,
            "label": "上游关联 · " + label,
            "entity": ENTITY,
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
            "collection_paths": [PARENT, PREFIX[:-1]],
            "source": "Kingdee.QueryBusinessInfo.LinkSet",
            "codec": "scalar",
            "enum_values": [],
            "metadata_discovered": True,
        }


def validate_links(config):
    selected = {m.target: m for m in config.mappings if m.target in PATHS}
    if not selected:
        return
    if config.target_type != "purchase_in_stock" or set(selected) != PATHS:
        raise ValueError(
            "采购入库的上游关联须同时映射转换规则、来源分录表、单据内码和分录内码。"
        )
    for path, mapping in selected.items():
        label, kind = COLUMNS[path.rsplit("_", 1)[1]]
        if mapping.use_target_default or mapping.target_type != kind:
            raise ValueError(
                f"上游关联的{label}需显式映射为{kind}，不能委托目标默认值。"
            )


def put_link(detail, path, value, row):
    key = path[len(PREFIX) :]
    label, kind = COLUMNS[key.rsplit("_", 1)[1]]
    if value is None or (kind == "integer" and value <= 0):
        raise ValueError(
            f"第 {row} 行上游关联缺少有效{label}；核对 IOD.POID 与采购订单回填内码，"
            "无订单入库请使用普通采购入库任务。"
        )
    detail.setdefault(ENTITY, [{}])[0][key] = value


def keep_existing_link(row, previous, entry_id):
    """Save appends a second Link for an existing line even with IsDeleteEntry=false."""
    if ENTITY not in row:
        return
    current = previous.get(ENTITY) if previous else None
    if current == []:
        return  # An explicitly unlinked line can receive its first association.
    proposed = row[ENTITY][0]
    if not isinstance(current, list) or len(current) != 1 or not isinstance(current[0], dict):
        raise ValueError(f'入库分录 {entry_id} 未能核对唯一原关联，请查询金蝶原单的来源分录。')
    for suffix, (label, _) in COLUMNS.items():
        old = str(current[0].get(suffix[1:]) or '').strip()
        new = str(proposed.get(ENTITY + '_' + suffix) or '').strip()
        if not old or old != new:
            raise ValueError(f'入库分录 {entry_id} 的{label}与原关联不同（原值 {old}，本次 {new}），请核对 POID 或新增分录。')
    del row[ENTITY]
