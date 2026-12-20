"""Task-scoped master comparison and selected delivery: no caller SQL, model, destination, action chain or arbitrary FID."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from jev_workspace import target_catalog

from . import master_batch as batch
from . import org_routing, org_storage
from .configuration import IntegrationConfig
from .kingdee.inspection import delivery_form_scope
from .preview import SourceWindow, SourceWindowError


class PushPage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["preview", "bind", "deliver", "reconcile"] = "preview"
    org_code: str = Field(min_length=1, max_length=32)
    version: int = Field(gt=0)
    after: str | None = Field(default=None, pattern=r"^-?[1-9][0-9]{0,18}$")
    limit: int = Field(default=5, ge=1, le=50)
    date_field: Literal["CreateTime", "LastEditTime"] = "CreateTime"
    date_from: str | None = Field(default=None, max_length=10)
    date_to: str | None = Field(default=None, max_length=10)
    selected: list[Annotated[str, Field(pattern=r"^-?[1-9][0-9]{0,18}$")]] | None = (
        Field(default=None, min_length=1, max_length=50)
    )
    confirm: str | None = Field(default=None, min_length=32, max_length=128)


def _window(page):
    def parse(value):
        if value is None:
            return None
        try:
            day = date.fromisoformat(value)
        except ValueError:
            raise SourceWindowError("请输入有效日期，格式为 YYYY-MM-DD。") from None
        if day.isoformat() != value or day.year < 1753 or day == date.max:
            raise SourceWindowError("日期超出范围，请使用 1753-01-01 至 9999-12-30。")
        return day

    start, end = parse(page.date_from), parse(page.date_to)
    if start and end and start > end:
        raise SourceWindowError("开始日期不能晚于结束日期。")
    if not start and not end:
        return None
    return SourceWindow(page.date_field, start, end)


def _published(service, task_id):
    if service.store.engine != "mssql":
        raise ValueError("批量核对需要 SQL Server 核心库，请先在桌面数据管理完成迁移。")
    raw = service.configurations.get(task_id)
    if not raw or raw["target_type"] not in org_routing.MASTER_TYPES:
        raise ValueError("只支持已发布的主数据任务。")
    config = IntegrationConfig.from_dict(raw)
    if (
        not config.enabled
        or config.status != "enabled"
        or config.execution_mode != "manual"
        or config.source_entities[0].key.casefold() != "recordid"
        or config.target_options.get("trigger_selector") != "record_id"
        or config.target_options.get("push")
        or tuple(config.target_actions) not in batch.WORKFLOWS
        or (
            config.target_type == "material_group" and config.target_actions != ["Save"]
        )
    ):
        raise ValueError(
            "请核对已发布任务：已启用、手动执行、按 RecordID 定位，动作链从保存开始。"
        )
    from jev_workspace.organizations import verify

    verify(service.store, config)
    if not org_routing.check_routes(config):
        raise ValueError("请先在任务第一步选择组织并发布。")
    org_storage.require_projection(service.store)
    return config


def describe(service, task_id):
    config = _published(service, task_id)
    from jev_workspace.organizations import rows

    org_names = {item["code"]: item["name"] for item in rows(service.store)}
    names = {profile["id"]: profile.get("name") for profile in service.targets.list()}
    return {
        "name": config.name,
        "version": config.version,
        "actions": config.target_actions,
        "writeback": bool(config.target_options.get("nx_writeback")),
        "source": config.source_database + "." + config.source_entities[0].name,
        "routes": [
            {
                "org_code": code,
                "organization": org_names.get(code),
                "account_id": route["binding"]["account_id"],
                "profile_id": route["binding"]["profile_id"],
                "name": names.get(route["binding"]["profile_id"]),
            }
            for code, route in org_routing.check_routes(config).items()
        ],
    }


@delivery_form_scope()
def execute(service, task_id, page):
    # One account per short request. Share transports/metadata, never target rows.
    with getattr(service.sources, "execution_scope", nullcontext)():
        return _execute(service, task_id, page)


def _execute(service, task_id, page):
    writing = page.mode in {"bind", "deliver"}
    config = _published(service, task_id)
    if config.version != page.version or writing != bool(page.confirm):
        raise ValueError("发布版本或确认信息已变化，重新核对清单。")
    if page.selected is not None and (
        not writing or len(set(page.selected)) != len(page.selected)
    ):
        raise ValueError("仅绑定或更新时可指定不重复的检查结果。")
    window = _window(page)
    config, route = org_routing.resolve_route(config, page.org_code, service.targets)
    prepared, catalog = target_catalog.prepare_target_configuration(
        service.targets, config, allow_unbound=False
    )
    # For a flat master, the page already has every mapped field and RecordID.
    # Do not make two additional source queries per row during a read-only scan.
    flat = (
        page.mode == "preview"
        and len(prepared.source_entities) == 1
        and not prepared.joins
        and not prepared.detail_entity
        and all(m.scope == "header" for m in prepared.mappings)
    )
    sample = service.sources.integration_preview(
        prepared,
        after_key=page.after,
        source_window=window,
        document_limit=page.limit,
        row_limit=page.limit if flat else 2000,
        operation="save" if flat else None,
        field_catalog=catalog,
    )
    docs = sample.get("documents", [])
    more = sample.get("has_more")
    next_key = (
        str(sample["next_key"]) if more and sample.get("next_key") is not None else None
    )
    if (
        sample.get("status") not in {"empty", "sample_validated"}
        or sample.get("errors")
        or sample.get("truncated")
        or len(docs) > page.limit
        or (more and (not next_key or next_key == page.after))
    ):
        raise ValueError("来源不完整或映射失败，请先在任务中预览并修正。")
    rows = []
    for doc in docs:
        group = config.target_type == "material_group"
        model = doc["data"] if group else doc["data"]["Model"]
        key, number = str(doc["source_key"]), model.get("FNumber")
        if not isinstance(number, str) or not number.strip():
            raise ValueError("来源缺少业务编码，未写入金蝶。")
        row = {"record_id": key, "number": number, "expect": "absent"}
        if group:
            parent = str(model.get("FParentId"))
            row["parent"] = "root" if parent == "0" else "bound:" + parent
        rows.append(row)
    if not rows:
        if writing:
            raise ValueError("清单已变化，请重新预览。")
        return {"status": "empty", "rows": [], "next": next_key, "attempted": 0}
    manifest = {
        "org_code": page.org_code,
        "scope_pin": batch.scope_pin(config, route),
        "stages": [
            {
                "task_id": task_id,
                "kind": config.target_type,
                "version": config.version,
                "rows": rows,
            }
        ],
    }
    checkpoint = Path(service.store.path).resolve().parent / ".initial-push"
    reusable = (
        flat
        and sample.get("source_count") == sample.get("source_document_count")
        and sample.get("source_count") is not None
        and all(
            str(d.get("identity", {}).get("record_id")) == str(d["source_key"])
            for d in docs
        )
    )
    report = batch.run(
        service,
        manifest,
        checkpoint,
        mode="preflight" if page.mode == "preview" else page.mode,
        limit=page.limit,
        confirm=page.confirm,
        published_chain=True,
        selected_ids=page.selected,
        source_window=window,
        inspection=(prepared, catalog),
        page_docs=docs if reusable else None,
    )
    for line in report["rows"]:
        row = rows[line["row"] - 1]
        line.update(record_id=row["record_id"], number=row["number"])
    # Browsing does not imply verification. A write must be checked before moving on.
    report["next"] = next_key if not writing else None
    report["has_more"] = bool(more)
    return report
