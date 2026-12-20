"""Alternating process-isolated comparison against the pinned local pre-change modules."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

BASE = "8693d851f78596968c0bffd43662c13b6702e9ad"
MODULES = ("database_job", "database_reader", "database_source", "record_store", "target_schema")
BACKEND = Path(__file__).resolve().parents[1]


def worker():
    # Fresh process for each side. All other imports (including db drivers),
    # fixtures, timing and correctness checks come from the same working tree.
    sys.path.insert(0, str(BACKEND / "src"))
    import jev_workspace.collection as package
    expected = BACKEND / "src/jev_workspace/collection"
    if sys.argv[1] != "current":
        expected = Path(sys.argv[1])
        package.__path__.insert(0, str(expected))
    import benchmark_collection_database as bench
    for name in MODULES:
        loaded = Path(sys.modules[f"jev_workspace.collection.{name}"].__file__).resolve()
        if loaded != expected / f"{name}.py":
            raise RuntimeError(f"unverified module: {name}")
    print(json.dumps(bench.trial(int(sys.argv[2]), 500, sys.argv[3] == "business")))


def compare(rows, runs, key):
    stats = {"baseline": [], "current": []}
    sample = None
    with TemporaryDirectory(prefix="jev-sync-reference-") as directory:
        for name in MODULES:
            spec = f"{BASE}:backend/src/jev_workspace/collection/{name}.py"
            content = subprocess.check_output(
                ["git", "--no-lazy-fetch", "--no-replace-objects", "show", spec], cwd=BACKEND)
            (Path(directory) / f"{name}.py").write_bytes(content)
        for index in range(runs):
            for side in (reversed(stats) if index % 2 else stats):
                location = directory if side == "baseline" else "current"
                result = json.loads(subprocess.check_output(
                    [sys.executable, "-B", "-X", "utf8", "-c",
                     "from benchmark_collection_database_compare import worker; worker()",
                     location, str(rows), key], cwd=BACKEND / "tests"))
                stats[side].append({stage: data.pop("seconds") for stage, data in result.items()})
                if sample is not None and result != sample:
                    raise RuntimeError("mismatched counts, watermarks or content digests")
                sample = result
    for stage, data in sample.items():
        for side, times in stats.items():
            seconds = median(run[stage] for run in times)
            data[side] = {"median_seconds": seconds, "rows_s": round(data["collected"] / seconds)}
        data["speedup"] = round(data["baseline"]["median_seconds"] / data["current"]["median_seconds"], 3)
    return {"baseline": BASE, "rows": rows, "batch": 500, "runs": runs, "key": key,
            "stages": sample, "seconds": stats}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--runs", type=int, default=6)
    parser.add_argument("--legacy-key", action="store_true")
    args = parser.parse_args()
    if not (10 <= args.rows <= 1_000_000 and 1 <= args.runs <= 20):
        parser.error("rows 10..1000000, runs 1..20")
    print(json.dumps(compare(args.rows, args.runs, "legacy" if args.legacy_key else "business"), indent=2))
