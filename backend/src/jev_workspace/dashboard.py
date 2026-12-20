"""Admin-only, read-only workspace overview and bounded process-local HTTP metrics."""
from __future__ import annotations

import math
import threading
import time
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool

from .collection.domains import SOURCES, run_kind, task_kind
from .security import require_admin
from .version import __version__

MODULES = ("system", "ocr", "sync", "dingtalk", "integration", "gateway")
NAMES = dict(zip(MODULES, ("主机服务", "OCR识别", "数据同步", "钉钉集成", "集成服务", "网关服务")))
router = APIRouter()


def iso(seconds):
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="seconds")


def business_module(path: str, method: str, source_kind: str | None = None) -> str | None:
    # No URLs, credentials, payloads, identifiers or query strings are stored.
    if method in {"OPTIONS", "HEAD"}:
        return None
    if path.startswith("/g/modules/ocr/") and method == "POST":
        return "ocr"
    if path == "/g/modules/integration/executions" and method == "POST":
        return "integration"
    if path.startswith("/g/modules/dingtalk/"):
        return "dingtalk"
    if (method, path) in {("POST", "/g/modules/collection/run"), ("GET", "/g/modules/collection/status"),
                          ("POST", "/v1/collection/tasks/run")}:
        # Rejected calls often have no validated task; never guess a business domain.
        return next((key for key, value in SOURCES.items() if value == source_kind),
                    "gateway" if path.startswith("/g/") else "system")
    if path.startswith("/g/"):
        return "gateway"
    if method == "POST" and (path.startswith("/v1/nx/id-cards/") or path in {
        "/v1/ocr/recognitions", "/v1/ocr/images/normalize",
        "/v1/workspace/ocr/recognitions", "/v1/workspace/ocr/images/normalize"
    }):
        return "ocr"
    if path == "/v1/nx/integration/external-executions" and method == "POST":
        return "integration"
    if method == "POST" and path.startswith("/v1/integration/tasks/") and path.rsplit("/", 1)[-1] in {
        "preview", "inspection", "reconciliation"
    }:
        return "integration"
    if path == "/v1/auth/tokens" and method == "POST":
        return "system"
    return None


class CallMetrics:
    """At most 1440 minute buckets x six fixed modules; resets on restart."""
    def __init__(self, clock=time.time):
        self.clock = clock
        self.started = clock()
        self._lock = threading.Lock()
        self._buckets = {}

    def _prune(self, minute):
        for key in list(self._buckets):
            if key < minute - 1439 or key > minute:
                del self._buckets[key]

    def record(self, module, status, duration_ms):
        if module not in MODULES:
            return
        minute = int(self.clock() // 60)
        duration_ms = max(0.0, float(duration_ms))
        if not math.isfinite(duration_ms):
            duration_ms = 0.0
        with self._lock:
            self._prune(minute)
            row = self._buckets.setdefault(minute, {}).setdefault(module, [0, 0, 0.0])
            row[0] += 1
            row[1] += int(status >= 400)
            row[2] += duration_ms

    def snapshot(self, hours=24):
        now = self.clock()
        minute = int(now // 60)
        start = minute - hours * 60 + 1
        step = 5 if hours == 1 else 60
        bins = [{"at": iso((start + offset) * 60), "calls": 0, "errors": 0}
                for offset in range(0, hours * 60, step)]
        totals = {key: [0, 0, 0.0] for key in MODULES}
        with self._lock:
            self._prune(minute)
            for stamp, rows in self._buckets.items():
                if stamp < start:
                    continue
                bucket = bins[(stamp - start) // step]
                for key, values in rows.items():
                    totals[key] = [a + b for a, b in zip(totals[key], values)]
                    bucket["calls"] += values[0]
                    bucket["errors"] += values[1]
        def summary(row):
            calls, errors, ms = row
            return {"calls": calls, "errors": errors,
                    "error_rate": round(errors / calls * 100, 2) if calls else None,
                    "avg_ms": round(ms / calls, 1) if calls else None}
        return {"as_of": iso(now), "started_at": iso(self.started),
                "uptime_seconds": max(0, int(now - self.started)), "hours": hours,
                "bucket_minutes": step, "coverage_start": iso(max(self.started, start * 60)),
                "scope": "process_local_business_http", "resets_on_restart": True,
                "summary": summary([sum(v[i] for v in totals.values()) for i in range(3)]),
                "modules": {key: summary(value) for key, value in totals.items()}, "trend": bins}


def tile(key, state, detail, resources=()):
    return {"key": key, "name": NAMES[key], "state": state, "detail": detail,
            "resources": [{"label": label, "value": value} for label, value in resources]}


def core_tiles(app):
    rows = [tile("system", "ready" if app.state.ready else "starting",
                 "JEV 服务", [("版本", __version__)])]
    try:
        warmed = getattr(app.state, "ocr_warmed_up", False)
        rows.append(tile("ocr", "ready" if warmed else "idle",
                         "模型已预热" if warmed else "模型按需加载；尚未执行识别", [("模型", "RapidOCR")]))
    except Exception:
        rows.append(tile("ocr", "error", "状态读取失败"))
    try:
        collection = app.state.collection_service
        state = collection.resources.read()
        tasks = [task for task in state["tasks"].values()
                 if not task.get("archived") and collection._supported_task(task)]
        runs = collection.runs()
        for domain, kind in SOURCES.items():
            owned = [t for t in tasks if task_kind(t) == kind]
            active = sum(run.get("status") in {"queued", "running", "cancelling"}
                         and run_kind(run, state["tasks"]) == kind for run in runs)
            rows.append(tile(domain, "ready" if active else "idle",
                             "有任务执行中" if active else "配置可读取 · 外部连接未检测",
                             [("任务", len(owned)), ("已启用计划", sum(bool(t.get("schedule_enabled")) for t in owned)),
                              ("执行中", active)]))
    except Exception:
        rows = [row for row in rows if row["key"] not in SOURCES]
        rows.extend(tile(key, "error", "配置或执行状态读取失败") for key in SOURCES)
    integration = app.state.kingdee_service
    resources = []
    detail = "配置可读取 · 外部连接未检测"
    state = "ready"
    try:
        resources.extend([("任务", len(integration.configurations.list_available())),
                          ("来源", len(integration.sources.sources())),
                          ("目标", len(integration.targets.list()))])
    except Exception:
        state, detail = "error", "集成配置读取失败；未连接业务系统"
    try:
        stats = integration.store.stats()
        resources.extend([("投递总数", stats["total"]),
                          ("待处理", sum(stats.get(key, 0) for key in ("received", "queued", "sending"))),
                          ("失败", stats.get("failed", 0))])
    except Exception:
        state, detail = "error", detail + " · 投递统计读取失败"
    rows.append(tile("integration", state, detail, resources))
    return rows


@router.get("/v1/workspace/dashboard")
async def dashboard(request: Request, hours: int = Query(default=24, ge=1, le=24)):
    require_admin(request)
    if hours not in (1, 24):
        raise HTTPException(422, "统计窗口仅支持1或24小时。")
    app = request.app
    result = app.state.call_metrics.snapshot(hours)
    rows = await run_in_threadpool(core_tiles, app)
    if not app.state.settings.gateway_enabled:
        rows.append(tile("gateway", "disabled", "网关已隔离关闭"))
    else:
        try:
            def counts(service):
                endpoints = service.store.list("endpoints")
                return [("API", len(endpoints)), ("已上线", sum(bool(x.get("enabled")) for x in endpoints)),
                        ("数据源", len(service.store.list("sources")))]
            resources = await app.state.gateway_host.run(counts, timeout=3)
            rows.append(tile("gateway", "ready", "配置可读取 · 数据源连接未检测", resources))
        except Exception:
            rows.append(tile("gateway", "error", "网关状态读取失败；其他模块不受影响"))
    result.update({"version": __version__, "ready": app.state.ready,
                   "health_scope": "local_runtime_and_storage_not_external_connections",
                   "modules": [row | {"traffic": result["modules"][row["key"]]} for row in
                               sorted(rows, key=lambda row: MODULES.index(row["key"]))]})
    return result
