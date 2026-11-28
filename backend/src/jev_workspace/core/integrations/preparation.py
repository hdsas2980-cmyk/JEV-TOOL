"""Single-document, immutable local review preparations. No target write capability."""

from __future__ import annotations

import uuid
from datetime import datetime

from jev_workspace.core.integrations.configuration import (
    IntegrationConfig,
    IntegrationConfigurations,
    _config_id,
    execution_setting,
)
from jev_workspace.core.integrations.targets import TargetProfiles
from jev_workspace.core.kingdee.mapping import fingerprint
from jev_workspace.core.persistence import utc_now


class IntegrationPreparations:
    def __init__(self, store, sources, targets):
        self.store, self.sources, self.targets = store, sources, targets

    def prepare(self, config_id: str, *, expected_hash: str, record_key) -> dict:
        """Reload saved rules and read one complete document; never trust a UI preview payload."""
        if record_key is None or isinstance(record_key, bool) or record_key == "":
            raise ValueError("冻结预检必须指定单张来源记录主键，不接受全库或分页预览结果。")
        name = IntegrationConfigurations.PREFIX + _config_id(config_id)
        stored = execution_setting(name, self.store.setting(name))
        if not stored:
            raise ValueError("请先发布配置，再冻结本单预检。")
        config = IntegrationConfig.from_dict(stored)
        config_snapshot = config.to_dict()
        if fingerprint(config_snapshot) != expected_hash:
            raise ValueError("表单与已保存配置不一致，请先保存或重新载入。")
        if not config.target_profile_id:
            raise ValueError("冻结预检必须绑定独立目标连接，不能使用全局环境账套。")
        target_name = TargetProfiles.PREFIX + config.target_profile_id
        target = self.store.setting(target_name)
        binding = self.targets.binding(config)
        source_name = "source:" + config.source_id
        source = self.store.setting(source_name)
        if not source:
            raise ValueError("来源连接未保存。")

        run_id = "prepared-" + uuid.uuid4().hex
        clock = datetime.now().astimezone()
        # Fixed batch/time variables apply to both filtering and target filling.
        try:
            result = self.sources.integration_preview(
                config, record_key=record_key, document_limit=1, row_limit=2000,
                now=clock, evaluation_id=run_id,
            )
        except Exception:  # noqa: BLE001 - driver errors may contain credentials
            # A database driver can embed connection parameters in its exception.
            raise ValueError("来源读取或预检失败，请检查连接及配置；未冻结也未投递。") from None
        if (result.get("status") != "sample_validated" or result.get("errors")
                or result.get("has_more") or result.get("truncated")
                or len(result.get("documents", [])) != 1
                or result.get("source_document_count") != 1):
            raise ValueError("本单预检未通过：记录不存在、筛选无匹配、字段错误或明细超限；未冻结也未投递。")

        snapshot = {
            "schema_version": 1, "run_id": run_id, "evaluation_time": clock.isoformat(),
            "config": config_snapshot,
            "source_binding": {key: source[key] for key in ("id", "server", "port", "database")},
            "target_binding": {key: target[key] for key in ("id", "system", "base_url", "account_id")},
            "documents": result["documents"], "target_actions": list(config.target_actions),
            "target_operations": result.get("target_operations", []),
            "source_snapshot_guarantee": "bounded_single_read_not_version_locked",
            "target_catalog_revision": "v1-subset",
        }
        summary = {
            "run_id": run_id, "config_id": config.id, "config_version": config.version,
            "config_hash": expected_hash, "snapshot_hash": fingerprint(snapshot),
            "mode": "preparation_only", "status": "prepared_review",
            "started_at": clock.isoformat(), "finished_at": utc_now(),
            "target_written": False, "dispatch_allowed": False,
            "document_count": 1, "source_count": result.get("source_count", 0),
            "matched_count": result.get("matched_count", 0), "source_document_count": 1,
            "read_count": result.get("read_count", 0), "has_more": False, "error_count": 0,
            "target_connection_status": binding["status"],
        }
        self.store.freeze_integration_preparation(snapshot, summary, {
            name: stored, source_name: source, target_name: target,
        })
        return summary
