"""Durable bounded preview tasks. No target transport or automatic polling loop.

The SQLite adapter alone accesses KingdeeStore's connection/lock; domain and
execution code use its methods. This queue is never consumed by Kingdee Outbox.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime

from jev_workspace.core.integrations.configuration import (
    IntegrationConfig,
    IntegrationConfigurations,
    _config_id,
)
from jev_workspace.core.integrations.run_lifecycle import PreviewLease
from jev_workspace.core.integrations.scheduling import _aware, parse_schedule
from jev_workspace.core.integrations.targets import TargetProfiles
from jev_workspace.core.kingdee.mapping import fingerprint
from jev_workspace.core.persistence import json_dumps, json_loads, utc_now


class SQLiteReadonlyTasks:
    def __init__(self, store):
        self.store = store

    def _settings_match(self, expected: dict) -> bool:
        for name, digest in expected.items():
            row = self.store._connection.execute("SELECT value_json FROM kingdee_settings WHERE name=?", (name,)).fetchone()
            if row is None or fingerprint(json_loads(row[0], {})) != digest:
                return False
        return True

    def save_plan(self, name: str, previous, value: dict, expected: dict) -> None:
        with self.store._lock, self.store._connection as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value_json FROM kingdee_settings WHERE name=?", (name,)).fetchone()
            if (json_loads(row[0], {}) if row else None) != previous or not self._settings_match(expected):
                raise ValueError("配置、连接或只读计划已改变，请重新载入。")
            db.execute("INSERT INTO kingdee_settings(name,value_json) VALUES (?,?) "
                       "ON CONFLICT(name) DO UPDATE SET value_json=excluded.value_json", (name, json_dumps(value)))

    def enqueue(self, receipt: dict, payload: dict, request_key: str, *, plan_change=None) -> dict:
        self.store.recover_integration_previews()
        with self.store._lock, self.store._connection as db:
            db.execute("BEGIN IMMEDIATE")
            duplicate = db.execute(
                "SELECT t.payload_json,r.summary_json FROM integration_readonly_tasks t JOIN integration_runs r "
                "ON r.run_id=t.run_id WHERE t.request_key=?", (request_key,),
            ).fetchone()
            if duplicate:
                old = json_loads(duplicate[0], {})
                if old != payload:
                    raise ValueError("相同请求编号对应不同配置、连接或预检参数，禁止覆盖。")
                return json_loads(duplicate[1], {})
            if not self._settings_match(payload["expected_settings"]):
                raise ValueError("配置或连接已改变，未创建只读任务。")
            active = db.execute(
                "SELECT r.summary_json FROM integration_readonly_tasks t JOIN integration_runs r "
                "ON r.run_id=t.run_id WHERE t.config_id=? "
                "AND json_extract(r.summary_json,'$.status') IN ('pending','running') LIMIT 1",
                (receipt["config_id"],),
            ).fetchone()
            if active:
                raise ValueError("该配置已有未结束的只读任务，请先完成或取消。")
            if plan_change is not None:
                name, previous, updated = plan_change
                row = db.execute("SELECT value_json FROM kingdee_settings WHERE name=?", (name,)).fetchone()
                if row is None or json_loads(row[0], {}) != previous:
                    raise ValueError("只读调度检查点已改变，本次未重复入队。")
                db.execute("UPDATE kingdee_settings SET value_json=? WHERE name=?", (json_dumps(updated), name))
            db.execute("INSERT INTO integration_runs(run_id,config_id,started_at,summary_json) VALUES (?,?,?,?)",
                       (receipt["run_id"], receipt["config_id"], receipt["started_at"], json_dumps(receipt)))
            db.execute("INSERT INTO integration_readonly_tasks(run_id,config_id,request_key,payload_json) VALUES (?,?,?,?)",
                       (receipt["run_id"], receipt["config_id"], request_key, json_dumps(payload)))
            return receipt

    def claim(self, run_id: str, owner: str, *, schedule_plan_id: str | None = None) -> tuple[dict, dict] | None:
        with self.store._lock, self.store._connection as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT r.summary_json,t.payload_json FROM integration_readonly_tasks t JOIN integration_runs r "
                "ON r.run_id=t.run_id WHERE t.run_id=?", (run_id,),
            ).fetchone()
            if row is None:
                return None
            receipt, payload = json_loads(row[0], {}), json_loads(row[1], {})
            if receipt.get("status") != "pending":
                return None
            if schedule_plan_id is not None:
                plan_row = db.execute("SELECT value_json FROM kingdee_settings WHERE name=?",
                                      (ReadonlyTasks.PLAN_PREFIX + receipt["config_id"],)).fetchone()
                plan = json_loads(plan_row[0], {}) if plan_row else {}
                if (not plan.get("armed") or plan.get("plan_id") != schedule_plan_id
                        or receipt.get("plan_id") != schedule_plan_id):
                    return None
            if not self._settings_match(payload["expected_settings"]):
                receipt.update(status="blocked", finished_at=utc_now(), error_code="task_configuration_changed", error_count=1)
                db.execute("UPDATE integration_runs SET summary_json=? WHERE run_id=?", (json_dumps(receipt), run_id))
                return None
            receipt.update(status="running", claimed_at=utc_now())
            db.execute("UPDATE integration_runs SET summary_json=? WHERE run_id=?", (json_dumps(receipt), run_id))
            db.execute("INSERT INTO integration_preview_leases(run_id,owner,expires_at) VALUES (?,?,?)",
                       (run_id, owner, time.time() + 120))
            return receipt, payload

    def cancel(self, run_id: str) -> bool:
        with self.store._lock, self.store._connection as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT r.summary_json FROM integration_runs r JOIN integration_readonly_tasks t "
                             "ON r.run_id=t.run_id WHERE r.run_id=?", (run_id,)).fetchone()
            if row is None:
                return False
            receipt = json_loads(row[0], {})
            if receipt.get("status") != "pending":
                return False
            receipt.update(status="cancelled", finished_at=utc_now())
            db.execute("UPDATE integration_runs SET summary_json=? WHERE run_id=?", (json_dumps(receipt), run_id))
            return True

    def list_tasks(self, config_id: str, limit: int = 50) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("任务列表上限为 1~100。")
        self.store.recover_integration_previews()
        with self.store._lock:
            rows = self.store._connection.execute(
                "SELECT r.summary_json FROM integration_runs r JOIN integration_readonly_tasks t "
                "ON r.run_id=t.run_id WHERE t.config_id=? "
                "ORDER BY CASE WHEN json_extract(r.summary_json,'$.status') IN ('pending','running') "
                "THEN 0 ELSE 1 END,r.started_at DESC,r.rowid DESC LIMIT ?", (config_id, limit),
            ).fetchall()
        return [json_loads(row[0], {}) for row in rows]

    def belongs_to(self, run_id: str, config_id: str) -> bool:
        with self.store._lock:
            return self.store._connection.execute(
                "SELECT 1 FROM integration_readonly_tasks WHERE run_id=? AND config_id=?", (run_id, config_id),
            ).fetchone() is not None


class ReadonlyTasks:
    PLAN_PREFIX = "integration-readonly-plan:"

    def __init__(self, service):
        self.service, self.store = service, service.store
        self.repository = SQLiteReadonlyTasks(self.store)

    def _snapshot(self, config_id: str, expected_hash: str) -> tuple[IntegrationConfig, dict]:
        name = IntegrationConfigurations.PREFIX + _config_id(config_id)
        saved = self.store.setting(name)
        if saved is None:
            raise ValueError("请先保存配置。")
        config = IntegrationConfig.from_dict(saved)
        if fingerprint(config.to_dict()) != expected_hash:
            raise ValueError("配置版本已改变，请重新载入后再创建只读任务。")
        if config.status in {"draft", "disabled"}:
            raise ValueError("草稿或已停用配置不能创建只读任务。")
        if not config.target_profile_id:
            raise ValueError("只读任务必须绑定独立目标连接；不会验证登录或写入目标。")
        self.service.targets.binding(config)
        source_name, target_name = "source:" + config.source_id, TargetProfiles.PREFIX + config.target_profile_id
        source, target = self.store.setting(source_name), self.store.setting(target_name)
        if not source or source.get("database", "").casefold() != config.source_database.casefold():
            raise ValueError("来源连接不存在或绑定库不一致。")
        return config, {name: fingerprint(saved), source_name: fingerprint(source), target_name: fingerprint(target)}

    def _payload(self, config: IntegrationConfig, expected: dict, record_key=None) -> dict:
        if record_key is not None and (type(record_key) not in {str, int} or record_key == ""):
            raise ValueError("只读任务主键仅接受非空文本或整数。")
        return {"config": config.to_dict(), "expected_settings": expected, "record_key": record_key,
                "document_limit": 20, "row_limit": 2000}

    @staticmethod
    def _receipt(config, trigger_kind, due_at=None, plan_id=None):
        return {"run_id": "readonly-" + uuid.uuid4().hex, "config_id": config.id,
                "config_version": config.version, "config_hash": fingerprint(config.to_dict()),
                "mode": "preview_only", "status": "pending", "trigger_kind": trigger_kind,
                "scheduled_for": due_at, "plan_id": plan_id, "started_at": utc_now(), "finished_at": None,
                "target_written": False, "dispatch_allowed": False, "bounded_page": True}

    def enqueue_manual(self, config_id: str, *, expected_hash: str, request_id: str, record_key=None) -> dict:
        request_id = _config_id(request_id, "请求编号")
        config, expected = self._snapshot(config_id, expected_hash)
        return self.repository.enqueue(self._receipt(config, "manual"), self._payload(config, expected, record_key),
                                       f"manual:{config.id}:{request_id}")

    def arm(self, config_id: str, *, expected_hash: str, now: datetime) -> dict:
        config, expected = self._snapshot(config_id, expected_hash)
        if config.execution_mode != "schedule":
            raise ValueError("只读计划要求配置的执行方式为 schedule。")
        name = self.PLAN_PREFIX + config.id
        previous = self.store.setting(name)
        if previous and previous.get("armed"):
            if previous["expected_settings"] == expected:
                return previous  # Repeated registration cannot move interval phase.
            raise ValueError("旧只读计划仍已登记，请先解除再登记新版本。")
        value = {"plan_id": uuid.uuid4().hex, "config_id": config.id, "config_hash": expected_hash,
                 "expected_settings": expected, "rule": parse_schedule(config.schedule).canonical,
                 "anchor": _aware(now).isoformat(), "checkpoint": _aware(now).isoformat(),
                 "armed": True, "mode": "readonly_plan", "dispatch_allowed": False}
        self.repository.save_plan(name, previous, value, expected)
        return value

    def disarm(self, config_id: str) -> None:
        name = self.PLAN_PREFIX + _config_id(config_id)
        previous = self.store.setting(name)
        if previous and previous.get("armed"):
            self.repository.save_plan(name, previous, {**previous, "armed": False}, {})

    def tick(self, config_id: str, *, now: datetime, expected_plan_id: str | None = None) -> dict | None:
        """Explicit local scheduler step; no background timer or implicit source read."""
        name = self.PLAN_PREFIX + _config_id(config_id)
        plan = self.store.setting(name)
        if not plan or not plan.get("armed"):
            return None
        if expected_plan_id is not None and plan["plan_id"] != expected_plan_id:
            return None
        config, expected = self._snapshot(config_id, plan["config_hash"])
        if expected != plan["expected_settings"]:
            raise ValueError("计划绑定的连接已变化，请解除后重新登记。")
        due = parse_schedule(plan["rule"]).due_time(after=datetime.fromisoformat(plan["checkpoint"]),
                                                   anchor=datetime.fromisoformat(plan["anchor"]), now=now)
        if due is None:
            return None
        due_at = _aware(due).isoformat()
        updated = {**plan, "checkpoint": _aware(now).isoformat()}
        return self.repository.enqueue(self._receipt(config, "schedule", due_at, plan["plan_id"]), self._payload(config, expected),
                                       f"schedule:{plan['plan_id']}:{due_at}", plan_change=(name, plan, updated))

    def plans(self) -> list[dict]:
        return self.store.settings(self.PLAN_PREFIX)

    def plan_status(self, config_id: str) -> dict:
        config_id = _config_id(config_id)
        plan = self.store.setting(self.PLAN_PREFIX + config_id)
        if not plan:
            return {"config_id": config_id, "state": "unregistered", "armed": False}
        public = {key: plan[key] for key in ("plan_id", "config_id", "rule", "anchor", "checkpoint", "armed")}
        public["state"] = "registered" if plan["armed"] else "disarmed"
        if plan["armed"]:
            try:
                _, expected = self._snapshot(config_id, plan["config_hash"])
                if expected != plan["expected_settings"]:
                    raise ValueError("连接已改变")
            except ValueError:
                public["state"] = "stale"
        return public

    def list_tasks(self, config_id: str) -> list[dict]:
        return self.repository.list_tasks(_config_id(config_id))

    def execute_selected(self, config_id: str, run_id: str) -> dict:
        if not self.repository.belongs_to(run_id, _config_id(config_id)):
            raise ValueError("所选任务不属于当前配置，请刷新任务列表。")
        return self.execute(run_id)

    def cancel_pending(self, config_id: str, run_id: str) -> bool:
        if not self.repository.belongs_to(run_id, _config_id(config_id)):
            raise ValueError("所选任务不属于当前配置，请刷新任务列表。")
        return self.repository.cancel(run_id)

    def execute(self, run_id: str, *, schedule_plan_id: str | None = None) -> dict | None:
        """Claim one bounded source preview. No login, Save/Submit/Audit, or pagination loop."""
        owner = uuid.uuid4().hex
        claimed = self.repository.claim(run_id, owner, schedule_plan_id=schedule_plan_id)
        if claimed is None:
            return self.store.integration_run(run_id)
        receipt, payload = claimed
        try:
            with PreviewLease(self.store, receipt, claimed_owner=owner) as lease:
                try:
                    config = IntegrationConfig.from_dict(payload["config"])
                    result = self.service._preview_configuration_result(
                        config, record_key=payload["record_key"], document_limit=payload["document_limit"],
                        row_limit=payload["row_limit"], now=datetime.now().astimezone(), evaluation_id=run_id,
                    )
                    outcome = {"status": result["status"], "document_count": len(result["documents"]),
                               "error_count": len(result.get("errors", [])), "has_more": result.get("has_more", False)}
                    if outcome["status"] not in {"sample_validated", "empty", "blocked", "failed"}:
                        raise ValueError("无效的预检结果状态。")
                    for key in ("source_count", "matched_count", "source_document_count", "read_count"):
                        outcome[key] = result.get(key, 0)
                except Exception:  # noqa: BLE001 - persist no source/driver diagnostics or business payload
                    outcome = {"status": "failed", "document_count": 0, "error_count": 1, "has_more": False}
                lease.finish(outcome, expected_settings=payload["expected_settings"])
        except ValueError:
            # Expired claim cannot be adopted. Recovery owns its terminal state.
            pass
        return self.store.integration_run(run_id)
