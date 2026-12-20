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
    execution_setting,
)
from jev_workspace.core.integrations.run_lifecycle import PreviewLease
from jev_workspace.core.integrations.scheduling import _aware, parse_schedule
from jev_workspace.core.integrations.targets import TargetProfiles
from jev_workspace.core.kingdee.mapping import fingerprint
from jev_workspace.core.persistence import json_dumps, json_loads, utc_now


def _prioritize_summaries(rows, limit, *, active_only=False):
    """Consume the full DB cursor, keeping only two bounded result buffers."""
    active, history = [], []
    for row in rows:
        summary = json_loads(row[0], {})
        bucket = active if summary.get("status") in ("pending", "running") else history
        if len(bucket) < limit:
            bucket.append(summary)
    return active if active_only else (active + history)[:limit]


class SQLiteReadonlyTasks:
    def __init__(self, store):
        self.store = store

    def _settings_match(self, expected: dict) -> bool:
        for name, digest in expected.items():
            statement = self.store.dml.get_setting(name)
            row = self.store._connection.execute(
                statement.sql, statement.params
            ).fetchone()
            if row is None or fingerprint(execution_setting(name, json_loads(row[0], {}))) != digest:
                return False
        return True

    def save_plan(self, name: str, previous, value: dict, expected: dict) -> None:
        with self.store._lock, self.store._connection as db:
            db.execute("BEGIN IMMEDIATE")
            lookup = self.store.dml.get_setting(name)
            row = db.execute(lookup.sql, lookup.params).fetchone()
            if (json_loads(row[0], {}) if row else None) != previous or not self._settings_match(expected):
                raise ValueError("配置、连接或只读计划已改变，请重新载入。")
            statement = self.store.dml.upsert_setting(name, json_dumps(value))
            db.execute(statement.sql, statement.params)

    def enqueue(self, receipt: dict, payload: dict, request_key: str, *, plan_change=None) -> dict:
        self.store.recover_integration_previews()
        with self.store._lock, self.store._connection as db:
            db.execute("BEGIN IMMEDIATE")
            statement = self.store.dml.readonly_duplicate(request_key)
            duplicate = db.execute(statement.sql, statement.params).fetchone()
            if duplicate:
                old = json_loads(duplicate[0], {})
                if old != payload:
                    raise ValueError("相同请求编号对应不同配置、连接或预检参数，禁止覆盖。")
                return json_loads(duplicate[1], {})
            if not self._settings_match(payload["expected_settings"]):
                raise ValueError("配置或连接已改变，未创建只读任务。")
            statement = self.store.dml.readonly_active(receipt["config_id"])
            cursor = db.execute(statement.sql, statement.params)
            active = (_prioritize_summaries(cursor, 1, active_only=True)
                      if self.store.dml.engine == "mssql" else cursor.fetchone())
            if active:
                raise ValueError("该配置已有未结束的只读任务，请先完成或取消。")
            if plan_change is not None:
                name, previous, updated = plan_change
                lookup = self.store.dml.get_setting(name)
                row = db.execute(lookup.sql, lookup.params).fetchone()
                if row is None or json_loads(row[0], {}) != previous:
                    raise ValueError("只读调度检查点已改变，本次未重复入队。")
                update = self.store.dml.upsert_setting(name, json_dumps(updated))
                db.execute(update.sql, update.params)
            self.store._insert_integration_run(db, receipt)
            insert = self.store.dml.insert_readonly_task(
                receipt["run_id"], receipt["config_id"], request_key, json_dumps(payload)
            )
            db.execute(insert.sql, insert.params)
            return receipt

    def claim(self, run_id: str, owner: str, *, schedule_plan_id: str | None = None) -> tuple[dict, dict] | None:
        with self.store._lock, self.store._connection as db:
            db.execute("BEGIN IMMEDIATE")
            statement = self.store.dml.readonly_task(run_id)
            row = db.execute(statement.sql, statement.params).fetchone()
            if row is None:
                return None
            receipt, payload = json_loads(row[0], {}), json_loads(row[1], {})
            if receipt.get("status") != "pending":
                return None
            if schedule_plan_id is not None:
                lookup = self.store.dml.get_setting(
                    ReadonlyTasks.PLAN_PREFIX + receipt["config_id"]
                )
                plan_row = db.execute(lookup.sql, lookup.params).fetchone()
                plan = json_loads(plan_row[0], {}) if plan_row else {}
                if (not plan.get("armed") or plan.get("plan_id") != schedule_plan_id
                        or receipt.get("plan_id") != schedule_plan_id):
                    return None
            if not self._settings_match(payload["expected_settings"]):
                receipt.update(status="blocked", finished_at=utc_now(), error_code="task_configuration_changed", error_count=1)
                update = self.store.dml.update_run_summary(run_id, json_dumps(receipt))
                db.execute(update.sql, update.params)
                return None
            receipt.update(status="running", claimed_at=utc_now())
            update = self.store.dml.update_run_summary(run_id, json_dumps(receipt))
            db.execute(update.sql, update.params)
            lease = self.store.dml.insert_preview_lease(run_id, owner, time.time() + 120)
            db.execute(lease.sql, lease.params)
            return receipt, payload

    def cancel(self, run_id: str) -> bool:
        with self.store._lock, self.store._connection as db:
            db.execute("BEGIN IMMEDIATE")
            statement = self.store.dml.readonly_receipt(run_id)
            row = db.execute(statement.sql, statement.params).fetchone()
            if row is None:
                return False
            receipt = json_loads(row[0], {})
            if receipt.get("status") != "pending":
                return False
            receipt.update(status="cancelled", finished_at=utc_now())
            update = self.store.dml.update_run_summary(run_id, json_dumps(receipt))
            db.execute(update.sql, update.params)
            return True

    def list_tasks(self, config_id: str, limit: int = 50) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("任务列表上限为 1~100。")
        self.store.recover_integration_previews()
        with self.store._lock:
            statement = self.store.dml.list_readonly_tasks(config_id, limit)
            cursor = self.store._connection.execute(statement.sql, statement.params)
            if self.store.dml.engine == "mssql":
                return _prioritize_summaries(cursor, limit)
            rows = cursor.fetchall()
        return [json_loads(row[0], {}) for row in rows]

    def belongs_to(self, run_id: str, config_id: str) -> bool:
        with self.store._lock:
            statement = self.store.dml.readonly_belongs(run_id, config_id)
            return self.store._connection.execute(
                statement.sql, statement.params
            ).fetchone() is not None


class ReadonlyTasks:
    PLAN_PREFIX = "integration-readonly-plan:"

    def __init__(self, service):
        self.service, self.store = service, service.store
        self.repository = SQLiteReadonlyTasks(self.store)

    def _snapshot(self, config_id: str, expected_hash: str) -> tuple[IntegrationConfig, dict]:
        name = IntegrationConfigurations.PREFIX + _config_id(config_id)
        saved = execution_setting(name, self.store.setting(name))
        if saved is None:
            raise ValueError("请先发布配置。")
        config = IntegrationConfig.from_dict(saved)
        from jev_workspace.organizations import verify
        verify(self.store, config)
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
                    from jev_workspace.organizations import verify
                    verify(self.store, config)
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
