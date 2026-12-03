"""Durable public invocation receipts, independent of the recent-run display window.

A receipt is never automatically expired or retried. An interrupted reservation
requires a new caller decision, not an implicit replay on transport retry.
"""
from copy import deepcopy
from hashlib import sha256
import json
import re

from fastapi import HTTPException

from .execution_authority import actor_binding
from .principals import Principals
from .repository import CollectionConflict

PREFIX = "collection-public-run-v1:"
ACTIVE = {"reserved", "queued", "running", "cancelling"}


def identity(actor, request_id):
    binding = actor_binding(actor)
    if binding is None:
        raise HTTPException(401, "外部调用必须提供登录身份。")
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", request_id):
        raise ValueError("request_id须为16至80位字母、数字、下划线或连字符。")
    return sha256(json.dumps([binding, request_id], sort_keys=True).encode()).hexdigest()[:32], binding


def authorize(service, actor, task_id, version):
    task = service.resources.read()["tasks"].get(task_id)
    # Check permission before disclosing the publication or existence to delegates.
    principals = Principals(service.store)
    principals.require(actor, "task.execute", "tasks", task_id)
    release = next((r for r in (task or {}).get("releases", []) if r["version"] == version), None)
    if not task or task.get("archived") or release is None:
        raise CollectionConflict("采集任务已归档或指定发布版本不存在。")
    principals.require_task(actor, "task.execute", task_id, release["definition"])


def snapshot(service, receipt):
    run = deepcopy(receipt["run"])
    if run["status"] in ACTIVE and run["id"] not in service._jobs:
        run.update(status="interrupted", message="请求已登记但当前无活动执行；请核对目标数据，不会自动重投。")
    return run


def read(service, run_id, actor):
    binding = actor_binding(actor)
    if binding is None:
        raise HTTPException(401, "外部查询必须提供登录身份。")
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise HTTPException(404, "运行记录不存在。")
    receipt = service.store.setting(PREFIX + run_id)
    if not receipt or (actor.role != "admin" and receipt["actor"] != binding):
        raise HTTPException(404, "运行记录不存在。")
    Principals(service.store).require(actor, "read", "tasks", receipt["task_id"])
    return snapshot(service, receipt)


def update(store, run_id, **values):
    key = PREFIX + run_id
    before = store.setting(key)
    if before is not None:
        current = deepcopy(before)
        current["run"].update(values)
        store.compare_and_put_setting(key, before, current)


def start(service, task_id, version, request_id, actor):
    # The caller holds the service RLock. The database CAS is a second boundary.
    run_id, binding = identity(actor, request_id)
    authorize(service, actor, task_id, version)
    key = PREFIX + run_id
    before = service.store.setting(key)
    if before is not None:
        if (before["actor"] != binding or before["task_id"] != task_id or before["version"] != version):
            raise CollectionConflict("request_id已用于其他请求；不能更换任务或发布版本。")
        return {"run": snapshot(service, before), "replayed": True}
    from .service import timestamp
    receipt = {"schema_version": 1, "actor": binding, "task_id": task_id, "version": version,
               "run": {"id": run_id, "task_id": task_id, "version": version,
                       "trigger": "gateway", "status": "reserved", "created_at": timestamp()}}
    from .repository import CollectionRepository
    repository = CollectionRepository(service.store)
    state = repository.read()
    if state.get("public_invocation_contract") != 1:
        repository._change(state["revision"], lambda current: current.update(public_invocation_contract=1))
    service.store.compare_and_put_setting(key, None, receipt)
    try:
        run = service.start(task_id, version, trigger="gateway", actor=actor, _public_run_id=run_id)
    except Exception:
        update(service.store, run_id, status="rejected", finished_at=timestamp(),
               message="请求未被正常受理；请核对执行日志和配置。相同请求编号不会重新执行。")
        raise
    update(service.store, run_id, **{k: v for k, v in run.items() if k not in {"actor", "resource_snapshot"}})
    return {"run": snapshot(service, service.store.setting(key)), "replayed": False}
