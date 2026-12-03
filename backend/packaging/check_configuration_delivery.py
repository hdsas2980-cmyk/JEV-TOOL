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
args = parser.parse_args()
result = {}
for label, path in (("source", args.source), ("candidate", args.candidate)):
    check_database(path)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        result[label] = counts(db)
if any(result["candidate"].get(k, 0) < v for k, v in result["source"].items()):
    raise SystemExit("Configuration loss detected; candidate delivery refused")
print(json.dumps(result, sort_keys=True))
