"""Build a new, configuration-only public SQLite file. Never edit the private source.

Explicit namespace/table allowlists fail closed on schema drift. Historical rows
are never copied (including freed pages); connection and credential values are
removed recursively, including saved drafts and collection editor checkpoints.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from jev_workspace.releases.seed import check_database, write_seed
from jev_workspace.releases.store import ReleaseError, atomic_json, digest

HISTORY_TABLES = {
    "kingdee_outbox", "integration_runs", "integration_preparations", "integration_preview_leases",
    "integration_readonly_tasks", "integration_trigger_keys", "integration_trigger_claims",
    "attendance_sync_jobs", "gateway_logs", "integration_test_evidence",
}
CONFIG_TABLES = {"kingdee_settings", "gateway_objects", "_jev_storage_layout", "_jev_sequence_counters", "sqlite_sequence"}
HISTORY_NAMESPACES = {
    "org-master", "org-target", "org-receipt", "org-delivery",
    "integration-directory-admin",
    "integration-organizations", "integration-command-target", "integration-command-release", "integration-maintenance",
    "integration-deleted-connection", "integration-deleted-config", "nx-token-sync-status",
}
NAMESPACES = {"source", "integration-target", "integration-config", "suspended-integration-config",
              "collection-workspace-v1", "workspace-module-settings-v1", "integration-write-policy", "ocr-templates"}
PRIVATE_KEYS = {"password", "password_encrypted", "protected_secret", "secret", "app_secret", "app_key",
                "access_token", "refresh_token", "api_key", "token", "username", "server", "host", "base_url",
                "account_id", "target_account", "database", "source_database", "tls_ca", "tls_server_name",
                "user_ids", "date_from", "date_to", "remark", "description", "provenance", "key_value"}
HISTORY_KEYS = {"confirmation_records", "confirmation_review_binding", "external_interface_observation",
                "source_rule_history", "target_default_evidence", "target_metadata_review", "deferred_issues",
                "release_gate", "yp_review", "migration", "source_contract", "organization_aliases", "organizations", "target_org", "source_record_id", "last_run", "last_error", "last_result"}
PUBLIC_URLS = {"https://oapi.dingtalk.com", "https://api.dingtalk.com"}
ADDRESS = re.compile(r"https?://[^\s\"'<>]+|(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?|[A-Za-z]:[\\/][^\r\n\"'<>]+|\\\\[^\s\"'<>]+")


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def private_key(key):
    return key.lower() in PRIVATE_KEYS or any(word in key.lower() for word in ("password", "secret", "api_key", "access_token", "refresh_token"))


def clean(value, secrets, key=""):
    if isinstance(value, dict):
        result = {}
        for k, v in value.items():
            if k in HISTORY_KEYS:
                continue
            if private_key(k):
                result[k] = ([] if isinstance(v, list) else
                             "RECONFIGURE" if k in {"database", "source_database", "target_account", "account_id", "username"} else
                             "configure.invalid" if k in {"host", "server"} else
                             "https://configure.invalid" if k == "base_url" else "")
            elif k in {"enabled", "allow_writes", "target_written", "runtime_deployed", "test_verified"}:
                result[k] = False
            elif k == "schedule":
                result[k] = "" if isinstance(v, str) else None
            elif k == "published":
                # Keep the editable configuration, but require explicit publication in the new environment.
                result[k] = None
            else:
                result[k] = clean(v, secrets, k)
        return result
    if isinstance(value, list):
        return [clean(item, secrets, key) for item in value]
    if isinstance(value, str):
        if key == "id" or key.endswith(("_id", "_ref")):
            return value
        value = ADDRESS.sub(lambda m: m.group() if m.group() in PUBLIC_URLS else "[REDACTED]", value)
        for secret in secrets:
            if len(secret) >= 4 and secret not in PUBLIC_URLS:
                value = value.replace(secret, "[REDACTED]")
        return value
    return value


def sensitive_values(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if private_key(k) and isinstance(v, str) and v:
                yield v
            yield from sensitive_values(v)
    elif isinstance(value, list):
        for v in value:
            yield from sensitive_values(v)


def counts(db):
    result = Counter()
    for name, text in db.execute("SELECT name,value_json FROM kingdee_settings"):
        prefix = name.split(":")[0]
        if prefix in NAMESPACES:
            result[prefix] += 1
        if name == "collection-workspace-v1":
            value = json.loads(text)
            for key in ("applications", "targets", "tasks", "checkpoints"):
                result["collection_" + key] = len(value.get(key, {}))
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='gateway_objects'").fetchone():
        for kind, number in db.execute("SELECT kind,count(*) FROM gateway_objects GROUP BY kind"):
            result["gateway_" + kind] = number
    return dict(sorted(result.items()))


def export_public(source, destination):
    source, destination = Path(source), Path(destination)
    check_database(source)
    if destination.exists():
        raise ReleaseError("公开数据库目标已存在，拒绝覆盖。")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Back up into memory to include committed WAL data without mutating the source.
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as live, closing(sqlite3.connect(":memory:")) as src:
        live.backup(src)
        schema = src.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY type='index',name").fetchall()
        unknown = {n for t,n,s in schema if t == "table"} - CONFIG_TABLES - HISTORY_TABLES
        if unknown or any(t not in {"table", "index"} for t,n,s in schema):
            raise ReleaseError("公开库存在未审计的表/视图/触发器，阻止发布。")
        settings = [(n, json.loads(v)) for n,v in src.execute("SELECT name,value_json FROM kingdee_settings")]
        if any(n.split(":")[0] not in NAMESPACES | HISTORY_NAMESPACES for n,v in settings):
            raise ReleaseError("公开库存在未审计配置命名空间。")
        gateway = list(src.execute("SELECT kind,id,payload,sequence FROM gateway_objects")) if "gateway_objects" in {n for t,n,s in schema} else []
        payloads = [v for n,v in settings] + [json.loads(row[2]) for row in gateway]
        secrets = sorted({s for v in payloads for s in sensitive_values(v)}, key=len, reverse=True)
        before = counts(src)
        with closing(sqlite3.connect(destination)) as dst:
            for t,n,sql in schema:
                dst.execute(sql)
            for name, value in settings:
                if name.split(":")[0] in HISTORY_NAMESPACES:
                    continue
                value = clean(value, secrets)
                if name.startswith(("integration-config:", "suspended-integration-config:")):
                    for part in (value, (value.get("_release") or {}).get("draft") or {}):
                        options = part.get("target_options") or {}
                        options.pop("organization_ids", None)
                        options.pop("source_binding", None)
                        if options.pop("org_routes", None):
                            options.pop("confirmation_review_binding", None)
                    value["enabled"] = False
                    value["status"] = "saved"
                    release = value.setdefault("_release", {"schema": 1, "revision": value.get("version", 1)})
                    release["published"] = False
                    release["published_at"] = None
                if name == "integration-write-policy":
                    value = {"task_bound_only": True, "reason": "Public seed: rebind and review before execution"}
                if name == "workspace-module-settings-v1":
                    values = value.get("values", {})
                    value["values"] = {k:v for k,v in values.items() if not k.startswith(("JEV_ATTENDANCE_", "JEV_DINGTALK_"))}
                    value["values"]["JEV_GATEWAY_ALLOW_WRITES"] = "false"
                dst.execute("INSERT INTO kingdee_settings VALUES (?,?)", (name, dumps(value)))
            for kind, ident, payload, sequence in gateway:
                if kind not in {"groups", "sources", "endpoints"}:
                    raise ReleaseError("网关配置类型未审计。")
                dst.execute("INSERT INTO gateway_objects VALUES (?,?,?,?)", (kind, ident, dumps(clean(json.loads(payload), secrets)), sequence))
            for table in ("_jev_storage_layout", "_jev_sequence_counters"):
                if table in {n for t,n,s in schema}:
                    rows = src.execute('SELECT * FROM "' + table + '"').fetchall()
                    for row in rows:
                        dst.execute('INSERT INTO "' + table + '" VALUES (' + ','.join('?' for _ in row) + ')', row)
            dst.execute("PRAGMA user_version=" + str(src.execute("PRAGMA user_version").fetchone()[0]))
            dst.commit()
            dst.execute("VACUUM")
            after = counts(dst)
            if before != after:
                raise ReleaseError("脱敏导致配置数量丢失；停止发布。")
            for table in HISTORY_TABLES & {n for t,n,s in schema}:
                if dst.execute('SELECT count(*) FROM "' + table + '"').fetchone()[0]:
                    raise ReleaseError("公开数据库仍含历史记录。")
        check_database(destination)
        raw = destination.read_bytes()
        # Addresses/secrets must not survive in strings, free pages or copied history.
        leaked = [s for s in secrets if len(s) >= 8 and s not in PUBLIC_URLS and s.encode() in raw]
        if leaked:
            raise ReleaseError("公开数据库敏感值审计未通过；停止发布。")
        return {"format": "jev-public-configuration-v1", "configuration_counts": after,
                "sha256": digest(destination), "history_rows": 0, "credential_values": 0,
                "connections": "redacted_rebind_required", "execution": "disabled_republish_required",
                "source_modified": False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    report = export_public(args.source, args.bundle / "sqlite.db")
    write_seed(args.bundle)
    atomic_json(args.bundle / "PUBLIC-DATABASE.json", report)
    print(dumps(report))


if __name__ == "__main__":
    main()


