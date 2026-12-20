"""Explicit connection lifecycle; no task publication or business writes here."""
from copy import deepcopy
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException

from .core.integrations.configuration import _identifier
from .core.kingdee.mapping import fingerprint
from .directory_access import forget
from . import organizations as orgs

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
    if kind == "target" and any(isinstance(route,dict) and (route.get("binding") or {}).get("profile_id") == identifier
                                for route in value.get("target_options", {}).get("org_routes", [])):
        return True
    return value.get("source_id" if kind == "source" else "target_profile_id") == identifier


def outdated_scope(part, kind, profile):
    if not refers(part, kind, profile["id"]):
        return False
    if kind == "source":
        return part.get("source_database", profile["database"]) != profile["database"]
    for route in part.get("target_options", {}).get("org_routes", []):
        if isinstance(route,dict) and (route.get("binding") or {}).get("profile_id") == profile["id"]:
            return any(route["binding"].get(k) != profile.get(k) for k in IDENTITY[kind])
    proof = part.get("target_options", {}).get("reference_binding") or {}
    return (part.get("target_account", profile["account_id"]) != profile["account_id"]
            or any(proof.get(k, profile.get(k)) != profile.get(k) for k in IDENTITY[kind]))


def usage(service, kind, identifier):
    value = current(service, kind, identifier)
    references = []
    snapshots = {}
    for item in service.store.settings("integration-config:"):
        release = item.get("_release", {})
        published = release.get("published", True)
        # A never-published record retains the original draft in the outer
        # envelope. Only its current draft can reference a connection.
        draft = release.get("draft") or ({} if published else item)
        live_ref = published and refers(item, kind, identifier)
        draft_ref = refers(draft, kind, identifier)
        if live_ref or draft_ref:
            active = bool(live_ref and item.get("enabled"))
            snapshots[item["id"]] = fingerprint(item)
            references.append({"kind": "task", "id": item["id"],
                "name": (draft.get("name") if draft_ref else None) or item.get("name") or item["id"],
                "outdated": bool((live_ref and outdated_scope(item, kind, value)) or outdated_scope(draft, kind, value)),
                "enabled": active, "published": live_ref,
                "draft": draft_ref, "version": item.get("version", 1),
                "revision": release.get("revision", item.get("version", 1)),
                "paused": bool(release.get("paused_by_binding") and live_ref)})
    if kind == "source":
        for item in service.store.settings("mapping:"):
            if refers(item, kind, identifier):
                references.append({"kind": "mapping", "id": item["id"], "name": item.get("name") or item["id"], "enabled": True})
    active = [row for row in references if row["enabled"]]
    return {"id": identifier, "kind": kind, "connection_revision": fingerprint(value),
            "references": references, "sync_revision": fingerprint(snapshots),
            "destinations": [{"id": alt["id"], "name": alt.get("name") or alt["id"], "revision": fingerprint(alt),
                              "address": (f"{alt['server']}:{alt['port']}" if kind == "source" else alt["base_url"]),
                              "scope": alt["database" if kind == "source" else "account_id"]}
                             for alt in service.store.settings(PREFIX[kind]) if alt["id"] != identifier],
            "can_delete": not references, "can_rebind": not active,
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
    managed = service.store.setting(orgs.KEY) is not None if not payload.independent else True
    if not previous and not payload.organization_ids and managed:
        raise HTTPException(422,'创建连接前请选择组织分类。')
    if managed or payload.organization_ids is not None:
        if payload.sync_revision or payload.destination_id:
            raise HTTPException(422,'保存连接不能同时修改任务引用。')
        return independent_save(service,kind,identifier,previous,payload,rebind)
    if payload.sync_revision or payload.destination_id:
        if not previous or not payload.confirm_rebind or not payload.expected_revision:
            raise HTTPException(409, "请重新核对连接与引用任务并确认同步。")
        return sync_references(service, kind, identifier, previous, payload, rebind)
    if rebind:
        report = usage(service, kind, identifier)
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
        if previous:
            forget(service, identifier)  # Discard the retired directory credential on explicit save.
    return public(current(service, kind, identifier))


def independent_save(service,kind,identifier,previous,payload,rebind):
    store=service.store
    if previous:
        check_revision(previous,payload.expected_revision,required=True)
    elif payload.expected_revision:
        raise HTTPException(409,'连接已删除，请刷新列表。')
    if rebind and not payload.confirm_rebind:
        raise HTTPException(409,'请明确确认更换服务器、数据库或账套。')
    if previous and (rebind or payload.config.get('username')!=previous.get('username')) and not payload.password:
        raise HTTPException(422,'更换服务器、数据库、账套或账号时必须重新输入密码。')
    key=PREFIX[kind]+identifier
    expected={key:previous}
    prepare=service.sources.save_source if kind=='source' else service.targets.save
    dest=prepare(payload.config,payload.password,allow_rebind=True,prepare_only=True)
    if previous and not payload.password:
        # A deliberate save on the original host upgrades an old DPAPI credential.
        # On a different host report the password field, never discard the old value.
        from .integration_credentials import PREFIX as portable_prefix, credential
        ciphertext = dest['password_encrypted']
        if not ciphertext.startswith(portable_prefix):
            dest['password_encrypted'] = credential(store,kind,credential(store,kind,ciphertext,decrypt=True))
    changes={key:dest}
    if payload.organization_ids is not None:
        old=store.setting(orgs.KEY)
        assigned=orgs.assign(old,kind,identifier,payload.organization_ids,payload.organization_revision)
        if assigned!=old:
            expected[orgs.KEY]=old
            changes[orgs.KEY]=assigned
    paused=[]
    if rebind:
        # Never normalize, rewrite or publish a dependent draft. Only stop running
        # consumers that would otherwise follow the changed address silently.
        if kind=='source' and any(r.get('source_id')==identifier for r in store.settings('mapping:')):
            raise HTTPException(409,'仍有旧版映射使用此来源，请先解除映射或新建连接。')
        for task in store.settings('integration-config:'):
            if not refers(task,kind,identifier):continue
            if store.unresolved_task_command(task['id']):
                raise HTTPException(409,'连接存在未确认的投递命令，请先在集成执行核对原单，再更换地址。')
            if not task.get('enabled'):continue
            name='integration-config:'+task['id']
            expected[name]=task
            next_task=deepcopy(task)
            next_task.update(enabled=False,status='disabled')
            release=next_task.setdefault('_release',{'schema':1,'published':True})
            release['revision']=release.get('revision',task.get('version',1))+1
            release['paused_by_binding']=True
            changes[name]=next_task
            paused.append(task['id'])
    try:
        if len(changes)==1:
            store.compare_and_put_setting(key,previous,dest)
        else:
            store.compare_and_archive_settings(expected,changes,'integration-maintenance:connection:'+uuid4().hex,
                {'kind':kind,'connection_id':identifier,'paused':paused,'at':datetime.now(UTC).isoformat()})
    except ValueError as exc:
        raise HTTPException(409,'连接或组织已变化，请刷新后重试。') from exc
    if previous and kind=='target':forget(service,identifier)
    return public(dest) | {'paused_count':len(paused)}


def sync_references(service, kind, identifier, previous, payload, rebind):
    """Only maintenance of binding identity, never publishing a draft or silently enabling it."""
    report = usage(service, kind, identifier)
    if report["sync_revision"] != payload.sync_revision:
        raise HTTPException(409, "引用任务已变化，请重新打开连接并确认同步范围。")
    if any(r["kind"] != "task" for r in report["references"]):
        raise HTTPException(409, "还有旧映射引用此连接，请先解除映射引用。")
    key = PREFIX[kind] + identifier
    expected = {key: previous}
    replacements = {key: previous}
    if payload.destination_id:
        if rebind or payload.password or payload.destination_id == identifier:
            raise HTTPException(422, "切换至另一条连接时不能同时编辑原连接。")
        dest = current(service, kind, payload.destination_id)
        check_revision(dest, payload.destination_revision, required=True)
        expected[PREFIX[kind] + dest["id"]] = dest
        replacements.update(expected)
    else:
        if rebind and not payload.password:
            raise HTTPException(422, "更换连接定位时必须重新输入密码。")
        prepare = service.sources.save_source if kind == "source" else service.targets.save
        dest = prepare(payload.config, payload.password, allow_rebind=True, prepare_only=True)
        replacements[key] = dest
    changed = any(previous.get(k) != dest.get(k) for k in (*IDENTITY[kind], "id"))
    paused, touched, prior_reviews = [], [], {}
    now = datetime.now(UTC).isoformat(timespec="microseconds")
    for ref in report["references"]:
        name = "integration-config:" + ref["id"]
        old = service.store.setting(name)
        if not old:
            raise HTTPException(409, "任务已删除，请刷新引用列表。")
        if not changed and not ref["outdated"]:
            continue
        value = deepcopy(old)
        release = value.setdefault("_release", {"schema": 1, "published": True})
        for area, part in (("task", value), ("draft", release.get("draft", {}))):
            if not refers(part, kind, identifier):
                continue
            if part.get("target_options", {}).get("org_routes"):
                raise ValueError("请先移除并重新审核任务的组织绑定，再改绑连接。")
            stale = outdated_scope(part, kind, previous)
            if kind == "source":
                part.update(source_id=dest["id"], source_database=dest["database"])
            else:
                part.update(target_profile_id=dest["id"], target_account=dest["account_id"])
                opts = part.setdefault("target_options", {})
                if stale or any(previous.get(k) != dest.get(k) for k in IDENTITY[kind]):
                    # Never reuse evidence collected in another account. Preserve user mappings and task policies.
                    for k in ("target_metadata_review", "confirmation_review_binding", "confirmation_records",
                              "target_default_evidence", "reference_binding", "reference_resolution"):
                        if k in opts:
                            prior_reviews.setdefault(ref["id"], {}).setdefault(area, {})[k] = opts.pop(k)
                elif (opts.get("reference_binding") or {}).get("profile_id") == identifier:
                    opts["reference_binding"]["profile_id"] = dest["id"]
        if kind == "source":
            _identifier(dest["database"], "来源库或命名空间")
        if ref["published"]:
            pending = service.store.unresolved_task_command(ref["id"])
            if pending:
                raise HTTPException(409, f"{ref['name']} 有未确认的命令 {pending}，请先核对原单。")
        if ref["enabled"]:
            value.update(enabled=False, status="disabled")
            release["paused_by_binding"] = True
            paused.append(ref["id"])
        release.update(revision=ref["revision"] + 1, modified_at=now)
        expected[name], replacements[name] = old, value
        touched.append(ref["id"])
    if usage(service, kind, identifier)["sync_revision"] != payload.sync_revision:
        raise HTTPException(409, "任务已变化，未同步，请刷新。")
    # The caller holds the dispatch writer gate. CAS commits the stopped task set and connection together.
    try:
        service.store.compare_and_archive_settings(expected, replacements,
            "integration-maintenance:binding:" + uuid4().hex,
            {"kind":kind, "at":now, "previous_id":identifier, "destination_id":dest["id"],
             "previous_scope":{k:previous[k] for k in IDENTITY[kind]}, "tasks":touched, "paused":paused,
             "previous_reviews":prior_reviews})
    except ValueError as exc:
        raise HTTPException(409, "连接或任务已变化，未同步，请重新读取。") from exc
    if kind == 'target' and not payload.destination_id and (changed or previous['username'] != dest['username']):
        forget(service, identifier)
    return public(dest) | {"sync_result": {"updated":len(touched), "paused":len(paused),
            "references":len(report["references"]), "switched":bool(payload.destination_id)}}


def delete(service, kind, identifier, expected_revision):
    value = current(service, kind, identifier)
    if any(row[kind+'_id']==identifier for row in orgs.rows(service.store)):
        raise HTTPException(409,'请先在组织管理解除该连接，再删除。')
    check_revision(value, expected_revision, required=True)
    report = usage(service, kind, identifier)
    if report["references"]:
        raise HTTPException(409, "连接仍被任务草稿、发布配置或映射引用，请先更换/移除引用：" + summary(report["references"]))
    try:
        service.store.archive_and_delete_setting(PREFIX[kind] + identifier, value,
            f"integration-deleted-connection:{kind}:{identifier}:{uuid4().hex}")
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if kind == 'target':
        forget(service, identifier)
    return {"id": identifier, "deleted": True, "history_preserved": True, "recovery_snapshot_saved": True, "target_written": False}
