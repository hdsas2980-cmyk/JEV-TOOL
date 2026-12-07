"""Offline evidence audit for explicit UnitID -> UNITTABLE.UnitID joins.

Does not infer a secondary/auxiliary unit, rewrite mappings, or modify a source.
Input is the private unit-join-audit JSON produced by read-only source inspection.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path


def key(value):
    # Conservative collision detection for the observed SQL Server identifiers.
    return str(value or "").strip().casefold()


def assess_directory(rows):
    counts = Counter(key(row.get("UnitID")) for row in rows)
    errors = []
    if not rows:
        errors.append({"code": "empty_directory"})
    for code, count in counts.items():
        if not code or count != 1:
            errors.append({"code": "invalid_or_duplicate_unitid", "unit": code, "count": count})
    by_id = {key(row.get("UnitID")): row for row in rows}
    inverse = defaultdict(list)
    different = []
    non_identity = []
    for row in rows:
        current, base = key(row.get("UnitID")), key(row.get("UnitID2"))
        inverse[base].append(row.get("UnitID"))
        destination = by_id.get(base)
        if not base or destination is None:
            errors.append({"code": "missing_destination", "unit": current})
        elif key(destination.get("UnitGroupID")) != key(row.get("UnitGroupID")):
            errors.append({"code": "cross_group_destination", "unit": current})
        elif key(destination.get("UnitID2")) != base:
            errors.append({"code": "destination_not_base", "unit": current})
        try:
            numerator, denominator = (Decimal(str(row.get(name))) for name in ("convertN", "convertD"))
            if not all(x.is_finite() and x > 0 for x in (numerator, denominator)):
                raise ValueError("invalid ratio")
            if numerator != denominator:
                non_identity.append(row.get("UnitID"))
                if current == base:
                    errors.append({"code": "non_identity_self_conversion", "unit": current})
        except (InvalidOperation, ValueError, TypeError):
            errors.append({"code": "invalid_ratio", "unit": current})
        if current != base:
            different.append({"current": row.get("UnitID"), "base": row.get("UnitID2")})
    return {"status": "blocked" if errors else "verified", "rows": len(rows), "errors": errors,
            "join": "source.UnitID = UNITTABLE.UnitID", "different_unit_pairs": different,
            "ambiguous_reverse_keys": {base: codes for base, codes in inverse.items() if len(codes) > 1},
            "requires_quantity_conversion": non_identity,
            "auxiliary_unit_inferred": False, "source_written": False}


def assess_evidence(evidence):
    directory = assess_directory(evidence["units"])
    coverage = {}
    for table in ("WMM", "MMPOD", "IOD"):
        metrics = evidence[table + "_join_coverage"]
        if not isinstance(metrics, list) or len(metrics) != 1:
            raise ValueError("Missing source coverage evidence: " + table)
        row = metrics[0]
        total, empty, unmatched = (int(row[name]) for name in ("source_rows", "empty_unitid", "unmatched"))
        if not 0 <= empty <= unmatched <= total:
            raise ValueError("Inconsistent coverage: " + table)
        coverage[table] = {"status": "verified" if directory["status"] == "verified" and unmatched == 0 else "blocked",
                           "rows": total, "matched": total - unmatched, "empty_unitid": empty,
                           "unknown_nonempty_unitid": unmatched - empty}
    return {"directory": directory, "coverage": coverage, "target_business_acceptance": "not_proven_by_join_audit"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = assess_evidence(json.loads(args.input.read_text(encoding="utf-8-sig")))
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))
