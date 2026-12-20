"""Task-bound target observations, not NX templates or business reconciliation.

No settings, run journal, outbox or source database is written/read by this
service. Reports intentionally omit business payloads and credentials.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.kingdee.document_inspection import (
    DOCUMENT_ENTITIES,
    scan_documents,
)
from jev_workspace.core.integrations.kingdee.inspection import OBJECTS
from jev_workspace.core.persistence import utc_now

MATERIAL_FIELDS = ("FMATERIALID", "FNumber", "FName", "FSpecification",
                   "FBaseUnitId.FNumber", "FMaterialGroup.FNumber", "FUseOrgId.FNumber", "FDocumentStatus")


def scan_target(api, kind, *, group_field_key=None):
    """Read the selected object only; a stable projection is not a transaction."""
    if kind in DOCUMENT_ENTITIES:
        scan = scan_documents(api, kind)
        assembly = scan["assembly"]
        return {"scope": scan["spec"], "header_count": assembly["header_count"],
                "detail_count": assembly["entry_count"], "issues": assembly["issues"],
                "issue_counts": assembly["issue_counts"],
                "two_pass_stable": scan["two_pass_stable"],
                "target_projection_valid": assembly["reconciliation_ready"]}
    if kind == "supplier":
        fields = ["FSupplierId", "FNumber", "FName", "FCreateOrgId.FNumber",
                  "FUseOrgId.FNumber", "FDocumentStatus"]
        def read():
            return api.rows("BD_SUPPLIER", fields, identity="FSupplierId")
        identity, code, name = "FSupplierId", "FNumber", "FName"
        excluded = ["供应商银行、联系人、地点和未列出的子实体；写入规则未经验证"]
    elif kind in {"warehouse", "unit_group", "unit", "department", "customer"}:
        if kind in {"department", "customer"}:
            meta = api.business_info(OBJECTS[kind][0])
            identity = meta["PkFieldName"]
        elif kind == "warehouse":
            identity = "FStockId"
        elif kind == "unit_group":
            identity = "FUNITGROUPID"
        else:
            identity = "FUnitId"
        code, name = "FNumber", "FName"
        fields = [identity, code, name, "FDocumentStatus", "FForbidStatus"]
        if kind in {"department", "customer"}:
            fields += ["FCreateOrgId.FNumber", "FUseOrgId.FNumber"]
        elif kind == "warehouse":
            fields += ["FCreateOrgId.FNumber", "FUseOrgId.FNumber", "FStockProperty"]
        elif kind == "unit_group":
            fields += ["FBaseUnitNumber", "FBaseUnitName", "FRoundType", "FPrecision", "FIsConvertEnable"]
        else:
            fields += ["FUnitGroupId.FNumber", "FRoundType", "FPrecision", "FIsBaseUnit"]
        def read():
            return api.rows(OBJECTS[kind][0], fields, identity=identity)
        excluded = ["仓位/单位换算子实体、未列出字段及真实写入规则；此结果不代表业务对账完成"]
        if kind == "customer":
            heads = [e for e in meta["Entrys"] if e.get("EntityType") == "HeadEntity"]
            if len(heads) != 1 or str(meta.get("Id")).casefold() != OBJECTS[kind][0].casefold():
                raise ValueError("客户对象或主实体与目标不一致。")
            observed = Counter(str(f.get("Key")).casefold() for f in heads[0]["Fields"])
            if any(observed[field.partition(".")[0].casefold()] != 1 for field in fields[1:]):
                raise ValueError("客户主档核查字段缺失或不唯一，请重新核对目标。")
            excluded = ["仅核对客户主档；不含银行、联系人、订货组织、子账户、扩展信息和实际写入规则"]
    elif kind == "material":
        def read():
            return api.rows("BD_MATERIAL", MATERIAL_FIELDS, identity="FMATERIALID")
        identity, code, name = "FMATERIALID", "FNumber", "FName"
        fields = list(MATERIAL_FIELDS)
        excluded = ["物料全部扩展/财务/辅助子实体及未列出的字段", "编码与组织唯一性、引用有效性及全部必填规则"]
    elif kind == "material_group":
        def read():
            return api.group_records("BD_MATERIAL", group_field_key)
        identity, code, name = "FID", "FNUMBER", "FNAME"
        fields = [identity, code, name]
        excluded = ["分组层级完整性与未列出的字段"]
    else:
        raise ValueError("此业务类型尚无受控只读核查器。")
    rows, repeated = read(), read()
    # Group directory order is not a business difference. No first-wins dedupe.
    stable = sorted(rows, key=lambda r: str(r[identity])) == sorted(repeated, key=lambda r: str(r[identity]))
    issues = []
    for row in rows:
        for field in (code, name):
            if row.get(field) is None or not str(row[field]).strip():
                issues.append({"code": "empty_code_or_name", "field": field,
                               "header": str(row[identity])})
    if not stable:
        issues.append({"code": "changed_during_scan"})
    return {"scope": {"form_id": OBJECTS[kind][0], "header_fields": fields, "detail_fields": [],
                      "unscanned_entities": excluded, "scope": "listed_fields_only"},
            "header_count": len(rows), "detail_count": 0, "issues": issues,
            "issue_counts": dict(Counter(i["code"] for i in issues)),
            "two_pass_stable": stable, "target_projection_valid": not issues}


class TaskInspection:
    def __init__(self, configurations, targets):
        self.configurations, self.targets = configurations, targets

    def snapshot(self, task_id):
        value = self.configurations.get(task_id)
        if not value:
            raise ValueError("任务不存在，请刷新任务列表。")
        return deepcopy(value)

    @staticmethod
    def describe(snapshot):
        config = IntegrationConfig.from_dict(snapshot)
        kind = "purchase_in_stock" if config.target_type == "purchase_inbound" else config.target_type
        if config.target_system != "kingdee" or kind not in OBJECTS:
            raise ValueError("当前任务不属于已支持的目标系统只读核查对象。")
        pending = config.target_options.get("pending_confirmations", [])
        if not isinstance(pending, list):
            pending = [str(pending)]
        return {"task_id": config.id, "task_name": config.name, "task_version": config.version,
                "target_type": kind, "target_label": OBJECTS[kind][1], "form_id": OBJECTS[kind][0],
                "target_profile_id": config.target_profile_id, "target_account": config.target_account,
                "source_database": config.source_database, "mapping_count": len(config.mappings),
                "pending_confirmations": deepcopy(pending),
                "source_scope": "来源未读取；未使用候选NX模板替代本任务配置。",
                "comparison_scope": "尚未运行跨系统对账；需确认匹配键、组织/引用、分录键、更新及状态规则。"}

    def run(self, snapshot):
        # Freeze caller-owned dictionaries before network I/O.
        snapshot = deepcopy(snapshot)
        report = {**self.describe(snapshot), "started_at": utc_now(),
                  "source_read": False, "source_written": False, "target_written": False,
                  "dispatch_allowed": False, "cross_system_business_acceptance": False,
                  "comparison_performed": False, "snapshot_guarantee": "two_observations_not_transaction_snapshot"}
        if self.snapshot(report["task_id"]) != snapshot:
            raise ValueError("任务已变化，请关闭核查窗口并重新打开；未发起查询。")
        config = IntegrationConfig.from_dict(snapshot)
        review = config.target_options.get("route_review")
        if (config.status == "disabled" and isinstance(review, dict)
                and review.get("form_id") == "STK_Miscellaneous"):
            raise ValueError("业务路径已暂停或排除，未发起目标查询。")
        if review is not None and (not isinstance(review, dict) or
                review.get("state") in {"paused_by_user", "excluded"} or
                review.get("target_probe_allowed") is False):
            raise ValueError("业务路径已暂停或排除，未发起目标查询。")
        if not config.target_profile_id:
            raise ValueError("任务未绑定目标连接，请先在向导中选择账套并保存。")
        api, token = self.targets.readonly_inspection(config)
        try:
            from jev_workspace.core.integrations.kingdee.group_binding import (
                task_group_field,
            )
            result = scan_target(api, report["target_type"],
                                 group_field_key=task_group_field(config) if config.target_type == "material_group" else None)
        except Exception:  # noqa: BLE001 - server/driver errors can contain business data and credentials
            raise ValueError("目标只读核查失败或数据超限；未返回不完整结果，也未将失败视为空数据。") from None
        try:
            current = self.configurations.get(config.id)
            unchanged = current == snapshot and self.targets.inspection_fingerprint(config) == token
        except Exception:  # noqa: BLE001 - deleted or invalid bindings invalidate late results
            unchanged = False
        result["target_projection_valid"] = result["target_projection_valid"] and unchanged
        status = ("stale" if not unchanged else "issues" if not result["target_projection_valid"]
                  else "empty" if not result["header_count"] else "observed")
        return {**report, **result, "status": status, "task_binding_unchanged": unchanged,
                "finished_at": utc_now()}
