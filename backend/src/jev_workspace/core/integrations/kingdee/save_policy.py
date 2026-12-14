"""Public options for ordinary Kingdee Save only; never forward arbitrary task JSON."""
from __future__ import annotations

import json


def apply_save_options(data: dict, options: dict, *, updating=False, entry_path="") -> None:
    # Submit/Audit remain separate calls, controlled by the workflow or explicit action.
    data.update(ValidateFlag=True, NumberSearch=True)
    if "verify_base_data" in options:
        data["IsVerifyBaseDataField"] = options["verify_base_data"]
    if updating:
        # Absence of an actual mapped collection is not a request to clear entries.
        rows = data["Model"].get(entry_path.removeprefix("Model.")) if entry_path else None
        data["IsDeleteEntry"] = (options.get("delete_missing_entries") is True
                                 and isinstance(rows, list) and bool(rows))


def omit_unchanged_head_references(model: dict, metadata: dict, observed: dict) -> None:
    """Partial detail update: reassigning even the same supplier can reprice untouched lines.

    Use the existing View and target property names. Do not infer reference identity
    from labels, source aliases, normalized codes or a different organization.
    """
    heads = [e for e in metadata["Entrys"] if e.get("EntityType") == "HeadEntity"]
    if len(heads) != 1 or not observed.get("target_data_json"):
        return
    current = json.loads(observed["target_data_json"])
    unchanged = []
    for field in heads[0].get("Fields", []):
        key, lookup = field.get("Key"), field.get("LookUpObjectFormId")
        if not lookup or key not in model:
            continue
        reference = model[key]
        original = current.get(field.get("PropertyName"))
        code = reference.get("FNumber") if isinstance(reference, dict) else None
        if (isinstance(code, str) and code.strip() and len(reference) == 1
                and isinstance(original, dict) and original.get("Number") == code):
            unchanged.append(key)
        elif str(lookup).casefold() == "org_organizations":
            return  # A new organization can change what an identical code means.
    for key in unchanged:
        del model[key]
