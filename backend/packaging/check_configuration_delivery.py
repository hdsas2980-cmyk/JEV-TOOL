"""Fail packaging on lost selected configuration; do not expose configuration values."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from public_database import counts
from jev_workspace.releases.seed import check_database

parser = argparse.ArgumentParser()
parser.add_argument("--source", type=Path, required=True)
parser.add_argument("--candidate", type=Path, required=True)
parser.add_argument("--preserve-task-configuration", action="store_true")
args = parser.parse_args()
CONTRACT_PREFIXES = ("integration-config:", "suspended-integration-config:", "source:",
                     "integration-target:", "integration-write-policy", "workspace-module-settings-v1",
                     "collection-workspace-v1", "ocr-templates")


def contract_rows(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return {name: json.loads(value) for name, value in db.execute(
            "SELECT name,value_json FROM kingdee_settings ORDER BY name")
            if name.startswith(CONTRACT_PREFIXES)}


def changed_paths(left, right, prefix="$", limit=80):
    """Return safe JSON paths only; never print database values or secrets."""
    changes = []
    def walk(a, b, path):
        if len(changes) >= limit:
            return
        if type(a) is not type(b):
            changes.append(path)
        elif isinstance(a, dict):
            for key in sorted(set(a) | set(b)):
                child = f"{path}.{key}"
                if key not in a or key not in b:
                    changes.append(child)
                else:
                    walk(a[key], b[key], child)
                if len(changes) >= limit:
                    return
        elif isinstance(a, list):
            if len(a) != len(b):
                changes.append(path + ".length")
            for index, (av, bv) in enumerate(zip(a, b)):
                walk(av, bv, f"{path}[{index}]")
                if len(changes) >= limit:
                    return
        elif a != b:
            changes.append(path)
    walk(left, right, prefix)
    return changes


result = {}
for label, path in (("source", args.source), ("candidate", args.candidate)):
    check_database(path)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        result[label] = counts(db)
source_rows = contract_rows(args.source) if args.preserve_task_configuration else {}
candidate_rows = contract_rows(args.candidate) if args.preserve_task_configuration else {}
differences = []
for name in sorted(set(source_rows) | set(candidate_rows)):
    if name not in source_rows:
        differences.append({"record": name, "changed_paths": ["<unexpected_record>"]})
    elif name not in candidate_rows:
        differences.append({"record": name, "changed_paths": ["<missing_record>"]})
    elif source_rows[name] != candidate_rows[name]:
        differences.append({"record": name, "changed_paths": changed_paths(source_rows[name], candidate_rows[name])})
if any(result["candidate"].get(k, 0) < v for k, v in result["source"].items()) or differences:
    print(json.dumps({"configuration_counts": result, "contract_differences": differences}, ensure_ascii=False, sort_keys=True))
    raise SystemExit("Task/connection configuration fidelity failed; candidate delivery refused")
print(json.dumps({"configuration_counts": result,
                  "contract_records_verified": len(source_rows),
                  "contract_fidelity": "exact" if args.preserve_task_configuration else "counts_checked"}, ensure_ascii=False, sort_keys=True))
