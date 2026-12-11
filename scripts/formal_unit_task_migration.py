"""Explicit, reviewable migration for the six confirmed YP task configurations.

Pure configuration transform: no source/target writes, implicit unit conversion,
activation, profile replacement, or publication. Call the normal draft/publication
services separately after live catalog/cardinality checks and a full backup.
"""
from copy import deepcopy

SOURCE = "yp-review-20261031"
KINDS = ("material", "purchase_order", "purchase_in_stock", "purchase_return",
         "other_out_stock", "production_return")
REPLACEMENTS = {"other_out_stock": (106, 225), "production_return": (223, 224)}
BASE_ROLES = {
    "material": {"Model.SubHeadEntity.FBaseUnitId.FNumber", "Model.SubHeadEntity1.FStoreUnitID.FNumber",
                 "Model.SubHeadEntity5.FMinIssueUnitId.FNumber"},
    "purchase_order": {"Model.FPOOrderEntry[].FStockUnitID.FNumber"},
    "purchase_return": {"Model.FPURMRBENTRY[].FBASEUNITID.FNumber"},
    "other_out_stock": {"Model.FEntity[].FBaseUnitId.FNumber"},
}
CURRENT_ROLES = {
    "material": {"Model.SubHeadEntity2.FSaleUnitId.FNumber", "Model.SubHeadEntity2.FSalePriceUnitId.FNumber",
                 "Model.SubHeadEntity3.FPurchaseUnitId.FNumber", "Model.SubHeadEntity3.FPurchasePriceUnitId.FNumber"},
    "purchase_order": {"Model.FPOOrderEntry[].FUnitID.FNumber", "Model.FPOOrderEntry[].FPriceUnitId.FNumber"},
    "purchase_in_stock": {"Model.FInStockEntry[].FUnitID.FNumber", "Model.FInStockEntry[].FPriceUnitID.FNumber",
                          "Model.FInStockEntry[].FRemainInStockUnitId.FNumber"},
    "purchase_return": {"Model.FPURMRBENTRY[].FUnitID.FNumber", "Model.FPURMRBENTRY[].FPRICEUNITID.FNumber",
                        "Model.FPURMRBENTRY[].FCarryUnitId.FNumber"},
    "other_out_stock": {"Model.FEntity[].FUnitID.FNumber"},
    "production_return": {"Model.FEntity[].FUnitID.FNumber"},
}


def nodes(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from nodes(child)


def direct_equals(filters, field):
    # Only a top-level equality is accepted: a nested OR must not weaken eligibility.
    return [n for n in filters if n.get("kind") == "comparison" and n.get("value") in ("eq", "=")
            and len(n.get("args", [])) == 2 and n["args"][0] == {"kind": "field", "value": field}
            and n["args"][1].get("kind") == "constant"]


def transform(task):
    """Return a copy or fail closed on an unreviewed task/role/selector conflict."""
    kind = task.get("target_type")
    if kind not in KINDS or task.get("id") != SOURCE + "-" + kind or task.get("source_id") != SOURCE:
        raise ValueError("Task is outside the confirmed six-task migration")
    if task.get("enabled") or (task.get("editor_state") or {}).get("filter_dirty"):
        raise ValueError("Stop the task / resolve unsaved filter text before migration")
    result = deepcopy(task)
    detail = "WMM" if kind == "material" else "MMPOD" if kind == "purchase_order" else "IOD"
    header = "WMM" if kind == "material" else "MMPO" if kind == "purchase_order" else "IO"
    entities = {(e.get("alias") or e["name"]): e for e in result["source_entities"]}
    if detail not in entities or entities[detail]["name"] != detail:
        raise ValueError("Unexpected source entity")
    expected_key = {"WMM": "RecordID", "MMPOD": "POID", "IOD": "IOID"}[detail]
    if entities[detail]["key"] != expected_key:
        raise ValueError("Preserve unique detail identity; header RecordID is not a detail key")
    states = [n for n in result["filters"] if n.get("kind") == "comparison"
              and n.get("value") in ("eq", "=", "ge", ">=")
              and len(n.get("args", [])) == 2
              and n["args"][0] == {"kind": "field", "value": header + ".ReportStatus"}
              and n["args"][1].get("kind") == "constant"]
    if len(states) != 1 or states[0]["args"][1].get("value") != 1:
        raise ValueError("Formal task must explicitly require ReportStatus=1 or the approved >=1")
    if kind in REPLACEMENTS:
        old, new = REPLACEMENTS[kind]
        selectors = direct_equals(result["filters"], "IO.RTID")
        if len(selectors) != 1 or selectors[0]["args"][1].get("value") not in (old, new):
            raise ValueError("Unexpected RTID; do not rewrite an unrelated selector")
        selectors[0]["args"][1]["value"] = new
        result["name"] = result["name"].replace("RTID" + str(old), "RTID" + str(new))
        src = result.setdefault("target_options", {}).setdefault("business_parameters", {}).setdefault("source", {})
        if src.get("rtid") not in (None, old, new):
            raise ValueError("Conflicting business-parameter RTID")
        src["rtid"] = new
    directory = {"kind": "table", "schema": "dbo", "name": "UNITTABLE", "alias": "UNITTABLE",
                 "key": "UnitID", "version_column": ""}
    existing_directories = [e for e in result["source_entities"] if e.get("name", "").casefold() == "unittable"]
    if len(existing_directories) > 1:
        raise ValueError("Duplicate UNITTABLE entities")
    if existing_directories:
        existing = existing_directories[0]
        old_alias = existing.get("alias") or existing["name"]
        if existing.get("kind", "table") != "table" or existing.get("schema", "dbo") != "dbo" or existing.get("key") != "UnitID":
            raise ValueError("Conflicting UNITTABLE entity")
        if old_alias != "UNITTABLE":
            if any((e.get("alias") or e["name"]) == "UNITTABLE" for e in result["source_entities"] if e is not existing):
                raise ValueError("UNITTABLE alias collides with another source entity")
            existing["alias"] = "UNITTABLE"
            if result.get("detail_entity") == old_alias:
                result["detail_entity"] = "UNITTABLE"
            for join_row in result["joins"]:
                for side in ("left_entity", "right_entity"):
                    if join_row.get(side) == old_alias:
                        join_row[side] = "UNITTABLE"
            for area in (result["filters"], result["mappings"], result["target_options"]):
                for node in nodes(area):
                    if node.get("kind") == "field" and isinstance(node.get("value"), str):
                        node["value"] = node["value"].replace(old_alias + ".", "UNITTABLE.")
                    for key in ("source_field", "join_key", "current_field", "base_field", "business_field"):
                        if isinstance(node.get(key), str):
                            node[key] = node[key].replace(old_alias + ".", "UNITTABLE.")
            result["target_options"].setdefault("source_rule_history", []).append({
                "date": "2026-12-10", "source_table_alias_migrated": {"from": old_alias, "to": "UNITTABLE"}})
    else:
        result["source_entities"].append(directory)
    join = {"left_entity": detail, "left_field": "UnitID", "join_type": "LEFT",
            "right_entity": "UNITTABLE", "right_field": "UnitID"}
    existing = [j for j in result["joins"] if j["right_entity"] == "UNITTABLE" or j["left_entity"] == "UNITTABLE"]
    if existing and existing != [join]:
        raise ValueError("Conflicting/reversed/non-LEFT unit directory join")
    if not existing:
        result["joins"].append(join)
    base = BASE_ROLES.get(kind, set())
    current = CURRENT_ROLES[kind]
    seen = set()
    for row in result["mappings"]:
        path = row["target"]
        if path not in base | current:
            continue
        if path in seen:
            raise ValueError("Duplicate unit role")
        seen.add(path)
        expr = row.get("expression", {})
        destination = "UNITTABLE.UnitID2" if path in base else "UNITTABLE.UnitID"
        allowed = {detail + ".UnitID", "unit_material.UnitID", destination}
        if row.get("use_target_default") or expr.get("kind") != "field" or expr.get("value") not in allowed:
            raise ValueError("Conflicting unit mapping: " + path)
        row["expression"] = {"kind": "field", "value": destination}
        # Every explicitly mapped unit is mandatory; failed LEFT joins must not silently omit it.
        row["required"] = True
    if seen != base | current:
        raise ValueError("Expected unit roles missing: " + str(sorted((base | current) - seen)))
    if "unit_material" in entities:
        refs = [n.get("value", "") for area in (result["mappings"], result["filters"], result["target_options"])
                for n in nodes(area) if n.get("kind") == "field"]
        if not any(str(ref).startswith("unit_material.") for ref in refs):
            old_join = {"left_entity": detail, "left_field": "mID", "join_type": "LEFT",
                        "right_entity": "unit_material", "right_field": "mID"}
            related = [j for j in result["joins"] if "unit_material" in (j["left_entity"], j["right_entity"])]
            if related != [old_join] or entities["unit_material"]["name"] != "WMM":
                raise ValueError("Unreviewed old unit_material join")
            result["joins"] = [j for j in result["joins"] if j not in related]
            result["source_entities"] = [e for e in result["source_entities"] if e["alias"] != "unit_material"]
    if kind == "purchase_return":
        for target, source in [("FPrice", "price"), ("FTAXPRICE", "taxPrice")]:
            path = "Model.FPURMRBENTRY[]." + target
            mapping = {"target": path, "expression": {"kind": "field", "value": "IOD." + source},
                       "target_type": "decimal", "scope": "detail", "required": False, "use_target_default": False}
            found = [m for m in result["mappings"] if m["target"] == path]
            if found and found != [mapping]:
                raise ValueError("Conflicting confirmed purchase-return price mapping")
            if not found:
                result["mappings"].append(mapping)
    options = result["target_options"]
    options.setdefault("reference_resolution", {})["unit_mode"] = "explicit_unit_directory_join"
    options.setdefault("source_contract", {})["UNITTABLE"] = {
        "source_field": detail + ".UnitID", "join_key": "UNITTABLE.UnitID",
        "current_field": "UNITTABLE.UnitID", "base_field": "UNITTABLE.UnitID2",
        "missing_unit": "reject", "auxiliary_unit_inferred": False,
        "quantity_conversion": "not_implemented", "verified_ratio": "1:1", "confirmed_on": "2026-12-07"}
    if states[0]["value"] in ("ge", ">="):
        options["source_contract"].pop("required_report_status", None)
        options["source_contract"]["report_status"] = {
            "operator": "ge", "value": 1, "saved": 1, "audited": 2, "confirmed_on": "2026-12-07"}
    else:
        options["source_contract"]["required_report_status"] = 1
    # Keep obsolete notes as history, not active instructions contradicting the filters.
    pending = options.get("pending_confirmations", [])
    resolved = [text for text in pending if "ReportStatus=2" in text or "UNITTABLE 是否" in text]
    if resolved:
        options.setdefault("source_rule_history", []).append({"date": "2026-12-07", "superseded_notes": resolved,
            "replacement": ("ReportStatus>=1" if states[0]["value"] in ("ge", ">=") else "ReportStatus=1") + "; explicit UnitID to UNITTABLE.UnitID LEFT JOIN"})
        options["pending_confirmations"] = [text for text in pending if text not in resolved]
    remark = result.get("remark", "")
    if kind == "material" and "库存/基本单位=WMM.mUn" in remark:
        options.setdefault("source_rule_history", []).append({"date": "2026-12-07", "superseded_unit_remark": remark})
        result["remark"] = remark.replace("WMM.mUn2", "UNITTABLE.UnitID").replace("WMM.mUn", "UNITTABLE.UnitID2")
    editor = result.get("editor_state")
    if editor:
        for key in ("filter_text", "filter_ast"):
            editor.pop(key, None)  # UI regenerates NX text from the changed authoritative AST.
        if "mapping_texts" in editor:
            editor["mapping_texts"] = [item for item in editor["mapping_texts"]
                                       if item["target"] not in base | current]
    return result
