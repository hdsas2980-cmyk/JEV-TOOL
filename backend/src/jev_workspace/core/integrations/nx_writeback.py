"""Opt-in NX result writeback through two fixed stored procedures.

No SQL supplied by an HTTP caller, no extra identity store, no background retry.
The saved command retains the small writeback outcome beside its target response.
"""

from __future__ import annotations

import logging
import re
from xml.etree.ElementTree import Element, SubElement, tostring

from jev_workspace import mssql_tls
from jev_workspace.db_drivers import mssql_connect
from jev_workspace.integration_credentials import credential

from .delivery_receipt import verify_command
from .entry_receipts import positive
from .org_routing import MASTER_TYPES, master_key

_LOG = logging.getLogger(__name__)


# Only fixed diagnostics may reach the batch UI; never relay driver text or SQL.
_SQL_ERRORS = {
    8144: "SQL Server 8144：回填过程参数不匹配，请核对 NX 库的过程版本。",
    15517: "SQL Server 15517：无法以过程所有者执行，请管理员核对 NX 库所有者与 dbo 映射。",
    2812: "SQL Server 2812：未找到回填过程，请核对 NX 来源库和过程安装。",
    229: "SQL Server 229：权限不足，请核对 NX 回填过程执行权限。",
    1222: "SQL Server 1222：等待锁超时，请在 NX 保存完成后补回填。",
}


def batch_error(result):
    state = (result.get("response") or {}).get("nx_writeback") or {}
    if state.get("success") is False:
        detail = state.get("message")
        if detail in _SQL_ERRORS.values():
            return "NX 回填失败，" + detail
        return "NX 回填失败，请核对来源、回填过程和执行权限。"
    return ""


def validate(config):
    value = config.target_options.get("nx_writeback")
    if value is None:
        return None
    if (
        not isinstance(value, dict)
        or set(value) != {"template_id"}
        or type(value["template_id"]) is not int
        or value["template_id"] <= 0
    ):
        raise ValueError("NX 回填须填写正整数来源模板 ID；不启用时移除回填配置。")
    root = config.source_entities[0] if config.source_entities else None
    if (
        not root
        or root.kind != "table"
        or root.schema != "dbo"
        or root.key.casefold() != "recordid"
        or not config.target_options.get("org_routes")
    ):
        raise ValueError(
            "NX 回填须使用 dbo 实体主表、RecordID 唯一键和已配置的组织路由。"
        )
    if config.target_type not in MASTER_TYPES and (
        config.target_type,
        root.name,
    ) not in {("purchase_order", "MMPO"), ("purchase_in_stock", "IO")}:
        raise ValueError("该业务单据尚未验证分录来源对应，不能启用 NX 自动回填。")
    return value


def _params(service, config, result, data=None):
    option = validate(config)
    mutation = (result.get("response") or {}).get("mutation") or {}
    scope = mutation.get("org_scope") or {}
    root = config.source_entities[0]
    if (
        scope.get("source_id") != config.source_id
        or scope.get("source_database") != config.source_database
        or scope.get("source_table") != root.schema + "." + root.name
        or scope.get("account_id") != config.target_account
        or scope.get("master") != (config.target_type in MASTER_TYPES)
        or mutation.get("nx_writeback") != option
    ):
        raise ValueError("NX 回填配置与本次目标回执的来源或账套不一致。")
    key = str(scope.get("source_key", ""))
    if not re.fullmatch(r"-?[0-9]{1,19}", key) or not -(2**63) <= int(key) < 2**63:
        raise ValueError("NX 回填需要 bigint RecordID，不能使用单号替代。")
    fid = int(positive(result.get("kingdee_fid")))
    exists = result.get("kingdee_document_exists")
    if type(exists) is not bool or (
        result.get("kingdee_status_verified") is not True
        and result.get("kingdee_query_status") != ("found" if exists else "not_found")
    ):
        raise ValueError(
            "目标当前状态尚未核验，NX 未回填；请检查目标查询权限和网络后重试。"
        )
    values = {
        "TemplateID": option["template_id"],
        "SourceTable": root.name,
        "RecordID": int(key),
        "OrgID": scope["org_code"],
        "FID": fid,
        "StatusName": (
            result.get("kingdee_document_status_name")
            if result.get("kingdee_status_verified") is True
            else None
        ),
        "Operation": mutation["operation"],
        "TargetExists": exists,
    }
    if scope["master"]:
        from .org_delivery import org_names

        values["OrgName"] = org_names(service.store).get(
            scope["org_code"], scope["org_code"]
        )
        # Use only the current assembled master, never an account FID or a stale receipt.
        # Material groups have a flat payload. Status-only actions may have no model.
        model = (data or {}).get("Model", data) or {}
        for key, param in (("FNumber", "SrcCode"), ("FName", "SrcName")):
            value = model.get(key) if isinstance(model, dict) else None
            if isinstance(value, str) and value.strip():
                values[param] = value
        return "SP_KD_MDB_WriteBack", values
    entry = (result.get("response") or {}).get("entry_receipt") or {}
    if mutation.get("entry_plan"):
        if entry.get("state") != "ready" or not entry.get("rows"):
            raise ValueError(
                "金蝶分录回执未完成来源行核验，NX 未回填；请核对本次回执。"
            )
        tree = Element("entries")
        for row in entry["rows"]:
            SubElement(
                tree,
                "e",
                key=str(row["source_entry_key"]),
                id=positive(row["entry_id"]),
            )
        values["Entries"] = tostring(tree, encoding="unicode")
    return "SP_KD_MM_WriteBack", values


def _execute(service, config, proc, values):
    source = service.sources._source(config.source_id)
    if source["database"] != config.source_database:
        raise ValueError("NX 回填连接的数据库已改变，未执行回填。")
    binding = config.target_options.get("source_binding")
    if not binding or any(
        source.get(k) != binding.get(k) for k in ("server", "port", "database")
    ):
        raise ValueError(
            "NX 回填来源连接与任务确认的服务器、端口或数据库不一致，请重新核对组织绑定。"
        )
    password = credential(
        service.store, "source", source.get("password_encrypted", ""), decrypt=True
    )
    db = mssql_connect(
        server=source["server"],
        port=int(source["port"]),
        user=source["username"],
        password=password,
        database=source["database"],
        login_timeout=5,
        timeout=10,
        charset="UTF-8",
        **mssql_tls.source_options(source.get("tds_version")),
        read_only=False,
        appname="JEV NX result writeback",
        autocommit=True,
    )
    try:
        with db.cursor() as cur:
            cur.execute("SET LOCK_TIMEOUT 5000")
            # Names below are exclusively produced by _params; all data is bound.
            sql = "DECLARE @f int,@m nvarchar(256); EXEC dbo." + proc + " "
            sql += ",".join("@" + key + "=%s" for key in values)
            sql += ",@OutFlag=@f OUTPUT,@OutMsg=@m OUTPUT; SELECT @f,@m;"
            cur.execute(sql, tuple(values.values()))
            while cur.description is None:
                if not cur.nextset():
                    raise ValueError("NX 回填过程未返回执行结果。")
            row = cur.fetchone()
            if not row or row[0] != 1:
                raise ValueError(
                    str(row[1]) if row and row[1] else "NX 回填过程返回失败。"
                )
    finally:
        db.close()


def _finish_master_retry(service, config, result):
    """Only acknowledge the current owner's NX receipt. Never replay a target command."""
    mutation = result["response"]["mutation"]
    scope = mutation["org_scope"]
    store = service.store
    record = store.setting(master_key(scope)) or {}
    if (
        record.get("state") != "bound"
        or record.get("scope") != scope
        or record.get("fid") != str(result["kingdee_fid"])
    ):
        return
    if record.get("binding_writeback_pending"):
        from .org_storage import finish_binding_writeback

        finish_binding_writeback(store, record)
        return
    command = record["command"]
    if not command.startswith("kdx-"):
        return
    old = store.get(command) or {}
    response = old.get("response") or {}
    original = response.get("mutation") or {}
    if (
        message(old)
        and original.get("org_scope") == scope
        and original.get("nx_writeback") == mutation["nx_writeback"]
        and old.get("source_system") == "nx-task:" + config.id
        and old.get("source_version") == record.get("version")
        and str(old.get("kingdee_fid")) == record["fid"]
        and store.setting("integration-command-target:" + command)
        == service._command_binding(config)
    ):
        store.update(
            command, response_json={**response, "nx_writeback": {"success": True}}
        )


def apply(service, config, result, *, verified=False, data=None):
    """Preserve target outcome; annotate only local writeback success/failure."""
    if validate(config) is None:
        return result
    if not verified:
        verify_command(service, result)
    if not result.get("kingdee_fid"):
        return (
            result  # Target rejected before a usable identity: nothing to write back.
        )
    try:
        proc, params = _params(service, config, result, data)
        _execute(service, config, proc, params)
        outcome = {"success": True}
    except ValueError as exc:
        outcome = {"success": False, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - never erase the remote business result
        code = exc.args[0] if exc.args and type(exc.args[0]) is int else None
        _LOG.warning(
            "NX result writeback failed: %s code=%s command=%s",
            type(exc).__name__, code, result.get("command_id") or result.get("outbox_id"),
        )
        outcome = {
            "success": False,
            "message": _SQL_ERRORS.get(
                code, "请检查 NX 连接、回填过程安装和执行权限后重新提交。"
            ),
        }
    response = dict(result.get("response") or {})
    response["nx_writeback"] = outcome
    result["response"] = response
    command = result.get("outbox_id") or result.get("command_id")
    try:
        if command:
            service.store.update(command, response_json=response)
        elif outcome["success"] and config.target_type in MASTER_TYPES:
            _finish_master_retry(service, config, result)
    except Exception as exc:  # noqa: BLE001 - writeback itself may already have committed
        _LOG.warning("NX writeback receipt persistence failed: %s", type(exc).__name__)
        response["nx_writeback"] = {
            "success": False,
            "message": "回填回执保存失败，请重新提交以核对；不要手工重建目标资料。",
        }
    return result


def message(result):
    state = (result.get("response") or {}).get("nx_writeback") or {}
    if state.get("success") is False:
        return "NX 回填未完成：" + state.get("message", "请检查数据库后重新提交。")
    return ""


def retry_document_writeback(service, config, record_id):
    """Repair the last receipt before reading current NX IDs, not replaying target writes."""
    option = validate(config)
    if option is None or config.target_type in MASTER_TYPES:
        return
    history = service.store.source_history(
        "nx-task:" + config.id, config.target_type, str(record_id)
    )
    binding = service._command_binding(config)
    for old in history:
        mutation = (old.get("response") or {}).get("mutation") or {}
        scope = mutation.get("org_scope") or {}
        if (
            scope.get("source_id") != config.source_id
            or scope.get("source_database") != config.source_database
            or scope.get("source_table")
            != config.source_entities[0].schema + "." + config.source_entities[0].name
            or scope.get("account_id") != config.target_account
        ):
            continue
        # Only the latest command for this exact source/account can supply current IDs.
        if not mutation.get("nx_writeback") or not old.get("kingdee_fid"):
            return
        if (
            mutation["nx_writeback"] != option
            or service.store.setting("integration-command-target:" + old["outbox_id"])
            != binding
        ):
            raise ValueError(
                "上次单据回填配置或目标连接已改变，请核对任务配置后重新提交。"
            )
        if (old.get("response") or {}).get("nx_writeback", {}).get("success") is True:
            return
        apply(service, config, old)
        if message(old):
            raise ValueError(message(old) + " 本次未再次调用金蝶写入。")
        return
