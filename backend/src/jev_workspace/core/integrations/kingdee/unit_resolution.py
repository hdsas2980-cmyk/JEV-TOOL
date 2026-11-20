"""Account-bound, read-only unit resolution. No quantity conversion or first match."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from jev_workspace.core.kingdee.mapping import fingerprint

FUNCTION_NAMES = frozenset({"目标单位编码", "金蝶单位编码"})
MATERIAL_UNIT_FIELDS = ("FBaseUnitId", "FStoreUnitID", "FPurchaseUnitId")


def uses_target_units(config) -> bool:
    def contains(node):
        return (node.kind == "function" and node.value in FUNCTION_NAMES) or any(contains(c) for c in node.args)
    return any(contains(node) for node in [*config.filters, *(m.expression for m in config.mappings if not m.use_target_default)])


@dataclass(frozen=True)
class UnitSnapshot:
    account_id: str
    digest: str
    materials: Mapping
    aliases: Mapping
    active_units: frozenset[str]

    @classmethod
    def from_rows(cls, account_id: str, materials: list[dict], units: list[dict]):
        if not account_id:
            raise ValueError("单位目录必须绑定目标账套。")
        aliases: dict[str, set[str]] = {}
        states: dict[str, list[bool]] = {}
        for row in units:
            code, name = row.get("FNumber"), row.get("FName")
            if not isinstance(code, str) or not code or not isinstance(name, str) or not name:
                raise ValueError("单位目录缺少有效编码或名称。")
            states.setdefault(code, []).append(row.get("FDocumentStatus") == "C" and row.get("FForbidStatus") == "A")
            for alias in (code, name):
                aliases.setdefault(alias, set()).add(code)
        active_codes = frozenset(code for code, values in states.items() if values == [True])
        by_material: dict[tuple[str, str], list] = {}
        for row in materials:
            code, org = row.get("FNumber"), row.get("FUseOrgId.FNumber")
            if not isinstance(code, str) or not code or not isinstance(org, str) or not org:
                raise ValueError("物料目录缺少编码或使用组织。")
            active = row.get("FDocumentStatus") == "C" and row.get("FForbidStatus") == "A"
            codes = frozenset(row.get(field + ".FNumber") for field in MATERIAL_UNIT_FIELDS if row.get(field + ".FNumber"))
            by_material.setdefault((code, org), []).append((active, codes))
        return cls(account_id, fingerprint({"account": account_id, "materials": materials, "units": units}),
                   MappingProxyType({k: tuple(v) for k, v in by_material.items()}),
                   MappingProxyType({k: frozenset(v) for k, v in aliases.items()}), active_codes)

    def resolve(self, material: str, label: str, organization: str) -> str:
        if any(not isinstance(value, str) or not value.strip() for value in (material, label, organization)):
            raise ValueError("目标单位编码要求非空物料编码、来源单位和使用组织。")
        matches = self.materials.get((material, organization), ())
        if len(matches) != 1 or not matches[0][0]:
            raise ValueError("物料在目标使用组织内不存在、不唯一、未审核或已禁用，不能解析单位。")
        candidates = self.aliases.get(label, frozenset())
        if len(candidates) > 1:
            candidates = candidates & matches[0][1]
        if len(candidates) != 1:
            raise ValueError("来源单位未唯一匹配目标编码；请按物料/组织核实，禁止取首项或默认基本单位。")
        code = next(iter(candidates))
        if code not in self.active_units:
            raise ValueError("目标单位不唯一、未审核或已禁用，不能替换成其他同名单位。")
        return code


def load_unit_snapshot(config, inspection) -> UnitSnapshot | None:
    if not uses_target_units(config):
        return None
    materials = inspection.rows("BD_MATERIAL", [
        "FMATERIALID", "FNumber", "FUseOrgId.FNumber", "FDocumentStatus", "FForbidStatus",
        *(field + ".FNumber" for field in MATERIAL_UNIT_FIELDS),
    ], identity="FMATERIALID")
    units = inspection.rows("BD_UNIT", ["FUNITID", "FNumber", "FName", "FDocumentStatus", "FForbidStatus"], identity="FUNITID")
    return UnitSnapshot.from_rows(config.target_account, materials, units)
