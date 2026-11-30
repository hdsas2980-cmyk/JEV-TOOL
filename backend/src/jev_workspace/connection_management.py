"""Explicit connection lifecycle; no task publication or business writes here."""
from uuid import uuid4

from fastapi import HTTPException

from .core.kingdee.mapping import fingerprint

PREFIX = {"source": "source:", "target": "integration-target:"}
IDENTITY = {"source": ("server", "port", "database"), "target": ("system", "base_url", "account_id")}


def current(service, kind, identifier):
    value = service.store.setting(PREFIX[kind] + identifier)
    if value is None:
        raise HTTPException(404, "连接不存在或已删除，请刷新列表。")
    return value


def public(value):
    return {key: item for key, item in value.items() if key != "password_encrypted"} | {
        "password_saved": bool(value.get("password_encrypted")), "connection_revision": fingerprint(value)}


def refers(value, kind, identifier):
    return value.get("source_id" if kind == "source" else "target_profile_id") == identifier


def usage(service, kind, identifier):
    value = current(service, kind, identifier)
    references, task_ids = [], set()
    for item in service.store.settings("integration-config:"):
        published = item.get("_release", {}).get("published", True)
        draft = item.get("_release", {}).get("draft", {})
        if refers(item, kind, identifier) or refers(draft, kind, identifier):
            task_ids.add(item["id"])
            active = bool(published and refers(item, kind, identifier) and item.get("enabled"))
            references.append({"kind": "task", "id": item["id"], "name": item.get("name") or item["id"], "enabled": active})
    for archived in service.store.settings("integration-deleted-config:"):
        item = archived.get("config", {})
        if refers(item, kind, identifier) or refers(item.get("_release", {}).get("draft", {}), kind, identifier):
            task_ids.add(item["id"])
    if kind == "source":
        for item in service.store.settings("mapping:"):
            if refers(item, kind, identifier):
                references.append({"kind": "mapping", "id": item["id"], "name": item.get("name") or item["id"], "enabled": True})
    commands = service.store.connection_unresolved_commands(kind, identifier, task_ids)
    active = [row for row in references if row["enabled"]]
    return {"id": identifier, "kind": kind, "connection_revision": fingerprint(value),
            "references": references, "unresolved_commands": commands,
            "can_delete": not references and not commands, "can_rebind": not active and not commands,
            "history_preserved": True}


def check_revision(value, expected, *, required=False):
    if (required and not expected) or (expected and expected != fingerprint(value)):
        raise HTTPException(409, "连接已变化或缺少读取版本，请重新打开后再操作。")


def summary(items):
    return "、".join(f"{x.get('name') or x.get('id') or x.get('command_id')}" for x in items[:8])


def save(service, kind, identifier, payload):
    previous = service.store.setting(PREFIX[kind] + identifier)
    config = payload.config
    fields = IDENTITY[kind]
    def normalized(key, value):
        if key == "port":
            try:
                return int(value)
            except (TypeError, ValueError):
                return value
        return str(value or "").strip().rstrip("/") if key == "base_url" else str(value or "").strip()
    rebind = bool(previous and any(normalized(k, previous.get(k)) != normalized(k, config.get(k, previous.get(k))) for k in fields))
    if previous:
        check_revision(previous, payload.expected_revision, required=rebind)
    if rebind:
        report = usage(service, kind, identifier)
        if report["unresolved_commands"]:
            raise HTTPException(409, "仍有未闭合命令，先在集成执行中核查处理：" + summary(report["unresolved_commands"]))
        active = [row for row in report["references"] if row["enabled"]]
        if active:
            raise HTTPException(409, "请先停用引用任务再修改连接定位；映射引用需先解除：" + summary(active))
        if not payload.confirm_rebind:
            raise HTTPException(409, "修改连接定位需要明确确认影响，不会自动修改、发布或启用引用任务。")
        if not payload.password:
            raise HTTPException(422, "更换服务器、数据库或账套时必须重新输入凭据。")
    if kind == "source":
        service.sources.save_source(config, payload.password, allow_rebind=rebind)
    else:
        service.targets.save(config, payload.password, allow_rebind=rebind)
    return public(current(service, kind, identifier))


def delete(service, kind, identifier, expected_revision):
    value = current(service, kind, identifier)
    check_revision(value, expected_revision, required=True)
    report = usage(service, kind, identifier)
    if report["references"]:
        raise HTTPException(409, "连接仍被任务草稿、发布配置或映射引用，请先更换/移除引用：" + summary(report["references"]))
    if report["unresolved_commands"]:
        raise HTTPException(409, "连接仍有未闭合命令，请先在集成执行中核查处理：" + summary(report["unresolved_commands"]))
    try:
        service.store.archive_and_delete_setting(PREFIX[kind] + identifier, value,
            f"integration-deleted-connection:{kind}:{identifier}:{uuid4().hex}")
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"id": identifier, "deleted": True, "history_preserved": True, "recovery_snapshot_saved": True, "target_written": False}
