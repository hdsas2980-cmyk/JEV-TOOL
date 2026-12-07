"""Real-source/target regression. Local evidence only; writes require explicit opt-in."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from integration_live_diagnostics import inspect_references, source_filter_diagnostics
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.preview import build_read_plan, preview_page
from jev_workspace.core.kingdee.source_reader import SqlServerReader, identifier
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.services.kingdee import KingdeeService
from jev_workspace.db_drivers import sqlite_connect
from jev_workspace.target_catalog import (
    refresh_target_catalog,
    target_constraint_errors,
)


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def binding_allowed(profile, host, account):
    return (urlsplit(profile.get("base_url", "")).hostname == host
            and profile.get("account_id") == account)


def config_hash(raw):
    return hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def select_candidate_keys(reader, source, cfg, *, limit=30):
    root = cfg.source_entities[0]
    table = identifier(root.schema) + "." + identifier(root.name)
    where, args = [], []
    # Narrow known root constant predicates only; final preview evaluates ALL
    # original joins/filters. No published filter or source row is modified.
    for node in cfg.filters:
        if (node.kind == "comparison" and str(node.value) in {"=", "==", "eq"}
                and len(node.args) == 2 and node.args[0].kind == "field"
                and node.args[1].kind == "constant"):
            ref = str(node.args[0].value).split(".")
            if len(ref) == 2 and ref[0] == (root.alias or root.name):
                where.append(identifier(ref[1]) + "=%s")
                args.append(node.args[1].value)
    # Bound the query; do not interpolate caller-provided SQL.
    query = f"SELECT TOP {min(max(int(limit),1),100)} {identifier(root.key)} AS sample_key FROM {table}"
    if where:
        query += " WHERE " + " AND ".join(where)
    query += " ORDER BY " + identifier(root.key) + " DESC"
    with reader.connection(source) as connection, connection.cursor() as cursor:
        cursor.execute(query, tuple(args))
        return [row["sample_key"] for row in cursor.fetchall()]


def initialize_evidence(source_root, evidence, host, account):
    source_root, evidence = Path(source_root).resolve(), Path(evidence).resolve()
    if source_root == evidence or evidence.is_relative_to(source_root) or source_root.is_relative_to(evidence):
        raise ValueError("Evidence and deployed data roots must be disjoint")
    if (evidence / "baseline.json").exists() or (evidence / "data").exists():
        raise ValueError("Evidence already initialized; never overwrite a prior regression database")
    for name in ("sqlite.db", "cache.db", "JEV_SC.db"):
        if not (source_root / name).is_file():
            raise ValueError("Selected source is missing " + name)
    (evidence / "data").mkdir(parents=True)
    for name in ("sqlite.db", "cache.db", "JEV_SC.db"):
        with (closing(sqlite_connect((source_root / name).as_uri() + "?mode=ro", uri=True)) as source,
              closing(sqlite_connect(evidence / "data" / name)) as target):
            source.backup(target)
            if target.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("Database snapshot integrity check failed")
    with closing(sqlite_connect((evidence / "data" / "sqlite.db").as_uri() + "?mode=ro", uri=True)) as db:
        settings = dict(db.execute("SELECT name,value_json FROM kingdee_settings"))
    write_json(evidence / "baseline.json", {
        "source": str(source_root), "allowed_host": host, "allowed_account": account,
        "source_db_sha256": hashlib.sha256((source_root / "sqlite.db").read_bytes()).hexdigest(),
        "snapshot_db_sha256": hashlib.sha256((evidence / "data" / "sqlite.db").read_bytes()).hexdigest(),
        "setting_hashes": {k: hashlib.sha256(v.encode()).hexdigest() for k, v in settings.items()},
    })


def external_record_id(reader, source, cfg, canonical_key):
    root = cfg.source_entities[0]
    if root.key.casefold() == "recordid":
        return str(canonical_key)
    sql = ("SELECT TOP (2) [RecordID] AS external_id FROM " + identifier(root.schema) + "."
           + identifier(root.name) + " WHERE " + identifier(root.key) + "=%s")
    with reader.connection(source) as connection, connection.cursor() as cursor:
        cursor.execute(sql, (canonical_key,))
        rows = cursor.fetchall()
    if len(rows) != 1 or rows[0]["external_id"] is None:
        raise ValueError("Stable source key does not resolve one external RecordID")
    return str(rows[0]["external_id"])


def external_selector(reader, source, cfg, canonical_key):
    mode = cfg.target_options.get("trigger_selector")
    if mode == "record_id":
        return {"record_id": external_record_id(reader, source, cfg, canonical_key)}
    if mode != "business_no":
        raise ValueError("Task has no supported explicit trigger selector")
    root = cfg.source_entities[0]
    path = str(cfg.target_options.get("business_parameters", {}).get("source", {}).get("business_field", ""))
    parts = path.split(".")
    if len(parts) != 2 or parts[0] != (root.alias or root.name):
        raise ValueError("Business selector must reference the configured source header")
    sql = ("SELECT TOP (2) " + identifier(parts[1]) + " AS business_no FROM "
           + identifier(root.schema) + "." + identifier(root.name)
           + " WHERE " + identifier(root.key) + "=%s")
    with reader.connection(source) as connection, connection.cursor() as cursor:
        cursor.execute(sql, (canonical_key,))
        rows = cursor.fetchall()
    if len(rows) != 1 or not isinstance(rows[0]["business_no"], str) or not rows[0]["business_no"].strip():
        raise ValueError("Source sample has no unique nonempty business number")
    return {"business_no": rows[0]["business_no"]}


def audit(args):
    out = args.evidence.resolve()
    out.mkdir(parents=True, exist_ok=True)
    baseline = json.loads((out / "baseline.json").read_text(encoding="utf-8"))
    if (args.host, args.account) != (baseline["allowed_host"], baseline["allowed_account"]):
        raise ValueError("Target allowlist differs from the snapshot baseline")
    audit_path = (out / args.audit_output).resolve()
    if not audit_path.is_relative_to(out) or audit_path.exists():
        raise ValueError("Use a new audit output inside the evidence directory")
    service = KingdeeService(KingdeeStore(out / "data" / "sqlite.db"))
    reader = SqlServerReader()
    results = []
    try:
        for raw in service.store.settings("integration-config:"):
            task_id = raw["id"]
            row = {"id": task_id, "name": raw.get("name"), "target_type": raw.get("target_type"),
                   "version": raw.get("version"), "original_status": raw.get("status"),
                   "published": raw.get("_release", {}).get("published", True),
                   "actions": raw.get("target_actions"), "configuration_sha256": config_hash(raw)}
            results.append(row)
            try:
                profile = service.store.setting("integration-target:" + raw.get("target_profile_id", "")) or {}
                row["target"] = {k: profile.get(k) for k in ("id", "name", "base_url", "account_id")}
                if not binding_allowed(profile, args.host, args.account):
                    row["status"] = "excluded_target"
                    continue
                if not row["published"]:
                    row["status"] = "unpublished"
                    continue
                cfg = IntegrationConfig.from_dict(service.configurations.get(task_id))
                catalog = refresh_target_catalog(service.targets, cfg.to_dict(), include_value_directories=False)
                write_json(out / (task_id + "-catalog.json"), catalog)
                fields = catalog.get("fields", [])
                mapped = {m.target for m in cfg.mappings}
                row["catalog"] = {"fields": len(fields), "mapped": len(mapped),
                    "required": [{"path": f["path"], "label": f.get("label")} for f in fields if f.get("required")],
                    "missing_required": [{"path": f["path"], "label": f.get("label")} for f in fields if f.get("required") and f["path"] not in mapped],
                    "constraint_errors": target_constraint_errors(cfg.to_dict(), catalog)}
                source = service.store.setting("source:" + cfg.source_id)
                metadata = {e.alias or e.name: reader.columns(source, e.schema, e.name) for e in cfg.source_entities}
                row["source_filter_observation"] = source_filter_diagnostics(reader, source, cfg, metadata)
                snapshot = service.targets.unit_snapshot(cfg)
                keys = select_candidate_keys(reader, source, cfg)
                row["candidate_keys"] = keys
                samples = []
                row["samples"] = samples
                for key in keys:
                    plan = build_read_plan(cfg, metadata, row_limit=5000, record_key=key)
                    rows = reader.integration_sample(source, plan)
                    try:
                        p = preview_page(cfg, plan, rows, document_limit=1, field_catalog=catalog, unit_snapshot=snapshot)
                    except ValueError as error:
                        p = {"status": "failed", "errors": [str(error)], "documents": []}
                    summary = {"record_id": key, **{k: p.get(k) for k in ("status", "errors", "source_count", "matched_count", "has_more")}}
                    samples.append(summary)
                    if p.get("status") == "sample_validated" and len(p.get("documents", [])) == 1 and not p.get("has_more"):
                        row["selected_source_key"] = str(key)
                        row["selected_record_id"] = external_record_id(reader, source, cfg, key)
                        row["external_selector"] = external_selector(reader, source, cfg, key)
                        row["status"] = "preview_passed"
                        if cfg.target_type != "material_group":
                            inspector, _ = service.targets.readonly_inspection(cfg)
                            observed_metadata = inspector.business_info(catalog["form_id"])
                            row["reference_preflight"] = inspect_references(inspector, observed_metadata, p["documents"][0]["data"])
                            if row["reference_preflight"]["status"] == "blocked":
                                row["status"] = "blocked_target_references"
                        write_json(out / (task_id + "-preview.json"), p)
                        break
                if "status" not in row:
                    row["status"] = "no_valid_source_sample"
            except Exception as error:  # noqa: BLE001 - record one task failure without hiding remaining tasks
                row["status"] = "preflight_failed"
                # Domain errors are local evidence; credentials must never appear.
                row["error_type"] = type(error).__name__
                row["error"] = str(error) if isinstance(error, (ValueError, KeyError, AttributeError)) else "Connection or internal failure; inspect local sanitized diagnostics."
            finally:
                write_json(audit_path, {"allowed_host": args.host, "allowed_account": args.account,
                    "target_writes": False, "results": results, "counts": dict(Counter(r.get("status") for r in results))})
                print(row["name"], row.get("status"), row.get("selected_record_id", ""), row.get("error", ""), flush=True)
    finally:
        service.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--initialize-from", type=Path)
    parser.add_argument("--audit-output", default="audit.json")
    args = parser.parse_args()
    if args.initialize_from:
        initialize_evidence(args.initialize_from, args.evidence, args.host, args.account)
    audit(args)


if __name__ == "__main__":
    main()
