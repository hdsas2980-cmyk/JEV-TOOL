"""Saved-task, two-sided full-page observations. Never a dispatch authorizer.

Business confirmation is deliberately not a UI checkbox here. Every match is an
unconfirmed observation, and all source expressions/filters remain those saved
in the task. NX candidate templates and writes are not available to this service.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from uuid import uuid4

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.document_reconciliation import (
    assemble_documents,
    reconcile_documents,
)
from jev_workspace.core.integrations.expression import format_expression
from jev_workspace.core.integrations.preview import (
    build_read_plan,
    preview_page,
    validate_target,
)
from jev_workspace.core.integrations.reconciliation import reconcile
from jev_workspace.core.integrations.reconciliation_projection import (
    ReconciliationSelection,
    normalized_kind,
    project_source,
    target_projection_spec,
)
from jev_workspace.core.kingdee.mapping import fingerprint, stable_json
from jev_workspace.core.persistence import utc_now


def _read(operation, message):
    try:
        return operation()
    except Exception:  # noqa: BLE001 - SQL/HTTP diagnostics can contain credentials and business data
        raise ValueError(message) from None


def scan_source(config, selection, reader, source, metadata, *, now, run_id,
                max_documents=100000, max_rows=1000000, row_limit=2000, unit_snapshot=None, field_catalog=None):
    """Consume all pages, including pages with no locally matching records."""
    if type(max_documents) is not int or not 1 <= max_documents <= 100000:
        raise ValueError("来源单据上限必须为1到100000。")
    if type(max_rows) is not int or not 1 <= max_rows <= 1000000:
        raise ValueError("来源原始行上限必须为1到1000000。")
    documents, raw_hashes, seen_keys, seen_cursors = [], [], set(), set()
    cursor = None
    total_rows = total_documents = matched_rows = pages = output_bytes = 0
    while True:
        plan = build_read_plan(config, metadata, after_key=cursor, row_limit=row_limit)
        rows = _read(lambda plan=plan: reader.integration_sample(source, plan), "来源分页查询失败；不能返回部分对账结果。")
        pages += 1
        if len(stable_json(rows).encode("utf-8")) > 16 * 1024 * 1024:
            raise ValueError("来源单页数据过大，停止对账；没有返回截断结果。")
        raw_hashes.append(fingerprint(rows))
        page = preview_page(config, plan, rows, document_limit=100, now=now, evaluation_id=run_id, preserve_decimals=True, unit_snapshot=unit_snapshot, field_catalog=field_catalog)
        if page["status"] not in {"sample_validated", "empty"} or page["truncated"] or page["errors"]:
            raise ValueError(f"来源第{pages}页未通过完整单据/表达式校验；请使用任务预览定位，不能做全量对账。")
        total_rows += page["source_count"]
        total_documents += page["source_document_count"]
        matched_rows += page["matched_count"]
        if total_rows > max_rows or total_documents > max_documents:
            raise ValueError("来源全量范围超过读取上限，未返回不完整对账数据。")
        output_bytes += len(stable_json(page["documents"]).encode("utf-8"))
        if output_bytes > 64 * 1024 * 1024:
            raise ValueError("来源投影超过内存预算，未返回不完整对账数据。")
        for document in page["documents"]:
            key = document["source_key"]
            if key in seen_keys:
                raise ValueError("来源单据跨页重复，禁止去重后声称全量完成。")
            seen_keys.add(key)
            documents.append(project_source(document, selection))
        if not page["has_more"]:
            break
        next_key = page["next_key"]
        signature = fingerprint({"cursor": next_key})
        if next_key is None or signature in seen_cursors or page["source_document_count"] < 1:
            raise ValueError("来源分页游标没有推进，停止对账。")
        seen_cursors.add(signature)
        cursor = next_key
    return {"rows": documents, "raw_hashes": raw_hashes, "pages": pages,
            "consumed_rows": total_rows, "consumed_documents": total_documents,
            "matched_rows": matched_rows, "source_fields": list(plan.fields)}


def scan_target_projection(api, kind, spec, *, max_rows=100000):
    if type(max_rows) is not int or not 1 <= max_rows <= 1000000:
        raise ValueError("目标读取上限必须为1到1000000。")
    identity, entry = spec["identity"], spec["entry_identity"]
    header_fields = list(dict.fromkeys([identity, *spec["header"].values()]))
    if kind == "material_group":
        headers = sorted(_read(lambda: api.group_records(spec["form_id"], spec["group_field_key"]), "目标系统分组读取失败，不能当作空结果。"),
                         key=lambda row: str(row[identity]))
        if len(headers) > max_rows:
            raise ValueError("目标分组超过全量读取上限。")
        resolved = []
        for row in headers:
            keys = {str(key).casefold(): key for key in row}
            if len(keys) != len(row):
                raise ValueError("目标分组响应存在大小写冲突字段，不能猜测值。")
            item = dict(row)
            for query in spec["header"].values():
                actual = keys.get(query.casefold())
                if actual is None:
                    raise ValueError("目标分组响应未返回选定字段，不能以本地字段清单补值。")
                item[query] = row[actual]
            resolved.append(item)
        headers = resolved
    else:
        headers = _read(lambda: api.rows(spec["form_id"], header_fields, identity=identity, max_rows=max_rows),
                        "目标系统表头查询失败或超限，不能返回部分对账结果。")
    lines, issues = [], []
    assembled = headers
    if entry:
        detail_fields = list(dict.fromkeys([identity, entry, *spec["detail"].values()]))
        lines = _read(lambda: api.rows(spec["form_id"], detail_fields, identity=(identity, entry),
                                      nullable_identity=(entry,), max_rows=max_rows),
                      "目标系统主要分录查询失败或超限，不能返回部分对账结果。")
        assembly = assemble_documents(headers, lines, header_key=identity, detail_parent_key=identity,
            detail_key=entry, empty_detail_values=(None, 0, "0"), payload_fields=tuple(spec["detail"].values()))
        # No whole-dataset result can silently exclude orphan/duplicate/invalid
        # storage identities. Ordinary missing comparison keys are reported by
        # the comparison engine instead of being treated as no data.
        if assembly["issues"]:
            raise ValueError("目标主要分录完整性检查未通过；请先用只读核查查看问题，不能省略异常单据后对账。")
        assembled = assembly["documents"]
        issues = assembly["issues"]
    projected = []
    for header in assembled:
        if any(query not in header for query in spec["header"].values()):
            raise ValueError("目标响应缺少选定字段，不能当作空值比较。")
        item = {path: header[query] for path, query in spec["header"].items()}
        item["_target_identity"] = str(header[identity])
        if entry:
            item["lines"] = [{path: row[query] for path, query in spec["detail"].items()}
                             for row in header["lines"]]
        projected.append(item)
    return {"rows": projected, "raw_hash": fingerprint({"headers": headers, "lines": lines}),
            "header_count": len(headers), "detail_count": len(lines), "issues": issues}


class TaskReconciliation:
    def __init__(self, service):
        self.service = service

    def snapshot(self, task_id):
        value = self.service.configurations.get(task_id)
        if not value:
            raise ValueError("任务已不存在，请刷新任务列表。")
        return deepcopy(value)

    def run(self, snapshot, selection: ReconciliationSelection):
        snapshot = deepcopy(snapshot)
        config = IntegrationConfig.from_dict(snapshot)
        validate_target(config, check_defaults=False)  # structural checks before the live read
        selection.validate(config)
        if any(not entity.key for entity in config.source_entities):
            raise ValueError("来源实体尚未配置唯一键；请在任务向导的数据来源步骤选择真实唯一键并保存。")
        kind = normalized_kind(config)
        if self.snapshot(config.id) != snapshot:
            raise ValueError("保存任务已变化，请重新打开对账窗口。")
        if not config.target_profile_id:
            raise ValueError("请先绑定并保存目标账套。")
        started, clock, run_id = utc_now(), datetime.now().astimezone(), "observe-" + uuid4().hex
        api, target_token = self.service.targets.readonly_inspection(config)
        from jev_workspace.target_catalog import read_bound_target_catalog
        field_catalog, metadata = _read(
            lambda: read_bound_target_catalog(api, config.to_dict(), target_token),
            "读取目标元数据失败或目标绑定不一致；未开始来源全量扫描。")
        from jev_workspace.core.integrations.business_parameters import (
            apply_business_parameters,
        )
        config = apply_business_parameters(config, field_catalog=field_catalog)
        validate_target(config, field_catalog=field_catalog)
        spec = target_projection_spec(config, selection, metadata)
        sources = self.service.sources
        source = deepcopy(sources._source(config.source_id))
        if source["database"].casefold() != config.source_database.casefold():
            raise ValueError("来源连接与保存任务库不一致，禁止跨库对账。")
        source_token = fingerprint(source)
        reader = sources.reader

        def read_metadata():
            return _read(lambda: {e.alias or e.name: reader.columns(source, e.schema, e.name)
                                 for e in config.source_entities}, "来源元数据读取失败，无法确认对账范围。")

        from jev_workspace.core.integrations.kingdee.unit_resolution import (
            load_unit_snapshot,
        )
        units = load_unit_snapshot(config, api)
        source_metadata = read_metadata()
        first_source = scan_source(config, selection, reader, source, source_metadata, now=clock, run_id=run_id, unit_snapshot=units, field_catalog=field_catalog)
        first_target = scan_target_projection(api, kind, spec)
        second_target = scan_target_projection(api, kind, spec)
        latest_units = load_unit_snapshot(config, api)
        if (units.digest if units else None) != (latest_units.digest if latest_units else None):
            raise ValueError("目标物料/单位目录在对账期间变化，本次结果失效。")
        second_source = scan_source(config, selection, reader, source, source_metadata, now=clock, run_id=run_id, unit_snapshot=units, field_catalog=field_catalog)
        if (first_source != second_source or first_target != second_target
                or source_metadata != read_metadata()):
            raise ValueError("两侧读取期间数据或来源元数据发生变化，结果失效；双读也不构成事务快照。")
        if metadata != _read(lambda: api.business_info(spec["form_id"]),
                                                          "无法复核目标元数据，本次对账失效。"):
            raise ValueError("目标元数据在读取期间变化，本次对账失效。")
        try:
            unchanged = (self.service.configurations.get(config.id) == snapshot
                         and source_token == fingerprint(sources._source(config.source_id))
                         and target_token == self.service.targets.inspection_fingerprint(config))
        except Exception:  # noqa: BLE001 - invalid/deleted bindings invalidate the observation
            unchanged = False
        if not unchanged:
            raise ValueError("任务、来源或目标连接在读取期间改变，本次对账失效。")
        source_rows, target_rows = first_source["rows"], first_target["rows"]
        options = {"keys": selection.keys, "fields": selection.compare_fields(config),
                   "source_complete": True, "target_complete": True, "confirmed": False}
        if selection.detail_fields:
            result = reconcile_documents(source_rows, target_rows, **options,
                detail_keys=selection.detail_keys, detail_fields=selection.compare_fields(config, detail=True))
        else:
            result = reconcile(source_rows, target_rows, **options)
        # Expose stable storage identities alongside the explicit business key;
        # duplicate business keys retain all IDs instead of choosing the first.
        for side, rows in (("source", source_rows), ("target", target_rows)):
            index = {}
            for row in rows:
                key = tuple(row.get(k) for k in selection.keys)
                if all(isinstance(v, str) and v.strip() for v in key):
                    index.setdefault(key, []).append(row["_" + side + "_identity"])
            for item in result["rows"]:
                if "key" in item:
                    item[side + "_ids"] = index.get(tuple(item["key"]), [])
                elif item.get("side") == side and "row" in item:
                    row = rows[item["row"]]
                    item[side + "_ids"] = [row["_" + side + "_identity"]]
                    item["invalid_key_values"] = [row.get(k) for k in selection.keys]
        selected = set(selection.fields + selection.detail_fields)
        omitted = [m.target for m in config.mappings if m.target not in selected]
        return {**result, "status": "observed_unconfirmed", "task_id": config.id, "task_name": config.name,
                "task_version": config.version, "config_hash": fingerprint(snapshot), "run_id": run_id,
                "target_account": config.target_account, "target_profile_id": config.target_profile_id,
                "started_at": started, "finished_at": utc_now(), "source_written": False,
                "comparison_performed": True, "cross_system_business_acceptance": False,
                "two_pass_stable": True, "snapshot_guarantee": "two_observations_not_transaction_snapshot",
                "selection": {"header_fields": list(selection.fields), "keys": list(selection.keys),
                              "detail_fields": list(selection.detail_fields), "detail_keys": list(selection.detail_keys)},
                "scope": {"source_database": config.source_database,
                          "source_entities": [e.to_dict() for e in config.source_entities],
                          "source_filter_count": len(config.filters),
                          "source_filters": [format_expression(node) for node in config.filters],
                          "source_joins": [join.to_dict() for join in config.joins],
                          "source_fields": first_source["source_fields"],
                          "source_consumed_rows": first_source["consumed_rows"],
                          "source_consumed_documents": first_source["consumed_documents"],
                          "source_matched_rows": first_source["matched_rows"], "source_pages": first_source["pages"],
                          "target_spec": spec, "target_detail_count": first_target["detail_count"],
                          "omitted_mappings": omitted,
                          "target_scope": "all_current_account_visible_rows_not_source_filter_scope"},
                "warnings": ["观察用匹配键未被业务确认，不是旧新编码对照，也不代表可新增或更新。",
                             "目标独有记录可能在来源筛选范围外，绝不据此删除或禁用。",
                             "仅比较明确选择的字段；未选择字段、未配置字段和其他子实体不在一致结论内。",
                             "当前时间和执行批次在本次双读内固定；双读一致不是事务快照。"]}
