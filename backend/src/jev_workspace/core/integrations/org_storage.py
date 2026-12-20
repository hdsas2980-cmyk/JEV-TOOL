"""Org records share the outbox transaction and the existing portable core contract.

org-master / org-receipt are durable namespaced records (not event logs).
SQL Server maintains a disposable, transactionally consistent relational read
model for NX. The model is rebuilt on forward migration, never reverse-copied.
"""

from __future__ import annotations

from jev_workspace.core.kingdee.mapping import fingerprint
from jev_workspace.core.persistence import json_dumps, json_loads

from .entry_receipts import positive
from .org_routing import master_key


class BindingConflict(ValueError):
    pass


def _read(store, db, name):
    stmt = store.dml.get_setting(name, for_update=True)
    row = db.execute(stmt.sql, stmt.params).fetchone()
    return json_loads(row[0], {}) if row else None


def _put(store, db, name, value):
    stmt = store.dml.upsert_setting(name, json_dumps(value))
    db.execute(stmt.sql, stmt.params)


def import_verified_master(store, record, *, replace_rejected=False):
    """For reviewed, single-account initial loads only. Never replace a prior owner."""
    scope = record["scope"]
    if (
        not scope.get("master")
        or record.get("state") != "bound"
        or not record.get("number")
    ):
        raise BindingConflict("仅允许已核对编码的主档绑定。")
    require_projection(store)
    name = master_key(scope)
    with store._lock, store._connection as db:
        db.execute("BEGIN IMMEDIATE")
        current = _read(store, db, name)
        if (
            replace_rejected
            and current
            and current.get("state") == "rejected"
            and current.get("scope") == scope
        ):
            current = None
        if current:
            if all(
                current.get(k) == record[k]
                for k in ("scope", "fid", "number", "state", "record_id")
            ):
                return False
            raise BindingConflict("来源已有不同绑定或待核验命令，停止导入。")
        _put(
            store,
            db,
            name,
            {"scope": scope, "state": "pending", "command": record["command"]},
        )
        persist(store, db, record)
        return True


def finish_binding_writeback(store, record):
    """Clear only this binding's pending NX receipt, never a newer owner."""
    name = master_key(record["scope"])
    with store._lock, store._connection as db:
        db.execute("BEGIN IMMEDIATE")
        current = _read(store, db, name)
        if current != record:
            raise BindingConflict("绑定已变化，请重新检查。")
        current.pop("binding_writeback_pending", None)
        _put(store, db, name, current)


def reserve(store, scope, command, fid):
    """Do not allow two concurrent creates for the same unbound master."""
    if not scope.get("master"):
        return
    name = master_key(scope)
    with store._lock, store._connection as db:
        db.execute("BEGIN IMMEDIATE")
        prior = _read(store, db, name)
        if prior and prior.get("state") == "rejected":
            prior = None
        if (
            prior and (prior.get("state") != "bound" or prior.get("scope") != scope)
        ) or ((prior or {}).get("fid") != (str(fid) if fid else None)):
            raise BindingConflict("绑定已变化或已有未确认保存，请核对原命令。")
        _put(
            store,
            db,
            name,
            {"scope": scope, "state": "pending", "command": command, "prior": prior},
        )


def release_rejected(store, scope, command):
    if not scope.get("master"):
        return
    name = master_key(scope)
    with store._lock, store._connection as db:
        db.execute("BEGIN IMMEDIATE")
        item = _read(store, db, name) or {}
        if item.get("command") == command and item.get("state") == "pending":
            _put(
                store,
                db,
                name,
                item.get("prior")
                or {"scope": scope, "state": "rejected", "command": command},
            )


def persist(store, db, record):
    scope, command = record["scope"], record["command"]
    fid = positive(record["fid"])
    if scope["master"]:
        name = master_key(scope)
        prior = _read(store, db, name) or {}
        if (
            prior.get("state") != "pending"
            or prior.get("command") != command
            or prior.get("scope") != scope
        ):
            raise BindingConflict("命令不是当前主档绑定的所有者。")
        if prior.get("prior") and prior["prior"].get("fid") != fid:
            raise BindingConflict("已绑定目标内码发生变化。")
        reverse = "org-target:" + fingerprint([scope["target_scope"], fid])
        owner = _read(store, db, reverse)
        if owner and owner.get("name") != name:
            raise BindingConflict("该账套的目标主键已绑定其他来源主档。")
        _put(store, db, reverse, {"name": name})
    else:
        name = "org-receipt:" + command
        if _read(store, db, name) is not None:
            raise BindingConflict("命令回执已经存在，禁止覆盖。")
    _put(store, db, name, record)
    if store.engine == "mssql":
        project(db.raw, name, record)


DDL = """CREATE TABLE dbo.JEV_OrgIdentity (
    registry_key nvarchar(128) NOT NULL, line_no int NOT NULL,
    org_code nvarchar(32) NOT NULL,
    source_id nvarchar(128) NOT NULL, source_database nvarchar(128) NOT NULL,
    source_table nvarchar(257) NOT NULL, source_key nvarchar(256) NOT NULL,
    record_id nvarchar(128) NOT NULL, command_id nvarchar(128) NOT NULL,
    target_account nvarchar(128) NOT NULL, target_form nvarchar(128) NOT NULL,
    target_fid bigint NOT NULL, target_number nvarchar(256),
    entity nvarchar(128), source_entry_key nvarchar(128) COLLATE Latin1_General_100_BIN2,
    entry_id bigint, receipt_state nvarchar(16) NOT NULL, source_version nvarchar(128), recorded_at nvarchar(40),
    CONSTRAINT PK_JEV_OrgIdentity PRIMARY KEY(registry_key,line_no),
    CONSTRAINT UQ_JEV_OrgSource UNIQUE(command_id,source_entry_key),
    CONSTRAINT UQ_JEV_OrgEntry UNIQUE(command_id,entry_id)
)"""


def project(connection, name, record):
    # No dynamic identifiers; the application is the sole writer of this projection.
    scope = record["scope"]
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM dbo.JEV_OrgIdentity WHERE registry_key=%s", (name,))
        if record["state"] not in ("bound", "ready"):
            return
        rows = [{}] if scope["master"] else record["rows"]
        values = [
            (
                name,
                n,
                scope["org_code"],
                scope["source_id"],
                scope["source_database"],
                scope["source_table"],
                scope["source_key"],
                record["record_id"],
                record["command"],
                scope["account_id"],
                scope["form_id"],
                int(positive(record["fid"])),
                record["number"],
                row.get("entity"),
                row.get("source_entry_key"),
                row.get("entry_id"),
                record["state"],
                record["version"],
                record.get("recorded_at"),
            )
            for n, row in enumerate(rows)
        ]
        # Keep writes in the outbox transaction, but avoid a round trip per entry.
        # 50 x 19 parameters stays below SQL Server's limit even with bound drivers.
        for offset in range(0, len(values), 50):
            batch = values[offset : offset + 50]
            placeholders = "(" + ",".join(["%s"] * len(batch[0])) + ")"
            cursor.execute(
                f"INSERT INTO dbo.JEV_OrgIdentity ({COLUMNS}) VALUES "
                + ",".join([placeholders] * len(batch)),
                tuple(value for row in batch for value in row),
            )


COLUMNS = (
    "registry_key,line_no,org_code,source_id,source_database,source_table,source_key,"
    "record_id,command_id,target_account,target_form,target_fid,target_number,entity,source_entry_key,"
    "entry_id,receipt_state,source_version,recorded_at"
)


PROJECTION_VIEWS = {
    name: f"CREATE VIEW dbo.{name} AS SELECT {COLUMNS} FROM dbo.JEV_OrgIdentity WHERE receipt_state=N'{state}'"
    for name, state in (
        ("V_JEV_MASTER_IDENTITY", "bound"),
        ("V_JEV_ENTRY_RECEIPT", "ready"),
    )
}

_PROJECTION_CHECK = " UNION ALL ".join(
    f"SELECT TOP (0) {COLUMNS} FROM dbo.{name}"
    for name in (*PROJECTION_VIEWS, "JEV_OrgIdentity")
)


def require_projection(store):
    if store.engine != "mssql":
        return
    try:
        with store._lock, store._connection as db:
            db.execute(_PROJECTION_CHECK).fetchall()
    except Exception as exc:
        raise BindingConflict("组织身份投影缺失或不可读，请先完成迁移核验。") from exc


def provision_projection(connection):
    """Only for a fresh JEV MSSQL migration target, within its maintenance window."""
    with connection.cursor() as cursor:
        cursor.execute(DDL)
        for statement in PROJECTION_VIEWS.values():
            cursor.execute(statement)
        cursor.execute(
            "SELECT name,value_json FROM dbo.JEV_KingdeeSettings WHERE name LIKE 'org-master:%' OR name LIKE 'org-receipt:%'"
        )
        records = cursor.fetchall()
    for name, text in records:
        value = json_loads(text, {})
        if value.get("state") == "pending":
            raise BindingConflict("仍有未确认的主档命令，停止切换。")
        if value.get("state") in ("bound", "ready"):
            project(connection, name, value)
        elif value.get("state") not in ("deleted", "rejected"):
            raise BindingConflict("发现无法识别的身份记录，停止切换。")
    connection.commit()


def seed_from_verified_source(
    service, task_id, org_code, record_id, expected_fid, *, apply=False
):
    """One maintenance operation, never called by POST. Read both ends before binding."""
    from jev_workspace.core.integrations.configuration import IntegrationConfig
    from jev_workspace.core.integrations.kingdee.group_binding import task_group_field
    from jev_workspace.core.integrations.kingdee.inspection import OBJECTS
    from jev_workspace.core.integrations.kingdee.target_query import (
        read_target_document,
    )
    from jev_workspace.core.persistence import utc_now
    from jev_workspace.target_catalog import prepare_target_configuration

    from .org_routing import MASTER_TYPES, resolve_route, source_scope

    saved = service.configurations.get(task_id)
    if (
        not saved
        or saved.get("enabled")
        or saved.get("target_type") not in MASTER_TYPES
    ):
        raise BindingConflict("仅允许已发布且停用的主档任务做存量核验。")
    config, route = resolve_route(
        IntegrationConfig.from_dict(saved), org_code, service.targets
    )
    if not route or config.source_entities[0].key.casefold() != "recordid":
        raise BindingConflict("仅允许按 RecordID 定位的组织主档。")
    config, catalog = prepare_target_configuration(service.targets, config)
    form = OBJECTS[config.target_type][0]
    key = service.sources.resolve_integration_record(config, record_id=record_id)
    result = service.sources.integration_preview(
        config,
        record_key=key,
        canonical_record_key=True,
        field_catalog=catalog,
        document_limit=1,
        operation="save",
    )
    if (
        result.get("status") != "sample_validated"
        or result.get("has_more")
        or result.get("errors")
        or len(result.get("documents", [])) != 1
    ):
        raise BindingConflict("来源组装不唯一，拒绝导入。")
    doc = result["documents"][0]
    number = doc["data"].get("Model", {}).get("FNumber")
    if (
        not isinstance(number, str)
        or not number.strip()
        or str(doc["identity"].get("record_id")) != str(record_id)
        or str(key) != str(record_id)
        or str(doc.get("source_key")) != str(key)
    ):
        raise BindingConflict("来源编码或 RecordID 无法确认。")
    reader, _ = service.targets.readonly_inspection(config)
    group = task_group_field(config) if config.target_type == "material_group" else None
    observed = read_target_document(
        reader, form, config.target_type, target_number=number, group_field_key=group
    )
    if (
        not observed.get("kingdee_document_exists")
        or observed.get("kingdee_bill_no") != number
        or observed.get("kingdee_fid") != positive(expected_fid)
        or observed.get("kingdee_forbid_status") == "B"
        or service.targets.command_binding(config) != route["binding"]
        or service.configurations.get(task_id) != saved
    ):
        raise BindingConflict("账套、编码、可用状态或预期内码不一致，拒绝导入。")
    scope = source_scope(config, route, form, key, doc["identity"])
    record = {
        "command": "seed-" + fingerprint([scope, number, expected_fid]),
        "scope": scope,
        "state": "bound",
        "fid": positive(expected_fid),
        "record_id": str(record_id),
        "number": number,
        "version": fingerprint(doc["data"]),
        "recorded_at": utc_now(),
        "rows": [],
    }
    return {
        "verified": True,
        "applied": import_verified_master(service.store, record) if apply else False,
        "org_code": org_code,
        "number": number,
        "fid": record["fid"],
    }
