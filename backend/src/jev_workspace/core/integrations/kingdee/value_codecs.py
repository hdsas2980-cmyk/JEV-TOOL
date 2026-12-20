"""Save wire identities, distinct from display text, DB storage and View properties."""

from __future__ import annotations

import re
from copy import deepcopy

from .client import KingdeeClientError
from .metadata import normalize_business_info

# Typed reference protocols observed in the vendor Save examples. A protocol
# never creates the owning field. The bound form supplies its path and lookup.
_IDENTITIES = {
    "bd_kd100logisticscom": ("FCode", "快递公司代码"),
    "bd_suppliercontact": ("FContactNumber", "联系人编码"),
    "bos_bfversion": ("FName", "流程名称"),
}
_FLEX_FORMS = {"bd_flexvaluesdetail", "bd_flexsitemdetailv"}


def reference_identity(lookup, key):
    form = str(lookup or "").casefold()
    role = str(key).casefold()
    if form == "sec_user":
        return (
            ("FUserAccount", "用户账号")
            if role == "fuserid"
            else ("FUserID", "用户内码")
        )
    if form in {"bd_empinfo", "bd_newstaff"} and role in {
        "fpickerid",
        "freturnerid",
        "facceptance",
    }:
        return "FStaffNumber", "员工工号"
    if form == "bd_custcontact" and role in {
        "freceivecontact",
        "freceivercontactid",
        "freceivecuscontact",
    }:
        return "FName", "联系人姓名"
    return _IDENTITIES.get(form, ("FNumber", "编码"))


class LinkedDefinitions:
    """Per observation only. Dispatch does not fetch unused optional definitions."""

    def __init__(self, reader, paths):
        self.reader = reader
        self.wanted = None if paths is None else {str(p).casefold() for p in paths}
        self.cache = {}

    def needed(self, path):
        return self.wanted is None or any(
            p.startswith(path.casefold() + ".") for p in self.wanted
        )

    def get(self, form):
        name = form.casefold()
        if name not in self.cache:
            self.cache[name] = None
            if self.reader is not None:
                try:
                    data = self.reader.business_info(form)
                    if (
                        isinstance(data, dict)
                        and str(data.get("Id")).casefold() == name
                    ):
                        self.cache[name] = normalize_business_info(data)
                except (KingdeeClientError, ValueError):
                    # An optional directory must not break unrelated mappings.
                    pass
        return self.cache[name]

    def check_reference(self, field, identity):
        if self.reader is None or not self.needed(field["metadata_path"]):
            return
        form = field["reference_form"]
        observed = self.get(form)
        if observed is not None:
            key = identity.casefold()
            pk = observed["form_properties"].get("PkFieldName")
            if identity == "FUserID":
                if str(pk).casefold() == key:
                    return
            elif (
                sum(
                    f["projectable_identity"]
                    and f["entity_path"] == "Model"
                    and f["key"].casefold() == key
                    for f in observed["fields"]
                )
                == 1
            ):
                return
        field.update(
            mapping_supported=False,
            mapping_limitation=f"未能在当前账套核实 {form}.{identity}，请核对引用对象及读取权限后刷新。",
        )

    def dimensions(self, item, field, codec):
        """Project only declared, typed dimension members, never a whole JSON value."""
        raw = item.get("raw") or {}
        form = raw.get("RelatedBDFlexItemLinkField")
        owner = raw.get("RelatedBaseDataFlexGroupField")
        if not isinstance(form, str) or form.casefold() not in _FLEX_FORMS or not owner:
            return []
        field.update(
            mapping_limitation=f"请按 {owner} 启用的维度分别映射；不能直接填写组合内码或 JSON。"
        )
        if not self.needed(item["path"]):
            return []
        observed = self.get(form)
        if observed is None:
            field["mapping_limitation"] = (
                f"未读取到 {form} 的维度定义，请检查目标读取权限并刷新。"
            )
            return []
        fields = []
        for dim in observed["fields"]:
            # FOPCODE is a shortcut for the combination, not a dimension.
            if not (
                dim["projectable_identity"]
                and dim["entity_path"] == "Model"
                and re.fullmatch(r"FF(?:LEX)?[0-9]+", dim["key"], re.IGNORECASE)
            ):
                continue
            value_type, transport, _ = codec(dim)
            if not value_type or transport not in {"scalar", "reference_number"}:
                continue
            if (
                transport == "reference_number"
                and reference_identity(dim["reference"]["form_id"], dim["key"])[0]
                != "FNumber"
            ):
                continue  # Do not reinterpret a special reference as a dimension code.
            member = item["key"] + "__" + dim["key"]
            path = item["path"] + "." + member
            if transport == "reference_number":
                path += ".FNumber"
            fields.append(
                {
                    **field,
                    "path": path,
                    "label": item["label"] + " · " + dim["label"],
                    "codec": "flex_" + transport,
                    "value_type": value_type,
                    "type_status": "codec_defined",
                    "mapping_supported": True,
                    "mapping_limitation": "",
                    "required": False,
                    "metadata_required": None,
                    "requirement": {
                        "level": "optional",
                        "hard_required": False,
                        "api_required": None,
                    },
                    "reference_form": dim["reference"]["form_id"],
                    "metadata_default": None,
                    "default_evidence": {
                        "declared": False,
                        "value": None,
                        "api_omission_allowed": None,
                    },
                    "observation_id": item["observation_id"]
                    + "/"
                    + dim["observation_id"],
                    "enum_values": [
                        {"value": deepcopy(v["value"]), "label": v["label"]}
                        for v in dim["enums"]
                        if v["invalid"] is not True
                    ],
                    "dimension_form": form,
                    "dimension_key": dim["key"],
                    "dimension_owner": owner,
                }
            )
        if not fields:
            field["mapping_limitation"] = (
                f"{form} 未返回可用维度，请在金蝶核对 {owner} 的维度设置后刷新。"
            )
        return fields
