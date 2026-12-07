"""Explicit, evidence-reviewed unit-field draft repair. Never a runtime converter."""
from copy import deepcopy


def replace_unit_fields(config, replacements, *, material_join=None):
    """Replace only reviewed field references, preserving all other ASTs and values.

    replacements maps exact target paths to (expected old source, new source).
    material_join contains an explicit entity and join; the caller must prove
    source cardinality/unit equivalence and target code validity before applying.
    """
    result = deepcopy(config)
    rows = result.get("mappings", [])
    changed = []
    for target, (old, new) in replacements.items():
        matches = [row for row in rows if row.get("target", "").casefold() == target.casefold()]
        if len(matches) != 1:
            raise ValueError("Unit repair target missing or duplicated: " + target)
        row = matches[0]
        if row.get("use_target_default") or row.get("expression") != {"kind": "field", "value": old}:
            raise ValueError("Unit expression differs from reviewed source: " + target)
        row["expression"] = {"kind": "field", "value": new}
        changed.append({"target": target, "before": old, "after": new})
    if material_join:
        entity, join = deepcopy(material_join["entity"]), deepcopy(material_join["join"])
        alias = entity.get("alias") or entity["name"]
        entities = result.setdefault("source_entities", [])
        if any((e.get("alias") or e.get("name")) == alias for e in entities):
            raise ValueError("Repair alias already exists; re-audit instead of overwriting")
        aliases = {e.get("alias") or e.get("name") for e in entities}
        if join.get("left_entity") not in aliases or join.get("right_entity") != alias or join.get("join_type") != "LEFT":
            raise ValueError("Unit material join must preserve existing source rows")
        entities.append(entity)
        result.setdefault("joins", []).append(join)
    return result, changed
