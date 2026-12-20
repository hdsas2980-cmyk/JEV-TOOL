"""Offline Kingdee Save shape rehearsal. No account, client, persistence or dispatch.

Pass one QueryBusinessInfo result and the local API example tree. Only field
paths from examples are used. The report never includes sample or target values.
"""

import argparse
import json
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from audit_supply_chain import examples, save_paths

from jev_workspace.core.integrations.collection_assembler import (
    append_row,
    collections,
    compile_layout,
)
from jev_workspace.core.integrations.kingdee.field_projection import (
    project_save_catalog,
)
from jev_workspace.core.integrations.kingdee.save_policy import apply_save_options
from jev_workspace.core.integrations.preview import target_value

SYNTHETIC = {
    "integer": 1,
    "decimal": Decimal("1.25"),
    "boolean": False,
    "text": "FIXTURE",
    "date": date(2026, 1, 1),
    "datetime": datetime(2026, 1, 1),
}


def rehearse(fields, paths):
    """Project all supported paths into one document through the production assembler."""
    by_path = defaultdict(list)
    for field in fields:
        if field.get("path"):
            by_path[field["path"].casefold()].append(field)
    values, issues = {}, {}
    for key in sorted(paths):
        candidates = by_path[key]
        if len(candidates) != 1:
            issues[key] = "ambiguous" if candidates else "unmatched"
            continue
        field = candidates[0]
        path = field["path"]
        if not field.get("mapping_supported"):
            issues[key] = "special_codec"
            continue
        kind = field.get("value_type")
        if kind not in SYNTHETIC:
            issues[key] = "conversion_required"
            continue
        values[path] = target_value(SYNTHETIC[kind], kind, required=True)
    details = sorted({c for path in values for c in collections(path)})
    sources = {c: f"fixture{i}" for i, c in enumerate(details)}
    layout = compile_layout(
        values, sources, {alias: "id" for alias in sources.values()}
    )
    node = append_row(
        None,
        layout,
        {b.key: 1 for b in layout.values() if b.key},
        values.__getitem__,
        1,
        {},
        [],
        "fixture",
    )
    body, _ = node.render(layout, {})
    apply_save_options(body, {})
    decoded = json.loads(json.dumps(body, allow_nan=False))
    seen = set(save_paths(decoded["Model"])) if decoded.get("Model") else set()
    if seen != set(paths) - set(issues):
        raise ValueError("字段投影冲突或序列化后路径不一致。")
    return {
        "sample_paths": len(paths),
        "serialized_paths": len(seen),
        "detail_sets": [c[:-2] for c in details],
        "issues": issues,
        "shape_complete": bool(seen) and not issues,
        "write_verified": False,
    }


def verify(metadata, samples):
    form = metadata["Id"]
    paths = samples.get(form.casefold())
    if not paths:
        raise ValueError("没有唯一的非空 Save 样例。")
    catalog = project_save_catalog(metadata)
    return dict(
        form_id=form,
        metadata_digest=catalog["metadata_digest"],
        **rehearse(catalog["fields"], paths),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", required=True, type=Path)
    parser.add_argument("metadata", nargs="+", type=Path)
    args = parser.parse_args()
    samples = examples(json.loads(args.tree.read_text("utf-8-sig")))
    for file in args.metadata:
        print(
            json.dumps(
                verify(json.loads(file.read_text("utf-8-sig")), samples),
                ensure_ascii=False,
            )
        )
