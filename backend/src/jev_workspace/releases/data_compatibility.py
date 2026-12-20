"""Read-only compatibility checks against the authoritative core, never a fallback DB."""
import json
from contextlib import closing

from ..db_drivers import sqlite_connect
from ..storage_external import connect_external
from .store import ReleaseError, no_links


def mapping_capabilities(columns):
    required = set()
    if any(column.get("conversion", "strict") != "strict" or column.get("default_enabled") for column in columns):
        required.add("collection_mapping_defaults_v1")
    if any(column.get("unique_key") for column in columns):
        required.add("collection_target_business_key_v1")
    return required


def collection_capabilities(payload):
    value = json.loads(payload)
    if not isinstance(value, dict) or value.get("schema") != 1:
        raise ValueError("Unknown collection schema")
    required = {"collection_source_metadata_v1"}
    if "target_backup_contract" in value or "backup_policy" in value:
        if type(value.get("target_backup_contract")) is not int or value["target_backup_contract"] != 1:
            raise ValueError("Unknown collection target backup contract")
        from ..collection.backup_scheduler import policy
        policy(value)
        required.add("collection_target_backup_v1")
    if "public_invocation_contract" in value:
        if type(value["public_invocation_contract"]) is not int or value["public_invocation_contract"] != 1:
            raise ValueError("Unknown collection public invocation contract")
        required.add("collection_public_invocation_v1")
    if "attendance_retirement_contract" in value:
        if type(value["attendance_retirement_contract"]) is not int or value["attendance_retirement_contract"] != 1:
            raise ValueError("Unknown attendance retirement contract")
        required.add("collection_attendance_retirement_v1")
    if "mqtt_retirement_contract" in value:
        if type(value["mqtt_retirement_contract"]) is not int or value["mqtt_retirement_contract"] != 1:
            raise ValueError("Unknown retirement contract")
        required.add("collection_mqtt_retirement_v1")
    if "tls_contract" in value:
        if type(value["tls_contract"]) is not int or value["tls_contract"] != 1:
            raise ValueError("Unknown collection TLS contract")
        required.add("collection_verified_mssql_tls_v1")
    if "authorization_contract" in value:
        if type(value["authorization_contract"]) is not int or value["authorization_contract"] != 1:
            raise ValueError("Unknown collection authorization contract")
        required.add("collection_object_authorization_v1")
    if "adapter_contract" in value:
        if type(value["adapter_contract"]) is not int or value["adapter_contract"] != 1:
            raise ValueError("Unknown adapter contract")
        required.add("collection_adapter_pinning_v1")
    if value.get("credential_contract") or value.get("credential_audit"):
        if value.get("credential_contract") != 1 or not isinstance(value.get("credential_audit"), list):
            raise ValueError("Unknown credential contract")
        required.add("collection_credential_rotation_v1")
    if value.get("checkpoints"):
        from ..collection.checkpoints import EditorCheckpoint
        if not isinstance(value["checkpoints"], dict):
            raise ValueError("Unknown checkpoint schema")
        for item in value["checkpoints"].values():
            if item["editor"].get("kind") == "mqtt.subscription":
                required.add("collection_mqtt_retirement_v1")
            else:
                EditorCheckpoint.model_validate(item["editor"])
            if item["editor"].get("values", {}).get("read_method") == "sql" or item["editor"].get("values", {}).get("sql"):
                required.add("collection_sql_source_v1")
            if item["editor"].get("values", {}).get("schedule_kind") == "daily":
                required.add("collection_daily_schedule_v1")
            required.update(mapping_capabilities(item["editor"].get("columns", [])))
        required.add("collection_editor_checkpoint_v1")
    if value.get("legacy_import", {}).get("ownership_transferred"):
        required.add("collection_legacy_handover_v1")
    if value.get("brokers"):
        required.add("collection_mqtt_retirement_v1")
    for application in value.get("applications", {}).values():
        if "request_policy" in application:
            from ..collection.dingtalk_policy import DingTalkRequestPolicy
            DingTalkRequestPolicy.model_validate(application["request_policy"])
            required.add("collection_dingtalk_request_policy_v1")
    if value.get("databases"):
        required.add("database_collection_polling_v1")
        if any(item.get("engine") == "sqlite" for item in value["databases"].values()):
            required.add("collection_sqlite_source_v1")
    if any(item.get("database", "JEV_SC") != "JEV_SC" for item in value.get("targets", {}).values()):
        required.add("collection_target_database_v1")
    for task in value.get("tasks", {}).values():
        if task.get("archived") and task.get("releases"):
            required.add("collection_task_retirement_v1")
        definitions = [task["draft"]] + [r["definition"] for r in task.get("releases", [])]
        for definition in definitions:
            if definition.get("source", {}).get("query") is not None:
                required.add("collection_sql_source_v1")
            if definition.get("execution", {}).get("daily_at") is not None:
                required.add("collection_daily_schedule_v1")
            required.update(mapping_capabilities((definition.get("sink", {}).get("table_schema") or {}).get("columns", [])))
            kind = definition["source"]["kind"]
            version = definition["source"].get("adapter_version", 1)
            from ..collection.catalog import capability as adapter_capability
            retired_v1 = kind == "mqtt.subscription" and type(version) is int and version == 1
            if not retired_v1 and not adapter_capability(kind, version):
                raise ValueError("Unknown collection adapter version")
            capability = {"dingtalk.attendance": "dingtalk_collection_store_v1",
                          "mqtt.subscription": "collection_mqtt_retirement_v1",
                          "database.reader": "database_collection_polling_v1"}.get(kind)
            if capability is None:
                raise ValueError("Unknown collection source")
            required.add(capability)
    return required



def principal_capabilities(payload):
    value = json.loads(payload)
    if (not isinstance(value, dict) or value.get("schema") != 1 or not isinstance(value.get("accounts"), dict)
            or type(value.get("revision")) is not int):
        raise ValueError("Unknown collection principal schema")
    # Even archived identities retain authorization history and cannot be reused.
    required = {"collection_object_authorization_v1"}
    if "audit_archive_contract" in value:
        if type(value["audit_archive_contract"]) is not int or value["audit_archive_contract"] != 1:
            raise ValueError("Unknown principal audit archive contract")
        required.add("collection_principal_audit_archive_v1")
    return required

def gateway_capabilities(rows):
    required = set()
    for kind, payload in rows:
        value = json.loads(payload)
        if kind == "endpoints":
            if value.get("multiple_queries", False):
                required.add("multiple_queries")
            if value.get("request_format", "json") == "form":
                required.add("form_requests")
            for param in value.get("parameters", []):
                if str(param.get("type", "")).startswith("array_"):
                    required.add("array_parameters")
                if param.get("type") == "date":
                    required.add("date_parameters")
        elif ((kind == "apps" and value.get("rate_limit_per_minute", 0) > 0)
              or (kind == "settings" and value.get("id") == "access-policy" and
                  (value.get("enabled") or value.get("allow_cidrs") or value.get("deny_cidrs")))):
            required.add("gateway_access_policy")
    return required


def storage_profile_capabilities(payload):
    from ..storage_portability import valid_current_profile
    if not valid_current_profile(json.loads(payload)):
        raise ValueError('Unknown current storage profile')
    return {'storage_current_profile_v1'}


def read_sqlite(path, *, legacy=False):
    if not path.exists():
        return set()
    required = set()
    with closing(sqlite_connect(path.as_uri() + "?mode=ro", uri=True, timeout=.3)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if legacy and "gateway_objects" not in tables:
            raise ValueError("Unknown gateway schema")
        if "kingdee_settings" in tables:
            row = db.execute("SELECT value_json FROM kingdee_settings WHERE name=?",
                             ("storage-current-profile-v1",)).fetchone()
            if row:
                required |= storage_profile_capabilities(row[0])
            row = db.execute("SELECT value_json FROM kingdee_settings WHERE name=?",
                             ("collection-workspace-v1",)).fetchone()
            if row:
                required |= collection_capabilities(row[0])
            row = db.execute("SELECT value_json FROM kingdee_settings WHERE name=?",
                             ("collection-principals-v1",)).fetchone()
            if row:
                required |= principal_capabilities(row[0])
        if "gateway_objects" in tables:
            required |= gateway_capabilities(db.execute("SELECT kind,payload FROM gateway_objects"))
    return required


def required_capabilities(root, saved):
    """SELECT only; external failures must not substitute the adjacent SQLite file."""
    try:
        engine = saved.get("JEV_STORAGE_ENGINE", "sqlite").strip().lower() or "sqlite"
        if engine in {"mssql", "mysql"}:
            with (closing(connect_external(saved | {"JEV_STORAGE_TARGET": engine})) as db,
                  closing(db.cursor()) as cursor):
                settings = "dbo.JEV_KingdeeSettings" if engine == "mssql" else "kingdee_settings"
                gateway = "dbo.JEV_GatewayObjects" if engine == "mssql" else "gateway_objects"
                # These are mandatory tables in an initialized unified core.
                # No schema creation, migration, UPDATE or COMMIT is performed here.
                cursor.execute(f"SELECT value_json FROM {settings} WHERE name=%s",
                               ("collection-workspace-v1",))
                row = cursor.fetchone()
                required = collection_capabilities(row[0]) if row else set()
                cursor.execute(f"SELECT value_json FROM {settings} WHERE name=%s", ("collection-principals-v1",))
                row = cursor.fetchone()
                if row:
                    required |= principal_capabilities(row[0])
                cursor.execute(f"SELECT value_json FROM {settings} WHERE name=%s", ("storage-current-profile-v1",))
                row = cursor.fetchone()
                if row:
                    required |= storage_profile_capabilities(row[0])
                cursor.execute(f"SELECT kind,payload FROM {gateway}")
                required |= gateway_capabilities(cursor)
            return required
        if engine != "sqlite":
            raise ValueError("Unknown storage engine")
        return (read_sqlite(no_links(root / "sqlite.db")) |
                read_sqlite(no_links(root / "gateway" / "gateway.sqlite3"), legacy=True))
    except Exception as exc:
        raise ReleaseError("无法只读确认核心/采集/网关数据兼容性；拒绝启动/回退，未使用备用库。") from exc
