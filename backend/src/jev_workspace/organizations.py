"""One organization catalog. Tasks carry an immutable snapshot, never follow a switch."""

from copy import deepcopy
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .core.integrations.org_routing import ORG_PATTERN
from .core.kingdee.mapping import fingerprint

KEY = "integration-organizations:v1"
PREFIX = {"source": "source:", "target": "integration-target:"}
STALE = "组织分类或连接已变化，请在第一步重新选择组织并保存、发布。"


class Organization(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=80)
    code: str = Field(pattern=ORG_PATTERN)
    source_id: str = Field(default="", max_length=64)
    target_id: str = Field(default="", max_length=64)
    revision: str = Field(pattern="^[a-f0-9]{64}$")


def rows(store):
    return (store.setting(KEY) or {}).get("items", [])


def describe(store):
    current = rows(store)
    refs = {row["id"]: [] for row in current}
    for item in store.settings("integration-config:"):
        release = item.get("_release") or {}
        for part, label in [
            (item if release.get("published", True) else {}, "发布版"),
            (release.get("draft") or {}, "草稿"),
        ]:
            opts = part.get("target_options") or {}
            for oid in opts.get("organization_ids") or []:
                if oid in refs:
                    refs[oid].append(
                        {
                            "id": item["id"],
                            "name": part.get("name") or item["id"],
                            "scope": label,
                        }
                    )
    return {
        "revision": fingerprint(current),
        "items": [dict(r, references=refs[r["id"]]) for r in current],
    }


def validate(items):
    codes = set()
    targets = set()
    for item in items:
        code = item["code"].upper()
        if not item["name"].strip() or any(ord(c) < 32 for c in item["name"]):
            raise HTTPException(422, "组织名称不能为空或包含控制字符。")
        if code == "ALL" or code in codes:
            raise HTTPException(409, "组织编码重复或使用了保留值 ALL。")
        codes.add(code)
        if item["target_id"]:
            if item["target_id"] in targets:
                raise HTTPException(
                    409, "目标连接已被其他组织绑定，请先在组织管理中解除原绑定。"
                )
            targets.add(item["target_id"])


def change(store, oid, payload, revision):
    old = store.setting(KEY)
    items = deepcopy((old or {}).get("items", []))
    if fingerprint(items) != revision:
        raise HTTPException(409, "组织分类已变化，请刷新后再保存。")
    if oid and not any(x["id"] == oid for x in items):
        raise HTTPException(404, "组织分类不存在。")
    if payload is None:
        if any(r["references"] for r in describe(store)["items"] if r["id"] == oid):
            raise HTTPException(409, "组织仍被任务引用，请先调整任务并发布。")
        items = [r for r in items if r["id"] != oid]
    else:
        for k, prefix in PREFIX.items():
            key = getattr(payload, k + "_id")
            if key and not store.setting(prefix + key):
                raise HTTPException(
                    422,
                    ("来源" if k == "source" else "目标") + "连接不存在，请重新选择。",
                )
        row = dict(
            payload.model_dump(exclude={"revision"}),
            name=payload.name.strip(),
            id=oid or uuid4().hex,
        )
        if not oid:
            items.append(row)
        else:
            items = [row if r["id"] == oid else r for r in items]
    validate(items)
    try:
        store.compare_and_put_setting(KEY, old, {"items": items})
    except ValueError:
        raise HTTPException(409, "组织分类已变化，请刷新后再保存。") from None
    return describe(store)


def assign(old, kind, identifier, ids, revision):
    items = deepcopy((old or {}).get("items", []))
    if revision != fingerprint(items):
        raise HTTPException(409, "组织分类已变化，请刷新后再保存。")
    if (
        len(ids) != len(set(ids))
        or not set(ids) <= {r["id"] for r in items}
        or (kind == "target" and len(ids) > 1)
    ):
        raise HTTPException(422, "组织分类选择无效；一个目标连接只能归属一个组织。")
    for row in items:
        key = kind + "_id"
        if row["id"] in ids:
            if row[key] and row[key] != identifier:
                raise HTTPException(409, "组织已绑定其他连接，请在组织管理中确认切换。")
            row[key] = identifier
        elif row[key] == identifier:
            row[key] = ""
    return {"items": items}


def snapshot(store, ids):
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 64
        or any(not isinstance(x, str) for x in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("请选择不重复的组织分类。")
    directory = {r["id"]: r for r in rows(store)}
    routes = []
    source = None
    for oid in ids:
        item = directory.get(oid)
        if not item:
            raise ValueError("所选组织分类不存在，请重新选择。")
        if source and item["source_id"] != source["id"]:
            raise ValueError("同一任务的组织必须共用一个 NX 来源连接。")
        source = (
            store.setting("source:" + item["source_id"]) if item["source_id"] else None
        )
        target = (
            store.setting("integration-target:" + item["target_id"])
            if item["target_id"]
            else None
        )
        if not source or not target:
            raise ValueError("所选组织缺少来源或目标连接，请在组织管理中补齐。")
        proof = {k: target[k] for k in ("base_url", "system", "account_id")}
        routes.append(
            {"org_code": item["code"], "binding": dict(proof, profile_id=target["id"])}
        )
    if len({r["binding"]["base_url"] for r in routes}) != 1 or len(
        {r["binding"]["account_id"] for r in routes}
    ) != len(routes):
        raise ValueError("所选组织须使用同一金蝶服务，且数据中心不能重复。")
    return {
        "source_id": source["id"],
        "source_database": source["database"],
        "source_binding": {k: source[k] for k in ("server", "port", "database")},
        "org_routes": routes,
    }


def verify(store, config):
    opts = config.target_options
    if "organization_ids" not in opts:
        return
    snap = snapshot(store, opts["organization_ids"])
    target = snap["org_routes"][0]["binding"]
    if (
        config.source_id != snap["source_id"]
        or config.source_database != snap["source_database"]
        or opts.get("source_binding") != snap["source_binding"]
        or opts.get("org_routes") != snap["org_routes"]
        or config.target_profile_id != target["profile_id"]
        or config.target_account != target["account_id"]
    ):
        raise ValueError(STALE)


def verify_draft(store, value, *, required=False):
    from types import SimpleNamespace

    opts = value.get("target_options", {})
    if not isinstance(opts, dict):
        raise HTTPException(422, "任务选项格式错误，请重新选择组织分类。")
    if "organization_ids" not in opts:
        # Allow incomplete drafts, never publish a hand-written binding once managed.
        if (
            required
            or opts.get("org_routes")
            or value.get("source_id")
            or value.get("target_profile_id")
        ) and store.setting(KEY) is not None:
            raise HTTPException(
                409, "请在第一步选择组织分类，不能直接指定来源或目标连接。"
            )
        return
    try:
        verify(store, SimpleNamespace(**value))
    except (AttributeError, ValueError) as exc:
        raise HTTPException(
            409, str(exc) if isinstance(exc, ValueError) else STALE
        ) from None
