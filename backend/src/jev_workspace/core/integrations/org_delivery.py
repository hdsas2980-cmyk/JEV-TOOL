"""Explicit NX master fan-out. The durable manifest links existing command records only."""

import logging
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from ..kingdee.mapping import fingerprint
from ..services.kingdee import KingdeeRequestError
from .configuration import IntegrationConfig
from .delivery_receipt import delivery_payload, success_text, verify_command
from .execution_scope import execution_slot
from .kingdee.inspection import OBJECTS, delivery_form_scope
from .org_routing import (
    MASTER_TYPES,
    MAX_BRANCHES,
    check_routes,
    require_org_codes,
    resolve_route,
)

# One bounded worker pool per runtime, not five new threads per incoming NX request.
_WORKERS = ThreadPoolExecutor(max_workers=MAX_BRANCHES, thread_name_prefix="jev-master")


def reject(message, code="batch_conflict"):
    raise KingdeeRequestError(message, code=code)


def _key(batch):
    return "org-delivery:" + fingerprint(batch)


def org_names(store):
    from jev_workspace.organizations import rows

    return {row["code"]: row["name"] for row in rows(store)}


def _branch_result(store, branch):
    if branch.get("outcome"):
        return branch["outcome"], branch["text"]
    command = branch["commands"][-1]
    item = store.get(command) or {}
    if branch.get("not_sent", {}).get("command") == command:
        return "failed", "未发出，请检查连接和组织绑定后重新提交"
    from .nx_writeback import message as writeback_message
    if writeback_message(item):
        return "failed", delivery_payload(item)["message"]
    if item.get("status") == branch["goal"]:
        return "success", success_text(item) or "投递成功"
    if item.get("status") in {"failed", "unknown"}:
        state = "failed" if item["status"] == "failed" else "pending_verification"
        return state, delivery_payload(item)["message"]
    return (
        "pending_verification",
        "投递结果未确认，请检查网络后重新提交，系统将核对原资料",
    )


def summary(store, batch, org=None):
    data = store.setting(_key(batch))
    if not data:
        reject("没有该批次记录，不能据此判断金蝶是否已保存。", "batch_not_found")
    return _summarize(store, data, batch, org)


def _summarize(store, data, batch=None, org=None):
    branches = data["branches"]
    if org is not None and org not in branches:
        reject("组织不在该批次中。")
    outcomes = {c: _branch_result(store, b) for c, b in branches.items()}
    completed = [c for c, (state, _) in outcomes.items() if state == "success"]
    failed = [c for c, (state, _) in outcomes.items() if state == "failed"]
    pending = [
        c for c, (state, _) in outcomes.items() if state == "pending_verification"
    ]
    status = (
        "pending_verification"
        if pending
        else "success"
        if not failed
        else "partial_success"
        if completed
        else "failed"
    )
    labels = data.get("names") or {}
    result = {
        "batch_id": batch,
        "task_id": data["task"],
        "delivery_status": status,
        "success": status == "success",
        "all_succeeded": status == "success",
        "success_count": len(completed),
        "failed_count": len(failed),
        "pending_count": len(pending),
        "succeeded_org_codes": ",".join(completed),
        "failed_org_codes": ",".join(failed),
        "pending_org_codes": ",".join(pending),
        "message": "；".join(
            f"{labels.get(c) or c}：{text.rstrip('。')}"
            for c, (_, text) in outcomes.items()
        )
        + "。",
    }
    if org is not None:
        commands = branches[org]["commands"]
        result.update(
            org_code=org, branch_status=outcomes[org][0], attempt_count=len(commands)
        )
        if commands:
            result["command_id"] = commands[-1]
            item = store.get(commands[-1]) or {}
            if item.get("error_code"):
                result.update(
                    error_code=item["error_code"],
                    failed_operation=(item.get("response") or {}).get(
                        "failed_operation", "dispatch"
                    ),
                )
    return result


def _prepare(service, payload, config, code, snapshot, operation):
    with delivery_form_scope():
        try:
            plan = service.trigger_task(
                payload.task_id,
                selector=payload.selector(),
                org_code=code,
                expected_task_version=config.version,
                operation=operation,
                _batch_snapshot=snapshot,
            )
        except KingdeeRequestError as error:
            raise KingdeeRequestError(
                str(error),
                code=error.code,
                details={**error.details, "org_code": code},
            ) from error
    req = plan["request"]
    if (
        not plan["client"].configured
        or req["form_id"] != OBJECTS[config.target_type][0]
        or not req["mutation"]["org_scope"]["master"]
    ):
        reject(f"组织 {code} 的目标未配置或主数据表单不符。")
    return plan


def _write(service, plan, command):
    with (
        execution_slot(service._execution_slots, service._dispatch_lock),
        delivery_form_scope(),
    ):
        config, req = plan["config"], plan["request"]
        try:
            service._assert_trigger_version(config.id, config.version)
            from jev_workspace.organizations import verify

            verify(service.store, plan["published"])
            if service._command_binding(config) != req["command_target_binding"]:
                reject("投递前目标绑定发生变化。")
            # TargetProfiles owns thread-local sessions. Never transfer the preflight
            # thread's authenticated client or its cookies to a delivery worker.
            client = service.targets.dispatch_client(config)
            if (
                not client.configured
                or service._command_binding(config) != req["command_target_binding"]
            ):
                reject("投递前目标连接不可用或绑定发生变化。")
        except Exception as error:  # noqa: BLE001 - isolated pre-dispatch failure
            # Only this preflight region is known not to have invoked the write path.
            logging.getLogger(__name__).warning(
                "Organization pre-dispatch failed: %s %s", command, type(error).__name__
            )
            return "not_sent"
        result = service._submit(
            req, client=client, task_bound=True, reserved_id=command
        )
        verify_command(service, result)
        from .nx_writeback import apply as apply_writeback
        apply_writeback(service, config, result, verified=True, data=req["data"])
        if (req["mutation"]["operation"] == "delete" and result.get("status") == "completed"
                and result.get("kingdee_document_exists") is not False):
            return "delete_unconfirmed"
        if result.get("kingdee_document_exists") is False and result.get("status") in {
            "saved",
            "submitted",
            "audited",
        }:
            return "missing"


def execute(service, payload):
    # Every click uses current NX data. History is for observation only, never an input gate.
    store = service.store
    key = (
        payload.task_id,
        *(x.strip() if x else None for x in (payload.record_id, payload.business_no)),
    )
    with service._record_locks.hold(key):
        raw = service.configurations.get(payload.task_id)
        if not raw:
            reject("任务不存在。")
        config = IntegrationConfig.from_dict(raw)
        if (
            config.target_system != "kingdee"
            or config.target_type not in MASTER_TYPES
            or config.target_type not in OBJECTS
            or not config.enabled
            or config.status != "enabled"
        ):
            reject(
                "仅已启用且具备写入适配器的金蝶主数据任务可多组织投递。",
                "not_master",
            )
        labels = org_names(store)
        codes = payload.org_codes
        try:
            if "organization_ids" in config.target_options:
                from jev_workspace.organizations import verify
                verify(store, config)
            require_org_codes(check_routes(config), codes)
        except ValueError as exc:
            reject(str(exc), "org_route_invalid")
        for code in codes:
            try:
                resolve_route(config, code, service.targets)
            except ValueError as exc:
                reject(f"{labels.get(code) or code}：{exc}", "org_route_invalid")
        batch_id = None
        branches, plans = {}, {}
        snapshot = {}
        for code in codes:
            try:
                plan = _prepare(
                    service, payload, config, code, snapshot, payload.operation
                )
            except KingdeeRequestError as exc:
                if exc.code in {
                    "kingdee_timeout",
                    "kingdee_network_error",
                    "kingdee_http_error",
                    "kingdee_server_error",
                }:
                    branches[code] = {
                        "commands": [],
                        "outcome": "failed",
                        "text": "读取金蝶资料失败，本次未发出，请检查网络和目标服务后重新提交",
                    }
                    continue
                if exc.code == "kingdee_view_failed":
                    branches[code] = {
                        "commands": [],
                        "outcome": "failed",
                        "text": str(exc),
                    }
                    continue
                if exc.code == "org_reconcile":
                    branches[code] = {
                        "commands": [],
                        "outcome": "pending_verification",
                        "text": str(exc),
                    }
                    continue
                if exc.code in {"batch_conflict", "task_changed", "org_route_invalid"}:
                    raise
                # Source/target failures belong to this account. Do not turn a
                # target's business rejection into an all-account execution gate.
                branches[code] = {
                    "commands": [], "outcome": "failed", "text": str(exc),
                }
                continue
            if any(other["client"] is plan["client"] for other in plans.values()):
                reject("目标账套不能共享可变会话。")
            req = plan["request"]
            if req["mutation"].get("already_complete"):
                from .nx_writeback import apply as apply_writeback
                from .nx_writeback import message as writeback_message
                observed = plan.get("current_master") or {}
                current = {"kingdee_fid": req["mutation"]["fid"],
                           "kingdee_status_verified": observed.get("verified", False),
                           "kingdee_document_exists": req["mutation"]["operation"] != "delete",
                           "kingdee_document_status_name": observed.get("label"),
                           "response": {"mutation": req["mutation"]}}
                apply_writeback(service, plan["config"], current, verified=True, data=req["data"])
                failure = writeback_message(current)
                text = ("目标记录已不存在，删除已完成" if req["mutation"]["operation"] == "delete"
                        else "已完成，资料未变化")
                branches[code] = {"commands": [], "outcome": "failed" if failure else "success",
                                  "text": text + ("；" + failure if failure else "")}
                continue
            plan["published"] = config
            if batch_id is None:
                batch_id = "nx-" + uuid4().hex
            req["mutation"]["batch_id"] = batch_id
            plans[code] = plan
            branches[code] = {
                "commands": ["kdx-" + uuid4().hex],
                "goal": (
                    "completed"
                    if req["mutation"]["operation"] in {"delete", "withdraw", "unaudit"}
                    else {"save": "saved", "submit": "submitted", "audit": "audited"}[
                        req["workflow_target"]
                    ]
                ),
            }
        latest = service.configurations.get(config.id)
        if (
            not latest
            or IntegrationConfig.from_dict(latest).to_dict() != config.to_dict()
        ):
            reject("预检期间任务版本发生变化，请重新提交。")
        batch = {
            "task": payload.task_id,
            "selector": payload.selector(),
            "branches": branches,
            "names": {code: labels.get(code, code) for code in codes},
        }
        if not plans:
            return _summarize(store, batch)
        name = _key(batch_id)
        store.compare_and_put_setting(name, None, batch)
        futures = {
            code: _WORKERS.submit(_write, service, plan, branches[code]["commands"][0])
            for code, plan in plans.items()
        }
        changed = False
        for code, future in futures.items():
            if future.exception():
                logging.getLogger(__name__).warning(
                    "Organization command needs verification: %s",
                    type(future.exception()).__name__,
                )
            elif future.result() == "missing":
                branches[code].update(
                    outcome="pending_verification",
                    text="操作已返回成功，但回查未找到资料，结果待确认",
                )
                changed = True
            elif future.result() == "delete_unconfirmed":
                branches[code].update(
                    outcome="pending_verification",
                    text="删除操作已返回成功，但尚未确认目标记录已不存在，请重新提交以核对",
                )
                changed = True
            elif future.result() == "not_sent":
                branches[code].update(
                    commands=[],
                    outcome="failed",
                    text="未发出，请检查连接和组织绑定后重新提交",
                )
                changed = True
        if changed:
            if not any(b["commands"] for b in branches.values()):
                store.delete_setting(name)
                return _summarize(store, batch)
            store.put_setting(name, batch)
        return _summarize(store, batch, batch_id)
