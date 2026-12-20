"""Kingdee V1 orchestration for NX supply-chain delivery."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import uuid
from contextlib import nullcontext
from copy import deepcopy
from typing import Any, ClassVar

from jev_workspace.core.deployment.environment import runtime_root
from jev_workspace.core.integrations.configuration import IntegrationConfigurations
from jev_workspace.core.integrations.execution_scope import (
    ConfigurationGate,
    KeyedLocks,
    execution_slot,
    measured,
    traced_trigger,
)
from jev_workspace.core.integrations.kingdee.client import (
    KingdeeClient,
    KingdeeClientError,
)
from jev_workspace.core.integrations.kingdee.inspection import (
    OBJECTS,
    OBSERVED_TASK_FORMS,
)
from jev_workspace.core.integrations.preparation import IntegrationPreparations
from jev_workspace.core.integrations.readonly_scheduler import ReadonlyScheduler
from jev_workspace.core.integrations.readonly_tasks import ReadonlyTasks
from jev_workspace.core.integrations.run_lifecycle import PreviewLease
from jev_workspace.core.integrations.targets import TargetProfiles
from jev_workspace.core.integrations.trigger_guard import (
    IDENTITY_ONLY,
    LIFECYCLE,
    OPERATION_OPTIONS,
    TRIGGER_OPERATIONS,
    command_status,
)
from jev_workspace.core.kingdee.mapping import fingerprint
from jev_workspace.core.kingdee.source_reader import SourceRecordLookupError
from jev_workspace.core.kingdee.sources import SourceMappings
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.kingdee.workflow import KingdeeWorkflow
from jev_workspace.core.persistence import json_dumps, utc_now


class KingdeeRequestError(ValueError):
    """A client-visible request validation failure."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "integration_trigger_rejected",
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _finished_fields(item: dict) -> dict:
    audited = item.get("kingdee_audit_status") == "success"
    submitted = item.get("kingdee_submit_status") == "success"
    manual = item["document_type"] == "purchase_in_stock" and not audited
    return {
        "status": "audited" if audited else "submitted" if submitted else "saved",
        "kingdee_submit_status": "success" if submitted else "disabled",
        "kingdee_audit_status": "success" if audited else "manual_kingdee" if manual else "disabled",
        "kingdee_downstream_status": "finance_review_required" if manual else "not_queried",
        "finished_at": utc_now(),
    }


def _source_trigger_error(error: Exception, *, stage: str) -> KingdeeRequestError:
    """Translate source failures into credential-free, actionable API errors."""
    message = " ".join(str(error).split())
    common = {
        "stage": stage,
        "new_dispatch_started": False,
    }
    if "来源读取失败" in message or "SQL Server 连接组件" in message:
        return KingdeeRequestError(
            "来源连接读取失败，未执行写入；请检查只读连接、网络、TDS 版本和驱动安装。",
            code="source_connection_failed",
            details=common
            | {
                "step": "source",
                "field": "source_id",
                "action": "在任务第二步重新测试来源连接并读取字段目录。",
            },
        )
    if "配置库与来源连接绑定库不一致" in message or "来源未配置" in message:
        return KingdeeRequestError(
            "任务绑定的来源连接或数据库不一致，未执行写入。",
            code="source_binding_invalid",
            details=common
            | {
                "step": "basic",
                "field": "source_id",
                "action": "在基本信息重新选择来源连接和数据库后保存并重新启用。",
            },
        )
    if stage == "source_lookup":
        if isinstance(error, SourceRecordLookupError):
            lookup_field = error.lookup_field
            canonical_key = error.canonical_key
            if error.code == "source_record_not_found":
                return KingdeeRequestError(
                    f"未找到来源记录；本次按触发字段 {lookup_field} 查询，"
                    f"记录稳定唯一键为 {canonical_key}。请确认传入值和字段配置，未执行写入。",
                    code=error.code,
                    details=common
                    | {
                        "step": "source",
                        "field": "target_options/trigger_selector",
                        "configured_key": lookup_field,
                        "lookup_field": lookup_field,
                        "canonical_key": canonical_key,
                        "match_count": error.match_count,
                        "action": (
                            "RecordID 模式请传来源主表 RecordID；业务编号模式请传第一步所选业务编号字段值。"
                            "第二步记录唯一键只负责稳定读取，不改变触发字段。"
                        ),
                    },
                )
            return KingdeeRequestError(
                f"来源记录不唯一；触发字段 {lookup_field} 命中多条，"
                f"记录稳定唯一键为 {canonical_key}，未执行写入。",
                code=error.code,
                details=common
                | {
                    "step": "source",
                    "field": "target_options/trigger_selector",
                    "configured_key": lookup_field,
                    "lookup_field": lookup_field,
                    "canonical_key": canonical_key,
                    "match_count": error.match_count,
                    "action": "检查触发字段的数据唯一性；第二步记录唯一键仍须选择真实主键或唯一索引字段。",
                },
            )
        if "来源主键为空" in message:
            return KingdeeRequestError(
                "来源记录的主键为空，无法形成稳定单据标识，未执行写入。",
                code="source_record_key_empty",
                details=common
                | {
                    "step": "source",
                    "field": "source_entities/0/key",
                    "action": "为来源主表选择非空唯一键后保存并重新启用。",
                },
            )
        return KingdeeRequestError(
            "来源记录定位失败，未执行写入；请核对触发参数和任务来源表主键。",
            code="source_selector_invalid",
            details=common
            | {
                "step": "source",
                "field": "source_entities/0/key",
                "action": "核对触发参数，并在任务第二步重新确认唯一键。",
            },
        )
    diagnostic = message[:300] if isinstance(error, ValueError) and not any(
        token in message.casefold() for token in ("password", "pwd", "secret", "token", "http:", "https:", "dsn", "密码", "口令")
    ) else ""
    if any(
        token in message
        for token in (
            "来源实体不存在",
            "来源唯一键/版本字段不存在",
            "来源记录唯一键/变更检测字段不存在",
            "字段不存在",
            "来源字段",
            "关联字段不在来源元数据中",
        )
    ):
        return KingdeeRequestError(
            f"来源字段或唯一键已失效，未执行写入。{diagnostic}",
            code="source_field_invalid",
            details=common
            | {
                "step": "source",
                "field": "source_entities",
                "action": "在任务第二步重新读取字段目录，并修正失效的记录唯一键、变更检测字段或关联字段。",
            },
        )
    if any(token in message for token in ("关联", "笛卡尔积", "未关联实体")):
        return KingdeeRequestError(
            f"来源表关联配置无效，未执行写入。{diagnostic}",
            code="source_join_failed",
            details=common
            | {
                "step": "source",
                "field": "joins",
                "action": "在任务第二步检查关联方向、字段类型和明细唯一键。",
            },
        )
    if any(
        token in message for token in ("表达式", "目标 ", "类型不匹配", "必填值为空")
    ):
        return KingdeeRequestError(
            f"筛选或字段映射计算失败，未执行写入。{diagnostic}",
            code="source_expression_failed",
            details=common
            | {
                "step": "mapping",
                "field": "mappings",
                "action": "在任务第四步检查报错字段的表达式、类型和必填值。",
            },
        )
    if any(token in message for token in ("超过", "上限", "多行", "重复明细")):
        return KingdeeRequestError(
            "来源记录或明细超过完整性检查上限，未执行写入。",
            code="source_limit_exceeded",
            details=common
            | {
                "step": "source",
                "field": "source_entities",
                "action": "检查来源唯一键、关联条件和单据明细数量，避免重复放大。",
            },
        )
    return KingdeeRequestError(
        f"来源单据组装失败，未执行写入。{diagnostic or type(error).__name__}；请检查第五步的来源读取与字段映射。",
        code="source_document_incomplete",
        details=common
        | {
            "step": "preview",
            "field": "source_document",
            "action": "在任务第五步使用同一触发值读取预览，并按问题列表修正后重新启用。",
        },
    )


class KingdeeService:
    """Own the NX-to-Kingdee boundary without performing business calculations.

    Order approval follows the action chain snapshotted at task intake. Tasks
    use Save -> Submit -> Audit; Jev still never generates vouchers or claims
    that an unqueried downstream payable exists.
    """

    # Explicit legacy delivery allowlist. New YP objects require task-bound
    # authorization: adding an editor type never authorizes raw API writes.
    # Material groups still use GroupSave at dispatch time; their form id is
    # BD_MATERIAL because QueryGroupInfo/GroupSave are owned by that object.
    _DOCUMENT_FORMS: ClassVar[dict[str, str]] = {
        "material_group": "BD_MATERIAL",
        "material": "BD_MATERIAL",
        "purchase_order": "PUR_PurchaseOrder",
        "purchase_in_stock": "STK_InStock",
        "other_out_stock": "STK_MisDelivery",
        "sales_order": "SAL_SaleOrder",
        "sales_out_stock": OBJECTS["sales_out_stock"][0],
    }
    _TASK_DOCUMENT_FORMS: ClassVar[dict[str, str]] = {
        **OBSERVED_TASK_FORMS,
        "department": OBJECTS["department"][0],
        "stock_gain": OBJECTS["stock_gain"][0],
        "stock_loss": OBJECTS["stock_loss"][0],
        "warehouse": "BD_STOCK",
        "unit_group": "BD_UNITGROUP",
        "unit": "BD_UNIT",
        "supplier": "BD_SUPPLIER",
        "purchase_return": "PUR_MRB",
        "production_return": "STK_Miscellaneous",
        "production_in_stock": OBJECTS["production_in_stock"][0],
    }

    def __init__(
        self,
        store: KingdeeStore,
        *,
        client: KingdeeClient | None = None,
        workflow: KingdeeWorkflow | None = None,
    ) -> None:
        self.store = store
        self.client = client or KingdeeClient()
        self._workflow_seed = workflow or KingdeeWorkflow()
        self._dispatch_lock = ConfigurationGate()
        self._record_locks = KeyedLocks()
        self._command_locks = KeyedLocks()
        self._submit_locks = KeyedLocks()
        from jev_workspace.core.integrations.org_routing import MAX_BRANCHES
        self._execution_slots = threading.BoundedSemaphore(MAX_BRANCHES)
        self._legacy_client_lock = threading.RLock()
        self.sources = SourceMappings(self)
        self.configurations = IntegrationConfigurations(self.store)
        self.targets = TargetProfiles(self.store)
        self.preparations = IntegrationPreparations(
            self.store, self.sources, self.targets
        )
        self.readonly_tasks = ReadonlyTasks(self)
        self.readonly_scheduler = ReadonlyScheduler(self.readonly_tasks)

    def preview_configuration(
        self,
        config,
        *,
        record_key=None,
        after_key=None,
        document_limit=20,
        row_limit=2000,
        now=None,
    ) -> dict:
        """Journal preview outcomes separately from the target-write outbox."""

        snapshot = config.to_dict()
        summary = {
            "run_id": "preview-" + uuid.uuid4().hex,
            "config_id": config.id,
            "config_version": config.version,
            "config_hash": fingerprint(snapshot),
            "mode": "preview_only",
            "status": "running",
            "started_at": utc_now(),
            "finished_at": None,
            "target_written": False,
            "dispatch_allowed": False,
        }
        with PreviewLease(self.store, summary) as lease:
            result = self._preview_configuration_result(
                config,
                record_key=record_key,
                after_key=after_key,
                document_limit=document_limit,
                row_limit=row_limit,
                now=now,
            )
            outcome = {
                "status": result["status"],
                "source_count": result.get("source_count", 0),
                "matched_count": result.get("matched_count", 0),
                "document_count": len(result["documents"]),
                "error_count": len(result.get("errors", [])),
                "source_document_count": result.get("source_document_count", 0),
                "has_more": result.get("has_more", False),
                "read_count": result.get("read_count", 0),
            }
            committed = lease.finish(outcome)
        summary = self.store.integration_run(summary["run_id"])
        if not committed:
            # Do not display a late successful payload after recovery has fenced this worker.
            return {
                **summary,
                "documents": [],
                "has_more": False,
                "errors": ["预览运行已中断，迟到结果已丢弃，请重新预览。"],
            }
        return {**result, **summary}

    def _preview_configuration_result(self, config, **options) -> dict:
        try:
            from jev_workspace.target_catalog import prepare_target_configuration
            config, field_catalog = prepare_target_configuration(self.targets, config)
            binding = self.targets.binding(config)
            from jev_workspace.core.integrations.target_parameters import (
                needs_organization_directory,
            )
            organizations = self.targets.organizations(config.target_profile_id) if needs_organization_directory(config) else None
            result = self.sources.integration_preview(config, field_catalog=field_catalog,
                                                      organizations=organizations, **options)
            result["target_binding"] = binding
            if binding["status"] == "unbound":
                result.setdefault("warnings", []).append(
                    "未绑定目标连接；当前仅为离线目标结构预览。"
                )
        except ValueError as error:
            message = " ".join(str(error).split())[:500]
            result = {
                "status": "failed", "documents": [], "errors": [message],
                "issues": [{"code": "preview_validation_failed", "stage": "preview", "message": message}],
            }
        except Exception:  # noqa: BLE001 - keep connection secrets out of persisted diagnostics
            message = "预览内部错误，请检查来源连接和本地运行环境。"
            result = {
                "status": "failed", "documents": [], "errors": [message],
                "issues": [{"code": "preview_internal_error", "stage": "preview", "message": message}],
            }
        return result

    @classmethod
    def in_memory(cls) -> KingdeeService:
        return cls(KingdeeStore(":memory:"))

    @classmethod
    def from_environment(cls) -> KingdeeService:
        from jev_workspace.db_drivers import runtime_storage_config

        storage = runtime_storage_config()
        if storage["JEV_STORAGE_TARGET"] != "sqlite":
            store = KingdeeStore(
                os.getenv("JEV_KINGDEE_DB_FILE", "").strip() or os.path.join(
                    os.environ.get("JEV_WORKSPACE_ROOT") or os.path.dirname(_default_db_path()), "sqlite.db"
                ),
                engine=storage["JEV_STORAGE_TARGET"],
                external_config=storage,
            )
            settings = store.workflow_settings()
            workflow = (
                KingdeeWorkflow(**settings)
                if settings is not None
                else KingdeeWorkflow.from_environment()
            )
            return cls(store, workflow=workflow)
        path = os.getenv("JEV_KINGDEE_DB_FILE", "").strip() or _default_db_path()
        store = KingdeeStore(path)
        settings = store.workflow_settings()
        workflow = (
            KingdeeWorkflow(**settings)
            if settings is not None
            else KingdeeWorkflow.from_environment()
        )
        return cls(store, workflow=workflow)

    def workflow(self) -> KingdeeWorkflow:
        settings = self.store.workflow_settings()
        return (
            KingdeeWorkflow(**settings) if settings is not None else self._workflow_seed
        )

    def configure_workflow(self, purchase_order_mode: str) -> dict[str, str]:
        workflow = KingdeeWorkflow(purchase_order_mode)
        with self._dispatch_lock:
            self.store.save_workflow_settings(workflow.to_dict())
        return workflow.to_dict()

    def close(self) -> None:
        if not self.readonly_scheduler.stop(closing=True):
            raise RuntimeError("只读调度仍在结束当前查询，暂不关闭任务存储。")
        self.store.close()

    def submit(
        self,
        request: dict[str, Any],
        *,
        client: KingdeeClient | None = None,
        task_bound: bool = False,
    ) -> dict[str, Any]:
        with self._dispatch_lock.reader():
            normalized = self._validate_request(request, allow_task=task_bound)
            if task_bound:
                return self._submit(normalized, client=client, task_bound=True)
            with self._submit_locks.hold(_dedupe_key(normalized)):
                return self._submit(normalized, client=client, task_bound=task_bound)

    def _submit(
        self,
        request: dict[str, Any],
        *,
        client: KingdeeClient | None = None,
        task_bound: bool = False,
        reserved_id: str | None = None,
    ) -> dict[str, Any]:
        policy = self.store.setting("integration-write-policy") or {}
        if policy.get("task_bound_only") and not task_bound:
            raise KingdeeRequestError(
                "当前部署仅允许任务绑定触发；旧版原始报文/手动入口不得绕过归档和状态门禁。"
            )
        normalized = request  # validated by submit before taking the dedupe lock
        if normalized["document_type"] == "material_group" and normalized.get(
            "workflow_target"
        ) in {"submit", "audit"}:
            raise KingdeeRequestError(
                "物料组使用 GroupSave 保存分组目录，不适用物料单据的提交/审核接口。",
                code="group_lifecycle_not_applicable",
            )
        outbox_id = reserved_id or f"kdx-{uuid.uuid4().hex}"
        # Every task call is a new command. The unique storage key is not a business lock.
        dedupe_key = "command:" + outbox_id if task_bound else _dedupe_key(normalized)
        existing = None if task_bound else self.store.get_by_dedupe_key(dedupe_key)
        if existing:
            if (
                existing["payload_sha256"]
                != self.store.payload_hash(normalized["data"])
                or existing.get("push_options", {})
                != normalized.get("push_options", {})
                or existing.get("kingdee_source_fid")
                != normalized.get("source_kingdee_fid")
            ):
                raise KingdeeRequestError(
                    "同一来源单据版本对应不同报文，禁止覆盖；请核对来源版本及映射。"
                )
            existing["deduplicated"] = True
            existing["message"] = "相同 NX 单据版本已受理，返回原投递任务。"
            return existing

        mutation = normalized.get("mutation") if task_bound else None
        now = utc_now()
        values = {
            "outbox_id": outbox_id,
            "dedupe_key": dedupe_key,
            "request_id": normalized["request_id"],
            "source_system": normalized["source_system"],
            "document_type": normalized["document_type"],
            "form_id": normalized["form_id"],
            "source_document_id": normalized["source_document_id"],
            "source_record_id": normalized["source_record_id"],
            "source_document_no": normalized["source_document_no"],
            "source_version": normalized["source_version"],
            "mapping_version": normalized["mapping_version"],
            # Preserve explicit mapping/assignment order for the target Save
            # protocol. Canonical hashes still use json_dumps(sort_keys=True);
            # transport serialization must not silently reorder dependent fields.
            "payload_json": json.dumps(normalized["data"], ensure_ascii=False, separators=(",", ":")),
            "push_options_json": json_dumps(normalized.get("push_options") or {}),
            "payload_sha256": self.store.payload_hash(normalized["data"]),
            "status": "received",
            "workflow_target": normalized.get("workflow_target")
            or self.workflow().target(
                normalized["document_type"], normalized["form_id"]
            ),
            "attempt_count": 0,
            "next_retry_at": None,
            "kingdee_fid": mutation.get("fid") if mutation else None,
            "kingdee_bill_no": mutation.get("number") if mutation else None,
            "kingdee_save_status": None,
            "kingdee_submit_status": None,
            "kingdee_audit_status": None,
            "kingdee_push_status": None,
            "kingdee_source_fid": normalized["source_kingdee_fid"],
            "kingdee_source_entry_id": normalized["source_kingdee_entry_id"],
            "kingdee_downstream_status": None,
            "kingdee_voucher_status": "manual_kingdee",
            "response_json": json_dumps({"mutation": mutation}) if mutation else "{}",
            "error_code": None,
            "error_message": None,
            "created_at": now,
            "updated_at": now,
            "finished_at": None,
        }
        if task_bound and mutation and mutation.get("resume_after"):
            values["kingdee_save_status"] = "success"
            if mutation["resume_after"] == "submit":
                values["kingdee_submit_status"] = "success"
        item = self.store.create(values)
        if task_bound and normalized.get("command_target_binding"):
            self.store.put_setting(
                "integration-command-target:" + outbox_id,
                normalized["command_target_binding"],
            )
        self.store.update(outbox_id, status="queued")

        if normalized["dispatch_mode"] == "sync" and (client or self.client).configured:
            return self.dispatch(outbox_id, client=client)
        item = self.store.get(outbox_id) or item
        item["deduplicated"] = False
        item["message"] = (
            "已进入目标系统投递队列；当前未启用真实目标系统 WebAPI。"
            if not self.client.configured
            else "已进入目标系统投递队列；当前未启用自动消费，即时联调请使用 sync。"
        )
        return item

    def dispatch(
        self, outbox_id: str, *, client: KingdeeClient | None = None
    ) -> dict[str, Any]:
        with self._dispatch_lock.reader(), self._command_locks.hold(outbox_id), (
            self._legacy_client_lock if client is None else nullcontext()
        ):
            return self._dispatch(outbox_id, client=client)

    @measured("target_dispatch")
    def _dispatch(
        self, outbox_id: str, *, client: KingdeeClient | None = None
    ) -> dict[str, Any]:
        item = self.store.get(outbox_id)
        if item is None:
            raise KingdeeRequestError("目标系统投递任务不存在。")
        if str(item.get("dedupe_key", "")).startswith("retired:"):
            raise KingdeeRequestError(
                "本命令已解除重投限制并退役，不能再次执行旧命令；请从任务入口发起新请求。",
                code="command_retired",
            )
        policy = self.store.setting("integration-write-policy") or {}
        if policy.get("task_bound_only") and not item.get(
            "source_system", ""
        ).startswith("nx-task:"):
            raise KingdeeRequestError(
                "当前部署禁止旧版队列投递；请通过具备状态门禁的任务绑定入口。"
            )
        if client is None and item.get("source_system", "").startswith("nx-task:"):
            raise KingdeeRequestError(
                "任务绑定命令禁止用全局连接手动重投；须核对任务账套和来源状态。"
            )
        client = client or self.client
        if item["status"] == "unknown":
            return self._with_message(
                outbox_id, "目标系统请求结果不确定，请先在目标系统核实，禁止自动重投。"
            )
        if item.get("finished_at") and item["status"] in {
            "saved",
            "submitted",
            "audited",
            "completed",
        }:
            item["message"] = "目标系统单据已完成当前链路，未重复投递。"
            return item
        # Old unfinished tasks have no snapshot: stop conservatively at Save.
        target = item.get("workflow_target") or "save"
        if not client.configured:
            self.store.update(
                outbox_id, workflow_target=target, kingdee_voucher_status="manual_kingdee",
                status="queued",
                error_code="kingdee_not_configured",
                error_message="目标系统 WebAPI 尚未配置，未执行真实写入。",
            )
            return self._with_message(
                outbox_id, "目标系统未配置，任务继续保留在队列中。"
            )

        attempt_count = int(item.get("attempt_count") or 0) + 1
        self.store.update(
            outbox_id, workflow_target=target, kingdee_voucher_status="manual_kingdee",
            status="sending", attempt_count=attempt_count, finished_at=None
        )
        current_operation = "save"
        responses = dict(item.get("response") or {})
        mutation = responses.get("mutation") or {}
        from jev_workspace.core.integrations import org_storage
        from jev_workspace.core.integrations.entry_receipts import (
            positive,
            verify_entries,
        )
        scope = mutation.get("org_scope") or {}
        reserved = False
        try:
            if scope.get("master") and mutation.get("resume_after"):
                owner = self.store.setting(org_storage.master_key(scope)) or {}
                if (owner.get("state") != "bound" or owner.get("scope") != scope
                        or owner.get("fid") != mutation.get("fid")
                        or not owner.get("business_hash") or owner["business_hash"] != mutation.get("business_hash")):
                    raise KingdeeClientError("org_binding_conflict", "继续投递前资料发生变化，请重新提交。")
            if scope and mutation.get("operation") not in LIFECYCLE and item.get("kingdee_save_status") != "success":
                try:
                    org_storage.reserve(self.store, scope, outbox_id, mutation.get("fid"))
                    reserved = bool(scope.get("master"))
                except org_storage.BindingConflict as error:
                    raise KingdeeClientError("org_binding_conflict", str(error)) from error
            # Freeze the published Audit option with this command. Never infer it from an error.
            audit_options = {"ignore_negative_stock": True} if mutation.get("ignore_negative_stock") is True else {}
            if item.get("kingdee_source_fid") and item["document_type"] == "purchase_in_stock":
                raise KingdeeClientError("push_retired", "旧下推命令不可转为直接新增，请核对原单。")
            if mutation.get("operation") in LIFECYCLE:
                current_operation = mutation["operation"]
                # A single transition is not a workflow endpoint. Never fall through to Save.
                args = {"form_id": item["form_id"], "fid": mutation["fid"]}
                reverse = current_operation in {"unaudit", "withdraw"}
                if reverse:
                    result = client.reverse_action(action=current_operation, **args)
                else:
                    result = client.submit(**args) if current_operation == "submit" else client.audit(**args, **audit_options)
                if result.fid and str(result.fid) != mutation["fid"]:
                    raise KingdeeClientError("kingdee_action_identity_mismatch", "动作返回内码与原单不一致。", unknown=True)
                responses[current_operation] = result.response
                fields = {} if reverse else {f"kingdee_{current_operation}_status": "success"}
                self.store.update(outbox_id, status="completed" if reverse else LIFECYCLE[current_operation],
                                  kingdee_bill_no=result.bill_no or item.get("kingdee_bill_no"),
                                  response_json=responses, error_code=None, error_message=None,
                                  finished_at=utc_now(), **fields)
                return self._with_message(outbox_id, "金蝶已完成指定的单步操作。")
            reverse_step = "withdraw" if mutation.get("withdraw") else "unaudit"
            if mutation.get(reverse_step) and reverse_step not in responses:
                current_operation = reverse_step
                reversed_doc = client.reverse_action(action=reverse_step, form_id=item["form_id"], fid=mutation["fid"])
                if reversed_doc.fid and str(reversed_doc.fid) != mutation["fid"]:
                    raise KingdeeClientError("kingdee_action_identity_mismatch", "动作返回内码与原单不一致。", unknown=True)
                responses[reverse_step] = reversed_doc.response
                self.store.update(outbox_id, response_json=responses)
            if mutation.get("operation") == "delete":
                current_operation = "delete"
                removed = client.reverse_action(action="delete", form_id=item["form_id"], fid=mutation["fid"],
                                                group_field=mutation.get("group_field"))
                responses["delete"] = removed.response
                tombstone = None
                if reserved:
                    tombstone = {"command": outbox_id, "scope": scope, "state": "deleted", "fid": mutation["fid"]}
                try:
                    self.store.update(outbox_id, status="completed", response_json=responses,
                                      org_record=tombstone, finished_at=utc_now())
                except Exception as exc:
                    if not tombstone:
                        raise
                    raise KingdeeClientError("org_delete_persist_failed", "删除结果记录异常，请核对原命令。", unknown=True) from exc
                return self._with_message(outbox_id, "金蝶已删除原记录。")
            if item.get("kingdee_save_status") != "success":
                current_operation = "save"
                target_data = deepcopy(item["data"])
                save_operation = (
                    client.group_save
                    if item["document_type"] == "material_group"
                    else client.save
                )
                result = save_operation(form_id=item["form_id"], data=target_data)
                responses["save"] = result.response
                if mutation.get("fid") and str(result.fid) != mutation["fid"]:
                    raise KingdeeClientError("kingdee_update_identity_mismatch",
                                             "保存返回的内码与原单不一致，未继续提交或审核。", unknown=True)
                org_record = None
                if scope:
                    try:
                        fid = positive(result.fid)
                        rows = [] if scope["master"] else verify_entries(mutation["entry_plan"], fid, result.response)
                    except ValueError as error:
                        responses["entry_receipt"] = {"state": "unverified"}
                        self.store.update(outbox_id, status="unknown", kingdee_fid=result.fid,
                                          kingdee_bill_no=result.bill_no, kingdee_save_status="success",
                                          response_json=responses, error_code="receipt_unverified",
                                          error_message=str(error), finished_at=utc_now())
                        return self._with_message(outbox_id, "金蝶已保存，回执待核验，禁止重复投递。")
                    if rows:
                        responses["entry_receipt"] = {"state": "ready", "rows": rows}
                    org_record = {"command": outbox_id, "scope": scope, "fid": fid, "recorded_at": utc_now(),
                                  "record_id": item["source_record_id"], "version": item["source_version"],
                                  "business_hash": mutation.get("business_hash"),
                                  "number": result.bill_no or mutation.get("number"), "state": "bound" if scope["master"] else "ready",
                                  "rows": rows}
                # A Save-only receipt and its final status must commit together. Multi-step
                # workflows still checkpoint Save before contacting the target again.
                progress = _finished_fields(item) if target == "save" else {"status": "sending"}
                try:
                    item = self.store.update(
                        outbox_id, **({"org_record": org_record} if org_record else {}), **progress,
                        kingdee_fid=result.fid, kingdee_bill_no=result.bill_no or mutation.get("number"),
                        kingdee_save_status="success", response_json=responses, error_code=None, error_message=None,
                    ) or item
                except Exception:
                    if not org_record:
                        raise
                    responses["entry_receipt"] = {"state": "unverified"}
                    self.store.update(outbox_id, status="unknown", kingdee_fid=result.fid,
                                      kingdee_bill_no=result.bill_no, kingdee_save_status="success",
                                      response_json=responses, error_code="receipt_persist_failed",
                                      error_message="目标已保存，身份或回执未能确认落库。", finished_at=utc_now())
                    return self._with_message(outbox_id, "原命令待核验，禁止自动重投。")

                if target == "save":
                    return dict(item, deduplicated=False, message="已完成本次指定的金蝶操作。")

            if target in {"submit", "audit"}:
                if not item.get("kingdee_fid"):
                    raise KingdeeClientError(
                        "kingdee_missing_fid",
                        "目标系统保存成功但未返回 FID，无法执行提交/审核。",
                    )
                if item.get("kingdee_submit_status") != "success":
                    current_operation = "submit"
                    submit_result = client.submit(
                        form_id=item["form_id"],
                        fid=item["kingdee_fid"],
                        bill_no=item.get("kingdee_bill_no"),
                    )
                    responses["submit"] = submit_result.response
                    item = (
                        self.store.update(
                            outbox_id,
                            status="sending",
                            kingdee_submit_status="success",
                            response_json=responses,
                            error_code=None,
                            error_message=None,
                        )
                        or item
                    )
                if target == "audit" and item.get("kingdee_audit_status") != "success":
                    current_operation = "audit"
                    audit_result = client.audit(
                        **audit_options,
                        form_id=item["form_id"],
                        fid=item["kingdee_fid"],
                        bill_no=item.get("kingdee_bill_no"),
                    )
                    responses["audit"] = audit_result.response
                    item = (
                        self.store.update(
                            outbox_id,
                            status="sending",
                            kingdee_audit_status="success",
                            response_json=responses,
                            error_code=None,
                            error_message=None,
                        )
                        or item
                    )
            self.store.update(outbox_id, response_json=responses, error_code=None,
                              error_message=None, **_finished_fields(item))
        except KingdeeClientError as error:
            if reserved and not error.unknown and current_operation not in ("submit", "audit"):
                org_storage.release_rejected(self.store, scope, outbox_id)
            status = "unknown" if error.unknown else "failed"
            operation_field = {
                "save": "kingdee_save_status",
                "push": "kingdee_push_status",
                "submit": "kingdee_submit_status",
                "audit": "kingdee_audit_status",
            }.get(current_operation)
            responses["failed_operation"] = current_operation
            self.store.update(
                outbox_id,
                status=status,
                **({operation_field: status} if operation_field else {}),
                response_json=responses,
                error_code=error.code,
                error_message=str(error)[:500],
                finished_at=utc_now(),
            )
            return self._with_message(
                outbox_id,
                "目标系统请求结果不确定，请按本次命令查询。"
                if error.unknown
                else f"目标系统 {current_operation} 失败。",
            )

        return self._with_message(
            outbox_id,
            "已完成本次指定的金蝶操作。",
        )

    @traced_trigger
    def trigger_task(
        self,
        task_id: str,
        *,
        selector: dict[str, Any],
        request_id: str | None = None,
        expected_task_version: int | None = None,
        operation: str = "auto",
        org_code: str | None = None,
        _batch_snapshot: dict | None = None,
    ) -> dict[str, Any]:
        """Read one complete NX document and automatically deliver it to its task target.

        The caller chooses a task-owned selector and an optional single operation.
        The published task owns the form, account, source SQL, mappings and default chain.
        """

        if request_id is None:
            request_id = "nxreq-" + uuid.uuid4().hex
        if not str(task_id).strip() or not str(request_id).strip():
            raise KingdeeRequestError("任务或内部追踪标识不能为空。")
        if expected_task_version is not None and (
            type(expected_task_version) is not int or expected_task_version < 1
        ):
            raise KingdeeRequestError("expected_task_version 必须是正整数。")
        if not isinstance(selector, dict):
            raise KingdeeRequestError("selector 必须是对象。")
        record_id = selector.get("record_id")
        business_no = selector.get("business_no")
        if any(
            isinstance(value, bool)
            for value in (record_id, business_no)
            if value is not None
        ):
            raise KingdeeRequestError("selector 定位值不能是布尔值。")
        record_id = str(record_id).strip() if record_id is not None else None
        business_no = str(business_no).strip() if business_no is not None else None
        if record_id == "":
            record_id = None
        if business_no == "":
            business_no = None

        with self._record_locks.hold((task_id, record_id, business_no)), execution_slot(
            self._execution_slots, self._dispatch_lock
        ):
            config_dict = self.configurations.get(task_id)
            if not config_dict:
                raise KingdeeRequestError("任务不存在，不能触发。")
            from jev_workspace.core.integrations.configuration import IntegrationConfig

            config = IntegrationConfig.from_dict(config_dict)
            trigger_selector = (
                str(config.target_options.get("trigger_selector", "")).strip().lower()
            )
            if trigger_selector not in {"record_id", "business_no"}:
                raise KingdeeRequestError(
                    "任务未锁定触发定位方式；请在任务基本信息 target_options.trigger_selector 中明确填写 record_id 或 business_no。"
                )
            supplied = {"record_id": record_id, "business_no": business_no}
            if supplied[trigger_selector] is None:
                raise KingdeeRequestError(
                    f"当前任务只允许使用 {trigger_selector} 定位，缺少对应触发字段。"
                )
            other_selector = (
                "business_no" if trigger_selector == "record_id" else "record_id"
            )
            if supplied[other_selector] is not None:
                raise KingdeeRequestError(
                    f"当前任务只允许使用 {trigger_selector} 定位，禁止同时传入 {other_selector}。"
                )
            if not config.enabled or config.status != "enabled":
                raise KingdeeRequestError("任务未启用，不能触发。")
            if config.target_system != "kingdee":
                raise KingdeeRequestError("当前任务目标适配器不受支持。")
            if expected_task_version is None:
                expected_task_version = config.version
            if config.version != expected_task_version:
                raise KingdeeRequestError("任务版本已变化，请重新读取任务后触发。")
            if operation not in TRIGGER_OPERATIONS:
                raise KingdeeRequestError(f"operation 仅支持 {OPERATION_OPTIONS}。", code="invalid_operation")
            if "Push" in config.target_actions or config.target_options.get("push"):
                raise KingdeeRequestError("采购下推已移除，请在第一步选择直接保存动作链并发布。", code="push_retired")
            from jev_workspace.core.integrations import org_routing
            try:
                config, org_route = org_routing.resolve_route(config, org_code, self.targets)
            except ValueError as error:
                raise KingdeeRequestError(str(error), code="org_route_invalid",
                                          details={"stage": "target_binding", "field": "org_code"}) from error
            identity_only = operation in IDENTITY_ONLY
            try:
                from jev_workspace.target_catalog import (
                    prepare_target_configuration,
                    target_catalog_identity,
                )
                if identity_only and config.target_type in OBSERVED_TASK_FORMS:
                    # These operations skip Save preparation. They still need a registered,
                    # matching task form; a directory pilot cannot authorize an action.
                    _, form, _, _ = target_catalog_identity(config.to_dict())
                    if form != OBSERVED_TASK_FORMS[config.target_type]:
                        raise ValueError("任务目标表单与受控适配器不一致。")
                if identity_only:
                    # No Save mappings, unit lookups or Save defaults for an identity-only action.
                    field_catalog = None
                else:
                    config, field_catalog = prepare_target_configuration(self.targets, config, allow_unbound=False)
            except ValueError as error:
                raise KingdeeRequestError(str(error), details={"stage": "target_catalog", "field": "mappings",
                    "action": "请核对任务目标连接及第四步映射所用的目标字段、枚举。"}) from error
            route = config.target_options.get("route_review")

            try:
                if _batch_snapshot is not None and "resolved" in _batch_snapshot:
                    resolved_id, external_record_id = _batch_snapshot["resolved"]
                else:
                    resolved_id = self.sources.resolve_integration_record(
                        config,
                        record_id=record_id,
                        business_no=business_no,
                    )
                    external_record_id = record_id or resolved_id
                    if business_no is not None and config.source_entities[0].key.casefold() != "recordid":
                        external_record_id = self.sources.external_record_id_for_business(config, business_no, resolved_id)
                    if _batch_snapshot is not None:
                        _batch_snapshot["resolved"] = (resolved_id, external_record_id)
            except Exception as error:
                raise _source_trigger_error(error, stage="source_lookup") from error
            from jev_workspace.core.integrations import nx_writeback
            try:
                nx_writeback.retry_document_writeback(self, config, resolved_id)
            except ValueError as error:
                raise KingdeeRequestError(str(error), code="nx_writeback_failed") from error
            try:
                result = self.sources.integration_preview(
                    config,
                    record_key=resolved_id,
                    document_limit=1,
                    row_limit=2000,
                    canonical_record_key=True,
                    operation=operation,
                    evaluation_id="trigger-" + request_id[:32],
                    **({"batch_snapshot": _batch_snapshot} if _batch_snapshot is not None else {}),
                    field_catalog=field_catalog,
                )
            except Exception as error:
                raise _source_trigger_error(error, stage="source_assembly") from error
            if (
                result.get("status") == "empty"
                and not result.get("errors")
                and not result.get("has_more")
                and not result.get("documents")
            ):
                miss = result.get("filter_miss")
                if miss:
                    actual = "，".join(f"{key}={value}" for key, value in miss["values"].items())
                    message = f"来源第 {miss['row']} 行未通过第三步筛选：{miss['expression']}。实际：{actual}。"
                else:
                    message = f"来源主键 {resolved_id} 已定位，但第二步关联查询返回 0 行；请核对关联键及 INNER JOIN。"
                raise KingdeeRequestError(
                    message + "未执行目标写入。",
                    code="source_filter_not_matched",
                    details={
                        "stage": "source_filter" if miss else "source_join",
                        "step": "filters" if miss else "source",
                        "field": "filters" if miss else "joins",
                        "action": "核对筛选表达式和实际值。" if miss else "核对第二步主表和关联表的匹配记录。",
                        "new_dispatch_started": False,
                    },
                )
            if (
                result.get("status") != "sample_validated"
                or result.get("errors")
                or result.get("has_more")
                or len(result.get("documents", [])) != 1
            ):
                preview_errors = [
                    " ".join(str(item).split())[:500]
                    for item in (result.get("errors") or [])
                    if str(item).strip()
                ][:20]
                preview_issues = [
                    item for item in (result.get("issues") or [])
                    if isinstance(item, dict) and str(item.get("message") or "").strip()
                ][:20]
                if preview_errors:
                    reason = preview_errors[0]
                elif result.get("has_more"):
                    reason = "来源读取窗口未覆盖完整单据，无法确定全部分录。"
                elif len(result.get("documents", [])) != 1:
                    reason = f"本次触发应生成一张单据，实际生成 {len(result.get('documents', []))} 张。"
                else:
                    reason = f"报文组装状态为 {result.get('status') or '未返回'}。"
                message = f"JEV 未生成可投递报文：{reason}未调用金蝶。"
                raise KingdeeRequestError(
                    message,
                    code="source_document_incomplete",
                    details={
                        "stage": "source_validation",
                        "step": "preview",
                        "field": "source_document",
                        "action": "在任务第五步使用同一 RecordID 读取预览，并按下方问题列表修正来源字段、关联或映射后重试。",
                        "blocking_scope": "jev_source_validation",
                        "blocking_reason": message,
                        "preview_status": result.get("status"),
                        "preview_errors": preview_errors,
                        "issues": preview_issues,
                        "matched_count": result.get("matched_count", 0),
                        "document_count": len(result.get("documents", [])),
                        "has_more": bool(result.get("has_more")),
                        "new_dispatch_started": False,
                    },
                )
            document = result["documents"][0]
            data = {} if identity_only else document.get("data")
            if not isinstance(data, dict) or (not data and not identity_only):
                raise KingdeeRequestError(
                    "来源映射报文为空，未执行写入。",
                    code="source_mapping_empty",
                    details={
                        "stage": "source_mapping",
                        "step": "mapping",
                        "field": "mappings",
                        "action": "在任务第四步补齐目标字段映射和必填值。",
                        "new_dispatch_started": False,
                    },
                )
            route_form = route.get("form_id") if isinstance(route, dict) else None
            form_id = str(
                route_form
                or self._DOCUMENT_FORMS.get(config.target_type)
                or self._TASK_DOCUMENT_FORMS.get(config.target_type, "")
            ).strip()
            if not form_id:
                raise KingdeeRequestError("任务未绑定受控目标系统 FormId。")
            actions = [str(item).strip().lower() for item in config.target_actions]
            action_map = {
                "save": "save",
                "保存": "save",
                "submit": "submit",
                "提交": "submit",
                "audit": "audit",
                "审核": "audit",
            }
            workflow_target = action_map.get(actions[-1], "") if actions else ""
            if operation in LIFECYCLE or operation == "save":
                workflow_target = operation
            if not workflow_target:
                raise KingdeeRequestError("任务执行动作必须是保存、提交或审核。")
            model = data.get("Model") if isinstance(data.get("Model"), dict) else {}
            expected_bill_type = (
                route.get("bill_type") if isinstance(route, dict) else None
            )
            if expected_bill_type and not identity_only:
                actual_bill_type = model.get("FBillTypeID", model.get("FBillType"))
                if (
                    not isinstance(actual_bill_type, dict)
                    or actual_bill_type.get("FNumber") != expected_bill_type
                ):
                    raise KingdeeRequestError(
                        f"第四步单据类型与任务路径不一致：期望 {expected_bill_type}，"
                        f"实际 {actual_bill_type.get('FNumber') if isinstance(actual_bill_type, dict) else '未提供'}；请核对目标单据类型映射。",
                        code="route_mismatch",
                    )
            source_no = model.get("FBillNo") or business_no
            request = {
                "request_id": request_id,
                "source_system": "nx-task:" + config.id,
                "document_type": config.target_type,
                "form_id": form_id,
                "source_document_id": str(resolved_id),
                "source_record_id": str(external_record_id),
                "source_document_no": str(source_no) if source_no else None,
                "mapping_version": str(config.version),
                "dispatch_mode": "sync",
                "workflow_target": workflow_target,
                "data": data,
            }
            try:
                command_binding = self._command_binding(config)
                client = self.targets.dispatch_client(config)
            except ValueError as error:
                raise KingdeeRequestError(str(error), details={"stage": "target_binding", "field": "target_profile_id",
                    "action": "请核对目标连接及任务绑定的账套。"}) from error
            from jev_workspace.core.integrations.kingdee.mutations import (
                prepare_operation,
            )
            identity = document.get("identity") or {}
            expected_record = resolved_id if config.source_entities[0].key.casefold() == "recordid" else external_record_id
            if identity.get("record_id") is not None and str(identity["record_id"]) != str(expected_record):
                raise KingdeeRequestError(
                    f"来源记录已变化：定位 RecordID={external_record_id}，读取到 {identity['record_id']}，请重新读取当前记录。",
                    code="source_identity_changed", details={"stage": "source_lookup", "field": "RecordID"})
            if org_route:
                try:
                    from jev_workspace.core.integrations.org_storage import (
                        require_projection,
                    )
                    require_projection(self.store)
                    scope = org_routing.source_scope(config, org_route, form_id, resolved_id, identity)
                    if scope["master"]:
                        from jev_workspace.core.integrations.master_recovery import reconcile
                        try:
                            bound = reconcile(self, config, scope, client)
                        except ValueError as exc:
                            raise KingdeeRequestError(str(exc), code="org_reconcile", details={"stage":"reconcile"}) from exc
                        business_hash = fingerprint(data) if not identity_only else None
                        identity = org_routing.master_identity(self.store, scope, identity, operation=operation)
                    elif operation not in IDENTITY_ONLY and not identity.get("entry_field"):
                        raise ValueError("来源单据缺少可核验的 kdEntryID 明细列。")
                except KingdeeRequestError:
                    raise
                except ValueError as error:
                    raise KingdeeRequestError(str(error), code="org_identity_invalid",
                                              details={"stage": "source_identity", "field": "orgID"}) from error
            current_master = {}
            master = bool(org_route and scope["master"])
            request["mutation"] = prepare_operation(config, client, form_id, operation, identity, data,
                **({"current_master": current_master} if master else {}))
            if master and not identity_only:
                mutation = request["mutation"]
                mutation["business_hash"] = business_hash
                # Compare mapped business data before injecting the target PK or Save options.
                # This is only for a fresh organization delivery, not a forced update.
                if (operation == "auto"
                        and bound.get("business_hash") == business_hash and mutation.get("fid")
                        and bound.get("fid") == mutation["fid"] and current_master.get("number") == bound.get("number")):
                    state = current_master.get("status")
                    if current_master.get("forbid") == "B":
                        raise KingdeeRequestError("资料已禁用，请在金蝶核对启用状态后重新提交。")
                    if workflow_target == "save" or state == "C" or (state == "B" and workflow_target == "submit"):
                        mutation["already_complete"] = True
                    elif state in ("A", "B", "D"):
                        mutation["resume_after"] = "submit" if state == "B" else "save"
                        mutation.pop("unaudit", None)
                        mutation.pop("withdraw", None)
                    else:
                        raise KingdeeRequestError("无法确认金蝶当前审核状态，请核对查看权限后重新提交。")
            if org_route:
                request["mutation"]["org_scope"] = scope
                if not scope["master"] and not identity_only:
                    from jev_workspace.core.integrations.entry_receipts import (
                        prepare_entries,
                    )
                    try:
                        request["mutation"]["entry_plan"] = prepare_entries(form_id, identity, data)
                    except ValueError as error:
                        raise KingdeeRequestError(str(error), code="org_entries_invalid") from error
            if (config.target_options.get("action_options", {}).get("ignore_negative_stock") is True
                    and workflow_target == "audit" and operation != "delete"):
                request["mutation"]["ignore_negative_stock"] = True
            if config.target_options.get("nx_writeback"):
                request["mutation"]["nx_writeback"] = dict(config.target_options["nx_writeback"])
            request["source_version"] = fingerprint({"task": config.to_dict(), "record_id": resolved_id,
                                                     "operation": request["mutation"]["operation"], "data": data,
                                                     **({"identity": identity} if org_route else {})})
            self._assert_trigger_version(config.id, config.version)
            if self._command_binding(config) != command_binding:
                raise KingdeeRequestError(
                    "目标连接在执行期间变化，未执行新的目标写入。",
                    code="task_changed",
                )
            # No historical replay, per-record claim, or duplicate-code preflight.
            # This explicit call goes to Kingdee once and receives its result.
            request["command_target_binding"] = command_binding
            if _batch_snapshot is None and request["mutation"].get("already_complete"):
                unchanged_result = {"status": "completed" if operation == "delete" else {"save":"saved", "submit":"submitted", "audit":"audited"}[workflow_target],
                          "trigger_task_id":config.id, "source_record_id":str(external_record_id),
                          "document_type":config.target_type, "form_id":form_id,
                          "kingdee_fid":bound["fid"], "kingdee_bill_no":bound.get("number"),
                          "kingdee_document_exists":operation != "delete", "kingdee_status_verified":current_master.get("verified", False),
                          "kingdee_document_status":current_master.get("status"),
                          "kingdee_document_status_name":current_master.get("label"),
                          "kingdee_forbid_status":current_master.get("forbid"),
                          "response":{"mutation":request["mutation"]}, "unchanged":True}
                return nx_writeback.apply(self, config, unchanged_result, verified=True, data=data)
            if _batch_snapshot is not None:
                # The coordinator validates all targets before allowing the first write.
                return {"request": self._validate_request(request, allow_task=True),
                        "client": client, "config": config, "current_master": current_master}
            result = self.submit(request, client=client, task_bound=True)
            result.update(
                command_id=result["outbox_id"],
                automatic_dispatch=True,
                trigger_task_id=config.id,
                source_record_id=str(external_record_id),
                source_document_id=str(resolved_id),
            )
            nx_writeback.apply(self, config, result, data=data)
            return command_status(result)

    def _command_binding(self, config) -> dict[str, Any]:
        """Return the non-secret target identity used by a command.

        TargetProfiles supplies the full endpoint binding in production.  The
        small fallback keeps source/guard unit doubles compatible without
        weakening production provenance: a real TargetProfiles instance always
        has ``command_binding`` and therefore never uses this branch.
        """
        resolver = getattr(self.targets, "command_binding", None)
        if callable(resolver):
            return resolver(config)
        return {
            "profile_id": str(getattr(config, "target_profile_id", "")),
            "system": str(getattr(config, "target_system", "")),
            "base_url": "",
            "account_id": str(getattr(config, "target_account", "")),
        }

    def _assert_trigger_version(self, task_id: str, version: int) -> None:
        current = self.configurations.get(task_id)
        if (
            not current
            or current.get("version") != version
            or not current.get("enabled")
            or current.get("status") != "enabled"
        ):
            raise KingdeeRequestError(
                "执行期间任务配置或启停状态已变化，未执行新的目标写入。",
                code="task_changed",
            )

    def query_target(self, task_id: str, *, target_id=None, target_number=None) -> dict:
        """Use the current saved task's account, not its source or outbox history.

        Disabled tasks remain readable. Deleted tasks cannot locate new target
        reads; existing command lookups still use their original binding snapshot.
        """
        from jev_workspace.core.integrations.configuration import IntegrationConfig
        from jev_workspace.core.integrations.kingdee.target_query import (
            read_target_document,
        )

        try:
            saved = self.configurations.get(task_id)
            if saved is None:
                raise KingdeeRequestError("任务不存在；目标查询需要当前保存的任务。",
                                          code="integration_task_not_found")
            config = IntegrationConfig.from_dict(saved)
            if config.target_options.get("org_routes"):
                raise KingdeeRequestError("组织任务必须按 command_id 查询原账套，不默认选择主目标。", code="org_route_required")
            default_form = self._DOCUMENT_FORMS.get(config.target_type) or self._TASK_DOCUMENT_FORMS.get(config.target_type)
            route = config.target_options.get("route_review") or {}
            form_id = str(route.get("form_id") or default_form or "").strip()
            forms = {default_form} if default_form else set()
            if config.target_type == "production_return":
                forms.add("PRD_ReturnMtrl")
            if (config.target_system != "kingdee" or not config.target_profile_id
                    or form_id.casefold() not in {f.casefold() for f in forms}):
                raise ValueError("目标连接或物理对象未受控绑定。")
            inspection, _ = self.targets.readonly_inspection(config)
        except KingdeeRequestError:
            raise
        except Exception:  # noqa: BLE001 - credentials must not escape the public read boundary
            raise KingdeeRequestError("任务的目标连接、账套或对象绑定无效，请在集成服务中核查。",
                                      code="target_query_binding_invalid") from None
        try:
            from jev_workspace.core.integrations.kingdee.group_binding import (
                task_group_field,
            )
            observed = read_target_document(inspection, form_id, config.target_type,
                                            target_id=target_id, target_number=target_number,
                                            group_field_key=task_group_field(config) if config.target_type == "material_group" else None)
        except KingdeeClientError as error:
            if error.code == "target_identity_ambiguous":
                raise KingdeeRequestError("目标编码命中多条数据；请改用金蝶 target_id 精确查询。",
                                          code="target_identity_ambiguous") from None
            reason = {"kingdee_auth_failed": "登录失败，请检查目标账号及账套",
                      "kingdee_network_error": "连接中断或超时，请检查目标服务及网络",
                      "kingdee_view_failed": "查看原单失败，请核对目标查看权限",
                      "kingdee_inspection_failed": "读取表单元数据失败，请核对目标读取权限",
                      "kingdee_identity_mismatch": "目标身份发生变化，请按内码重新读取"}.get(
                          error.code, "响应结构无法核实，请核对目标对象和表单字段")
            raise KingdeeRequestError(f"金蝶 {form_id} 查询失败：{reason}；不能判定目标不存在。",
                                      code="target_query_failed") from None
        except Exception:  # noqa: BLE001 - transport/metadata errors can contain private upstream data
            raise KingdeeRequestError("金蝶只读查询失败或目标元数据不兼容；不能据此判定目标不存在。",
                                      code="target_query_failed") from None
        return {"task_id": config.id, "task_version": config.version,
                "target_system": config.target_system, "target_type": config.target_type,
                "target_form_id": form_id, "target_profile_id": config.target_profile_id,
                "lookup_mode": "target_id" if target_id is not None else "target_number",
                "target_id": target_id, "target_number": target_number,
                "record_id": None, "command_id": None, "delivery_status": "not_applicable",
                "command_history_queried": False, "nx_writeback_persisted": False,
                "kingdee_status_checked_at": utc_now(), "kingdee_query_error_code": None,
                "kingdee_fid": None, "kingdee_bill_no": None,
                "kingdee_document_status": None, "kingdee_document_status_name": None,
                "kingdee_forbid_status": None, **observed}

    def query_command(self, command_id: str) -> dict | None:
        """Return delivery history plus a fresh, separately verified target state.

        Never mutate delivery history after a finance user audits/unaudits in
        Kingdee, and never infer live state from Save/Submit operation results.
        """
        item = self.store.get(command_id)
        if item is None:
            return None
        result = dict(
            item,
            command_id=command_id,
            kingdee_status_verified=False,
            kingdee_document_status=None,
            kingdee_document_status_name=None,
            kingdee_forbid_status=None,
            kingdee_document_exists=None,
            kingdee_query_error_code=None,
            kingdee_status_checked_at=None,
        )
        if not item.get("kingdee_fid"):
            result["kingdee_query_status"] = "pending_identity"
            return command_status(result)
        binding = self.store.setting("integration-command-target:" + command_id)
        if not binding:
            result["kingdee_query_status"] = "binding_unavailable"
            result["kingdee_query_error_code"] = "command_target_not_snapshotted"
            return command_status(result)
        result["kingdee_status_checked_at"] = utc_now()
        try:
            observed = self.targets.command_document_status(
                binding,
                item["form_id"],
                str(item["kingdee_fid"]),
                item["document_type"],
                item.get("data"),
            )
            result.update(observed)
        except Exception:  # noqa: BLE001 - upstream errors can include credentials/business data
            result["kingdee_query_status"] = "query_failed"
            result["kingdee_query_error_code"] = "target_status_query_failed"
        return command_status(result)

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "integration": "kingdee",
            "configured": self.client.configured,
            "write_enabled": bool(self.client.configured),
            "cache": self.store.stats(),
            "workflow": self.workflow().to_dict(),
            "boundary": {
                "nx_trigger": True,
                "hf_mode": "readonly_compensation_only",
                "kingdee_operation": "workbench_configured",
                "purchase_order": "PUR_PurchaseOrder",
                "purchase_in_stock": "STK_InStock",
                "supported_target_forms": dict(self._DOCUMENT_FORMS),
                "source_conversion": "direct_save",
                "purchase_in_stock_target": "audit",
                "downstream": "kingdee_status_query_after_task_audit",
                "payable": "kingdee_rules_after_audit_not_verified_by_jev",
                "voucher": "manual_kingdee",
            },
        }

    def _with_message(self, outbox_id: str, message: str) -> dict[str, Any]:
        item = self.store.get(outbox_id) or {}
        item["deduplicated"] = False
        item["message"] = message
        return item

    @staticmethod
    def _validate_request(
        request: dict[str, Any], *, allow_task: bool = False
    ) -> dict[str, Any]:
        required = (
            "request_id",
            "source_system",
            "document_type",
            "form_id",
            "source_document_id",
            "data",
        )
        for field in required:
            if field not in request:
                raise KingdeeRequestError(f"缺少必填字段：{field}。")
        normalized = dict(request)
        for field in required[:-1]:
            if not isinstance(normalized[field], str) or not normalized[field].strip():
                raise KingdeeRequestError(f"字段 {field} 必须是非空字符串。")
            normalized[field] = normalized[field].strip()
        if not isinstance(normalized["data"], dict) or not normalized["data"]:
            raise KingdeeRequestError(
                "data 必须是非空 JSON 对象，并包含完整主表/明细快照。"
            )
        forms = dict(KingdeeService._DOCUMENT_FORMS)
        if allow_task:
            forms.update(KingdeeService._TASK_DOCUMENT_FORMS)
        expected_form = forms.get(normalized["document_type"])
        if expected_form is None:
            raise KingdeeRequestError(
                "当前对象未纳入受控目标系统任务；未知对象或财务单据不在投递范围。"
            )
        if normalized["form_id"] != expected_form:
            raise KingdeeRequestError("document_type 与 form_id 不匹配。")
        # Never allow a Save payload to request its own approval workflow.
        for name, value in normalized["data"].items():
            if name.casefold() in {
                "isautosubmitandaudit",
                "isautosubmit",
                "isautoaudit",
            } and value not in (False, None, "false", "False", "", 0, "0"):
                raise KingdeeRequestError(
                    "data 不允许开启自动提交/审核，请在工作台配置。"
                )
        model = normalized["data"].get("Model")
        if isinstance(model, dict) and any(
            key.casefold() == "fdocumentstatus" and value
            for key, value in model.items()
        ):
            raise KingdeeRequestError("data.Model 不允许直接指定单据审核状态。")
        for field in ("source_document_no", "source_version", "mapping_version"):
            value = normalized.get(field)
            normalized[field] = (
                str(value).strip() if value is not None and str(value).strip() else None
            )
        source_record_id = normalized.get("source_record_id")
        normalized["source_record_id"] = (
            str(source_record_id).strip()
            if source_record_id is not None and str(source_record_id).strip()
            else normalized["source_document_id"]
        )
        workflow_target = str(normalized.get("workflow_target") or "").strip().lower()
        single_reverse = (allow_task and workflow_target in {"unaudit", "withdraw"}
                          and (normalized.get("mutation") or {}).get("operation") == workflow_target)
        if workflow_target and workflow_target not in {"save", "submit", "audit"} and not single_reverse:
            raise KingdeeRequestError("服务端执行策略只能是 save、submit 或 audit。")
        normalized["workflow_target"] = workflow_target or None
        mode = str(normalized.get("dispatch_mode") or "queue").strip().lower()
        if mode not in {"queue", "sync"}:
            raise KingdeeRequestError("dispatch_mode 只能是 queue 或 sync。")
        normalized["dispatch_mode"] = mode
        if normalized.get("push_options") or normalized.get("source_kingdee_fid"):
            raise KingdeeRequestError("JEV 不执行采购下推，请在采购入库分录映射来源信息。")
        normalized["push_options"] = {}
        normalized["source_system"] = normalized["source_system"] or "nx"
        for field in (
            "source_kingdee_fid",
            "source_kingdee_entry_id",
            "source_form_id",
            "target_form_id",
        ):
            value = normalized.get(field)
            normalized[field] = (
                str(value).strip() if value is not None and str(value).strip() else None
            )
        normalized["source_form_id"] = (
            normalized["source_form_id"] or "PUR_PurchaseOrder"
        )
        normalized["target_form_id"] = (
            normalized["target_form_id"] or normalized["form_id"]
        )
        return normalized


def _dedupe_key(request: dict[str, Any]) -> str:
    stable = "|".join(
        str(request.get(field) or "")
        for field in (
            "source_system",
            "document_type",
            "form_id",
            "source_document_id",
            "source_version",
        )
    )
    return "sha256:" + hashlib.sha256(stable.encode("utf-8")).hexdigest()


def _default_db_path() -> str:
    if getattr(sys, "frozen", False):
        return str(runtime_root() / "sqlite.db")
    local_app_data = os.getenv("LOCALAPPDATA", "").strip()
    if local_app_data:
        return str(os.path.join(local_app_data, "jev-workspace", "kingdee.sqlite3"))
    return ":memory:"
