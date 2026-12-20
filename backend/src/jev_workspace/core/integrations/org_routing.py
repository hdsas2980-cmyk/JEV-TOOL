"""One explicit account per branch; bindings come only from a published task."""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import replace

from jev_workspace.core.kingdee.mapping import fingerprint

# Identity semantics belong to the implemented objects, not their licensed UI module.
MASTER_TYPES = frozenset({
    "department", "customer", "supplier", "material_group", "material",
    "unit_group", "unit", "warehouse",
})
MAX_BRANCHES = 5
ORG_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$"
BINDING_KEYS = {"profile_id", "system", "account_id", "base_url"}


def check_routes(config):
    routes = config.target_options.get("org_routes")
    if "org_routes" not in config.target_options:
        return {}
    if not isinstance(routes, list) or not routes or len(routes) > 64:
        raise ValueError("按组织投递必须配置 1~64 个已确认的目标账套。")
    indexed, accounts, profiles = {}, set(), set()
    for route in routes:
        if not isinstance(route, dict) or set(route) != {"org_code", "binding"}:
            raise ValueError("数据中心绑定信息不完整，请核对目标连接。")
        code, proof = route["org_code"], route["binding"]
        if not isinstance(code, str) or not re.fullmatch(ORG_PATTERN, code):
            raise ValueError("NX orgID 无效，请核对数据中心绑定。")
        if (
            not isinstance(proof, dict)
            or set(proof) != BINDING_KEYS
            or proof["system"] != "kingdee"
            or any(
                not isinstance(v, str) or not v.strip() or v.strip() != v
                for v in proof.values()
            )
        ):
            raise ValueError("组织目标缺少完整、非敏感的连接身份。")
        if (
            code.upper() == "ALL"
            or code.casefold() in {v.casefold() for v in indexed}
            or proof["profile_id"] in profiles
            or proof["account_id"] in accounts
        ):
            raise ValueError("NX orgID、目标连接或数据中心重复，无法确定投递目标。")
        indexed[code] = route
        accounts.add(proof["account_id"])
        profiles.add(proof["profile_id"])
    if len({r["binding"]["base_url"] for r in routes}) != 1 or not any(
        (r["binding"]["profile_id"], r["binding"]["account_id"])
        == (config.target_profile_id, config.target_account)
        for r in routes
    ):
        raise ValueError("组织连接须包含任务原目标，且属于同一金蝶服务环境。")
    return indexed


def require_org_codes(routes, codes):
    if not routes:
        raise ValueError("当前已发布任务未绑定组织，请在任务第一步选择组织后发布。")
    missing = [code for code in codes if not isinstance(code, str) or code not in routes]
    if missing:
        reason = ("组织编码不匹配：" + "、".join(map(str, missing))
                  if all(missing) else "缺少组织编码 org_code")
        raise ValueError(f"{reason}。当前已发布任务可用组织编码：{'、'.join(routes)}。请按组织管理中的编码原样传入。")


def resolve_route(config, code, targets):
    if "organization_ids" in config.target_options:
        from jev_workspace.organizations import verify
        verify(targets.store,config)
    routes = check_routes(config)
    if not routes and code is None:
        return config, None
    require_org_codes(routes, [code])
    route = routes[code]
    proof = route["binding"]
    opts = deepcopy(config.target_options)
    # A target-specific reference proof may never be rewritten using the caller's org.
    selected = replace(
        config,
        target_profile_id=proof["profile_id"],
        target_account=proof["account_id"],
        target_options=opts,
    )
    if targets.command_binding(selected) != proof:
        raise ValueError("组织连接身份已经变化，须重新确认并发布。")
    return selected, route


def source_scope(config, route, form, source_key, identity):
    root = config.source_entities[0]
    master = config.target_type in MASTER_TYPES
    if not master and config.target_type not in {"purchase_order", "purchase_in_stock"}:
        raise ValueError("该单据类型尚未验证组织投递。")
    if not master and not identity.get("field"):
        raise ValueError("来源单据缺少 kdCode 列，请先核对主表内码字段。")
    if not master and identity.get("org_code") != route["org_code"]:
        raise ValueError("来源单据 orgID 缺失或与请求组织不一致。")
    proof = route["binding"]
    return {
        "org_code": route["org_code"],
        "source_id": config.source_id,
        "source_database": config.source_database,
        "source_table": root.schema + "." + root.name,
        "source_key": str(source_key),
        "form_id": form,
        "account_id": proof["account_id"],
        "target_scope": fingerprint(
            [
                proof["base_url"],
                proof["account_id"],
                form,
                config.target_type,
            ]
        ),
        "master": master,
    }


def master_key(scope):
    return "org-master:" + fingerprint(
        [
            scope[k]
            for k in (
                "source_id",
                "source_database",
                "source_table",
                "source_key",
                "target_scope",
            )
        ]
    )


def master_identity(store, scope, identity, *, operation=None):
    prior = store.setting(master_key(scope))
    if prior and prior.get("state") == "rejected":
        prior = None
    if prior and prior.get("state") == "deleted" and operation != "delete":
        raise ValueError("主档已删除，禁止复用旧来源身份，请核对数据中心及主档绑定。")
    if prior and prior.get("state") != "bound" and not (operation == "delete" and prior.get("state") == "deleted"):
        raise ValueError("主档绑定尚待核验，请核对金蝶编码和账套后重新提交。")
    if prior and prior.get("scope") != scope:
        raise ValueError("主档绑定范围已变化，必须先核对账套和来源。")
    return {
        **identity,
        "field": "JEV.MasterIdentity",
        "deleted": bool(prior and prior.get("state") == "deleted"),
        "fid": prior.get("fid") if prior else None,
    }
