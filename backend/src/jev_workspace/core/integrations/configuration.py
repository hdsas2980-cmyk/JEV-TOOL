"""Generic configuration model for the desktop integration workbench.

The model deliberately knows nothing about Kingdee or SQL syntax.  Sources are
entities (tables, views, or future adapters), targets are adapter-owned, and
the persisted representation is JSON-compatible so the repository can later be
backed by SQLite, JSON, YAML, or another configuration store.
"""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, ClassVar, Protocol
from uuid import uuid4

from jev_workspace.core.integrations.scheduling import parse_schedule
from jev_workspace.core.integrations.task_draft import normalize_task_draft

_IDENTIFIER = re.compile(r"[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff $-]{0,127}")
_CONFIG_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_SOURCE_KINDS = {"table", "view", "query_source", "api_source"}
_JOIN_TYPES = {"INNER", "LEFT", "RIGHT"}
_EXECUTION_MODES = {"manual", "schedule"}
_STATUSES = {"draft", "saved", "validated", "enabled", "disabled"}

def _identifier(value: str, label: str) -> str:
    value = str(value or "").strip()
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{label}必须是独立标识符。")
    return value


def _config_id(value: str, label: str = "配置 ID") -> str:
    value = str(value or "").strip()
    if not _CONFIG_ID.fullmatch(value):
        raise ValueError(f"{label}必须是 1~64 位字母、数字、下划线或短横线。")
    return value


@dataclass(frozen=True)
class SourceEntity:
    """A selectable source object; a view is not treated as a table."""

    kind: str
    schema: str
    name: str
    alias: str = ""
    key: str = ""
    version_column: str = ""

    def __post_init__(self) -> None:
        if self.kind not in _SOURCE_KINDS:
            raise ValueError("来源实体类型仅支持 table/view/query_source/api_source。")
        if self.kind in {"table", "view"}:
            _identifier(self.schema, "来源 schema")
            _identifier(self.name, "来源实体")
            if self.key:
                _identifier(self.key, "来源唯一键")
            if self.version_column:
                _identifier(self.version_column, "来源变更检测字段")
        if self.alias:
            _identifier(self.alias, "来源实体别名")

    def to_dict(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "schema": self.schema,
            "name": self.name,
            "alias": self.alias,
            "key": self.key,
            "version_column": self.version_column,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> SourceEntity:
        return cls(
            kind=str(value.get("kind", "table")),
            schema=str(value.get("schema", "dbo")),
            name=str(value.get("name", value.get("table", ""))),
            alias=str(value.get("alias", "")),
            key=str(value.get("key", "")),
            version_column=str(value.get("version_column", "")),
        )


@dataclass(frozen=True)
class SourceJoin:
    left_entity: str
    left_field: str
    join_type: str
    right_entity: str
    right_field: str

    def __post_init__(self) -> None:
        if self.join_type.upper() not in _JOIN_TYPES:
            raise ValueError("来源关联方式仅支持 INNER、LEFT、RIGHT。")
        for label, value in (
            ("左实体", self.left_entity), ("左字段", self.left_field),
            ("右实体", self.right_entity), ("右字段", self.right_field),
        ):
            _identifier(value, label)

    def to_dict(self) -> dict[str, str]:
        return {
            "left_entity": self.left_entity,
            "left_field": self.left_field,
            "join_type": self.join_type.upper(),
            "right_entity": self.right_entity,
            "right_field": self.right_field,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> SourceJoin:
        return cls(
            left_entity=str(value.get("left_entity", "")),
            left_field=str(value.get("left_field", "")),
            join_type=str(value.get("join_type", "INNER")),
            right_entity=str(value.get("right_entity", "")),
            right_field=str(value.get("right_field", "")),
        )


@dataclass(frozen=True)
class ExpressionNode:
    """A JSON-compatible expression node shared by filters and mappings."""

    kind: str
    value: Any = None
    args: tuple[ExpressionNode, ...] = ()

    KINDS: ClassVar[frozenset[str]] = frozenset({
        "field", "constant", "variable", "target_parameter", "function", "comparison", "logical", "conditional",
    })

    def __post_init__(self) -> None:
        if self.kind not in self.KINDS:
            raise ValueError("表达式节点类型不在内置范围内。")
        if self.kind == "function" and not str(self.value or "").strip():
            raise ValueError("函数表达式必须指定函数名。")
        if self.kind == "field" and not str(self.value or "").strip():
            raise ValueError("字段表达式必须指定字段路径。")
        if self.kind == "variable" and not str(self.value or "").strip():
            raise ValueError("变量表达式必须指定变量名。")
        if self.kind == "target_parameter" and not str(self.value or "").strip():
            raise ValueError("目标参数引用必须指定稳定参数身份。")
        if any(not isinstance(item, ExpressionNode) for item in self.args):
            raise ValueError("表达式参数必须是表达式节点。")

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"kind": self.kind}
        if self.value is not None:
            result["value"] = self.value
        if self.args:
            result["args"] = [item.to_dict() for item in self.args]
        return result

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> ExpressionNode:
        operator = value.get("value")
        if value.get("kind") == "comparison":
            operator = {"=": "eq", "<>": "ne", ">": "gt", "<": "lt", ">=": "ge", "<=": "le",
                        "包含": "contains", "不包含": "not_contains"}.get(operator, operator)
        return cls(
            kind=str(value.get("kind", "constant")),
            value=operator,
            args=tuple(cls.from_dict(item) for item in value.get("args", [])),
        )


@dataclass(frozen=True)
class FieldMapping:
    target: str
    expression: ExpressionNode
    target_type: str = "text"
    required: bool = True
    scope: str = "header"
    # When selected, the target adapter/Kingdee Save contract is responsible
    # for supplying the value. Keep the expression for reversible editing,
    # but never evaluate or emit it while this flag is active.
    use_target_default: bool = False
    # Preserve an empty editor placeholder while it is not evaluated. It must
    # become invalid again if target-default delegation is turned off.
    _inactive_expression: dict | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self._inactive_expression is not None and not self.use_target_default:
            raise ValueError("取消目标默认值后必须填写来源表达式。")
        _identifier(self.target.replace("[]", "").replace(".", "_"), "目标字段")
        if self.scope not in {"header", "detail"}:
            raise ValueError("字段填充范围仅支持 header/detail。")
        if self.target_type not in {"text", "decimal", "integer", "date", "datetime", "boolean"}:
            raise ValueError("目标类型不在受控范围内。")

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "expression": deepcopy(self._inactive_expression) if self._inactive_expression is not None else self.expression.to_dict(),
            "target_type": self.target_type,
            "required": self.required,
            "scope": self.scope,
            "use_target_default": self.use_target_default,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> FieldMapping:
        raw = value.get("expression", {})
        dormant = (bool(value.get("use_target_default", False)) and isinstance(raw, dict)
                   and raw.get("kind") == "field" and not str(raw.get("value") or "").strip()
                   and not raw.get("args"))
        return cls(
            target=str(value.get("target", "")),
            expression=ExpressionNode("constant") if dormant else ExpressionNode.from_dict(raw),
            _inactive_expression=deepcopy(raw) if dormant else None,
            target_type=str(value.get("target_type", "text")),
            required=bool(value.get("required", True)),
            scope=str(value.get("scope", "header")),
            use_target_default=bool(value.get("use_target_default", False)),
        )


@dataclass
class IntegrationConfig:
    id: str
    name: str
    target_system: str
    target_type: str
    source_id: str
    source_database: str
    target_account: str
    execution_mode: str = "manual"
    schedule: str = ""
    enabled: bool = False
    status: str = "draft"
    source_entities: list[SourceEntity] = field(default_factory=list)
    joins: list[SourceJoin] = field(default_factory=list)
    filters: list[ExpressionNode] = field(default_factory=list)
    mappings: list[FieldMapping] = field(default_factory=list)
    target_actions: list[str] = field(default_factory=lambda: ["Save"])
    # Adapter-owned operation parameters.  Values are JSON-compatible; the
    # selected adapter validates their shape before a preview or dispatch.
    target_options: dict[str, Any] = field(default_factory=dict)
    version: int = 1
    remark: str = ""
    detail_entity: str = ""
    target_profile_id: str = ""

    def validate(self) -> IntegrationConfig:
        _config_id(self.id)
        if type(self.version) is not int or self.version < 1:
            raise ValueError("配置版本必须是正整数。")
        if not self.name.strip():
            raise ValueError("配置名称不能为空。")
        if not self.target_system.strip() or not self.target_type.strip():
            raise ValueError("必须选择目标系统和目标业务类型。")
        _config_id(self.source_id, "来源 ID")
        _identifier(self.source_database, "来源库或命名空间")
        if not self.target_account.strip():
            raise ValueError("必须选择目标账套或目标环境。")
        if not isinstance(self.target_options, dict):
            raise ValueError("目标动作参数必须是结构化对象。")  # noqa: TRY004 - UI surfaces all config errors uniformly
        if "org_routes" in self.target_options:
            from .org_routing import check_routes
            check_routes(self)
        if "nx_writeback" in self.target_options:
            from .nx_writeback import validate as validate_nx_writeback
            validate_nx_writeback(self)
        route_review = self.target_options.get("route_review")
        options = self.target_options.get("action_options", {})
        if not isinstance(options, dict) or type(options.get("verify_base_data", False)) is not bool:
            raise ValueError("第一步“校验基础资料”必须是布尔值。")
        if type(options.get("ignore_negative_stock", False)) is not bool:
            raise ValueError("第一步“忽略负库存”必须是布尔值。")
        if type(options.get("delete_missing_entries", False)) is not bool:
            raise ValueError("第一步“删除未传入的分录”必须是布尔值。")
        if self.target_type in {"stock_gain", "stock_loss"} and options.get("stock_fid_column", "kdCode") not in ("kdCode", "kdCode2"):
            raise ValueError("盘点单目标内码列必须选择 kdCode 或 kdCode2。")
        yp_review = self.target_options.get("yp_review")
        if (
            "source_business_field" in self.target_options
            or isinstance(route_review, dict) and "business_key" in route_review
            or isinstance(yp_review, dict) and "business_key" in yp_review
        ):
            raise ValueError(
                "业务编号字段只允许 target_options.business_parameters.source.business_field。"
            )
        if "shared_context" in self.target_options:
            from jev_workspace.core.integrations.shared_context import (
                normalise_shared_context,
            )
            self.target_options["shared_context"] = normalise_shared_context(self.target_options["shared_context"])
        if self.target_profile_id:
            _config_id(self.target_profile_id, "目标连接 ID")
        if self.execution_mode not in _EXECUTION_MODES:
            raise ValueError("执行方式仅支持 manual 或 schedule。")
        if self.execution_mode == "schedule" and not self.schedule.strip():
            raise ValueError("定时执行必须配置定时规则。")
        if self.execution_mode == "schedule":
            parse_schedule(self.schedule)
        if self.status not in _STATUSES:
            raise ValueError("配置状态不在受控范围内。")
        if not self.source_entities:
            raise ValueError("至少配置一个来源实体。")
        if len({entity.alias or entity.name for entity in self.source_entities}) != len(self.source_entities):
            raise ValueError("来源实体别名不能重复。")
        aliases = {entity.alias or entity.name for entity in self.source_entities}
        if self.detail_entity and self.detail_entity not in aliases:
            raise ValueError("报文明细实体必须来自当前配置的来源实体。")
        for join in self.joins:
            if join.left_entity not in aliases or join.right_entity not in aliases:
                raise ValueError("关联中的来源实体必须来自当前配置。")
        if self.enabled and self.status != "enabled":
            raise ValueError("启用配置必须使用 enabled 状态。")
        if self.status == "enabled" and not self.mappings:
            raise ValueError("没有字段填充规则的配置不能启用。")
        return self

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {
            "id": self.id, "name": self.name, "target_system": self.target_system,
            "target_type": self.target_type, "source_id": self.source_id,
            "source_database": self.source_database, "target_account": self.target_account,
            "execution_mode": self.execution_mode, "schedule": self.schedule,
            "enabled": self.enabled, "status": self.status,
            "source_entities": [item.to_dict() for item in self.source_entities],
            "joins": [item.to_dict() for item in self.joins],
            "filters": [item.to_dict() for item in self.filters],
            "mappings": [item.to_dict() for item in self.mappings],
            "target_actions": list(self.target_actions), "target_options": self.target_options,
            "version": self.version,
            "remark": self.remark,
            "detail_entity": self.detail_entity,
            "target_profile_id": self.target_profile_id,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> IntegrationConfig:
        if (value.get("editor_state") or {}).get("filter_dirty"):
            raise ValueError("草稿筛选表达式尚未解析完成，请修正并检查后再发布或执行。")
        config = cls(
            id=str(value.get("id", "")), name=str(value.get("name", "")),
            target_system=str(value.get("target_system", "")), target_type=str(value.get("target_type", "")),
            source_id=str(value.get("source_id", "")), source_database=str(value.get("source_database", "")),
            target_account=str(value.get("target_account", "")),
            execution_mode=str(value.get("execution_mode", "manual")),
            schedule=str(value.get("schedule", "")), enabled=bool(value.get("enabled", False)),
            status=str(value.get("status", "draft")),
            source_entities=[SourceEntity.from_dict(item) for item in value.get("source_entities", [])],
            joins=[SourceJoin.from_dict(item) for item in value.get("joins", [])],
            filters=[ExpressionNode.from_dict(item) for item in value.get("filters", [])],
            mappings=[FieldMapping.from_dict(item) for item in value.get("mappings", [])],
            target_actions=[action.strip() for item in value.get("target_actions", ["Save"])
                            for action in str(item).split("→")],
            target_options=dict(value.get("target_options", {})),
            version=int(value.get("version", 1)), remark=str(value.get("remark", "")),
            detail_entity=str(value.get("detail_entity", "")),
            target_profile_id=str(value.get("target_profile_id", "")),
        )
        return config.validate()


def require_legacy_migration(value: dict) -> None:
    """Old offline rewrite scripts cannot bypass managed task publication."""
    if "_release" in value or "revision" in value or "published_version" in value:
        raise ValueError("任务已采用发布控制，旧离线迁移不可直接改写；请通过草稿与发布接口调整。")


def execution_setting(name: str, value: dict | None) -> dict | None:
    """Draft revisions must not invalidate pinned published executions/plans."""
    if value is not None and name.startswith("integration-config:"):
        if not value.get("_release", {}).get("published", True):
            return None
        return {key: item for key, item in value.items() if key != "_release"}
    return value


class ConfigurationRepository(Protocol):
    def list(self) -> list[dict[str, Any]]: ...
    def get(self, config_id: str) -> dict[str, Any] | None: ...
    def save(self, config: dict[str, Any]) -> dict[str, Any]: ...
    def delete(self, config_id: str) -> None: ...


class IntegrationConfigurations:
    """Repository adapter over the existing settings store.

    The UI and domain model use this small interface, so replacing the backing
    settings store with a dedicated SQLite table or JSON/YAML repository does
    not change configuration semantics.
    """

    PREFIX = "integration-config:"

    def __init__(self, store: Any) -> None:
        self.store = store

    def list(self) -> list[dict[str, Any]]:
        return [IntegrationConfig.from_dict(item).to_dict() for item in self._ordered_values()
                if item.get("_release", {}).get("published", True)]

    def list_available(self) -> list[dict[str, Any]]:
        """List tasks that are not explicitly paused or excluded by business decision."""
        return [item for item in self.list() if item.get("status") != "suspended"]

    def get(self, config_id: str) -> dict[str, Any] | None:
        item = self.store.setting(self.PREFIX + _config_id(config_id))
        return (IntegrationConfig.from_dict(item).to_dict()
                if item and item.get("_release", {}).get("published", True) else None)

    def save(self, config: dict[str, Any]) -> dict[str, Any]:
        normalized = IntegrationConfig.from_dict(config).to_dict()
        name = self.PREFIX + normalized["id"]
        previous = self.store.setting(name)
        if previous is not None and "_release" in previous:
            raise ValueError("任务已采用发布控制，请使用保存草稿和发布接口，禁止直接覆盖运行配置。")
        if previous is not None:
            previous_normalized = IntegrationConfig.from_dict(previous).to_dict()
            if normalized["version"] != previous_normalized["version"]:
                raise ValueError("配置版本已更新，请重新载入后再保存，禁止覆盖较新版本。")
            normalized["version"] += int(normalized != previous_normalized)
        else:
            normalized["version"] = 1
        self.store.compare_and_put_setting(name, previous, normalized)
        return normalized

    def delete(self, config_id: str, *, expected_version: int | None = None,
               expected_revision: int | None = None) -> None:
        name = self.PREFIX + _config_id(config_id)
        previous = self.store.setting(name)
        if previous is None:
            raise ValueError("任务已被删除，请刷新任务列表。")
        if expected_version is not None and previous.get("version", 1) != expected_version:
            raise ValueError("配置版本已改变，请刷新后重新确认删除。")
        self._check_revision(previous, expected_revision)
        self.store.archive_and_delete_setting(
            name, previous, f"integration-deleted-config:{config_id}:{uuid4().hex}"
        )


    @staticmethod
    def _content(value: dict) -> dict:
        """Compare configuration, not release counters or operational state."""
        result = normalize_task_draft(value)
        editor = result.pop("editor_state", {})
        if editor.get("filter_dirty"):
            result["editor_state"] = {"filter_text": editor.get("filter_text", ""), "filter_dirty": True}
        for key in ("version", "enabled", "status"):
            result.pop(key)
        # A metadata read timestamp is not a new execution contract. Keep all
        # fields/bindings/confirmations so their substantive changes still count.
        review = result.get("target_options", {}).get("target_metadata_review")
        if isinstance(review, dict):
            review = dict(review)
            review.pop("checked_at", None)
            result["target_options"]["target_metadata_review"] = review
        return result

    @staticmethod
    def _revision(value: dict) -> int:
        return value.get("_release", {}).get("revision", value["version"])

    @classmethod
    def _check_revision(cls, value: dict, expected_revision: int | None) -> None:
        # Legacy clients get one safe transition guarded by the old version.
        # Once migrated, missing revision must fail closed (no lost updates).
        if (expected_revision is None and "_release" in value
                or expected_revision is not None and (
                    type(expected_revision) is not int or expected_revision != cls._revision(value))):
            raise ValueError("任务修订已改变或缺少修订号，请重新载入后操作；草稿不能覆盖较新修改。")

    @classmethod
    def _draft_view(cls, value: dict) -> dict:
        release = value.get("_release", {})
        published = release.get("published", True)
        draft = deepcopy(release.get("draft") or IntegrationConfig.from_dict(value).to_dict())
        if not release.get("draft") and "editor_state" in release:
            # A clean published task need not store a second full configuration.
            # UI progress is durable even when its identical draft is omitted.
            draft["editor_state"] = deepcopy(release["editor_state"])
        draft.update(version=value["version"], enabled=bool(value.get("enabled")) if published else False,
                     status=value.get("status", "saved") if published else "saved",
                     revision=cls._revision(value), published_version=value["version"] if published else None,
                     has_unpublished_changes=not published or cls._content(draft) != cls._content(value),
                     published_at=release.get("published_at"), created_at=release.get("created_at"),
                     created_at_source=release.get("created_at_source"),
                     modified_at=cls._last_modified(value))
        return draft

    def get_draft(self, config_id: str) -> dict | None:
        value = self.store.setting(self.PREFIX + _config_id(config_id))
        return self._draft_view(value) if value else None

    @staticmethod
    def _last_modified(value: dict) -> str | None:
        release = value.get("_release", {})
        # A legacy publication is a known update; creation dates do not rank tasks.
        for raw in (release.get("modified_at"), release.get("published_at")):
            try:
                if datetime.fromisoformat(raw).utcoffset() is not None:
                    return raw
            except (TypeError, ValueError, OverflowError):
                continue
        return None

    def _ordered_values(self) -> list[dict]:
        def timestamp(value):
            raw = self._last_modified(value)
            return datetime.fromisoformat(raw).astimezone(UTC) if raw else datetime.min.replace(tzinfo=UTC)
        values = sorted(self.store.settings(self.PREFIX), key=lambda value: value["id"])
        return sorted(values, key=timestamp, reverse=True)

    def list_drafts(self) -> list[dict]:
        return [self._draft_view(value) for value in self._ordered_values()]

    def save_draft(self, config: dict, *, create: bool = False) -> dict:
        normalized = normalize_task_draft(config)
        name = self.PREFIX + normalized["id"]
        previous = self.store.setting(name)
        if create:
            if previous is not None:
                raise ValueError("任务ID已存在，请重新载入或使用新的任务ID。")
            normalized["version"] = 1
            value = deepcopy(normalized)
            now = datetime.now(UTC).isoformat(timespec="microseconds")
            value["_release"] = {"schema": 1, "published": False, "revision": 1,
                                 "draft": normalized, "published_at": None,
                                 "created_at": now, "modified_at": now, "created_at_source": "created"}
        else:
            if previous is None:
                raise ValueError("任务不存在或已删除，请显式新建任务。")
            if normalized["version"] != previous["version"]:
                raise ValueError("发布版本已改变，请重新载入后保存草稿。")
            self._check_revision(previous, config.get("revision"))
            old = self._draft_view(previous)
            content_changed = self._content(normalized) != self._content(old)
            if not content_changed and normalized.get("editor_state") == old.get("editor_state"):
                return old
            value = deepcopy(previous)
            value["_release"] = dict(previous.get("_release", {}), schema=1,
                published=previous.get("_release", {}).get("published", True),
                revision=self._revision(previous) + 1, draft=normalized)
            if content_changed:
                value["_release"]["modified_at"] = datetime.now(UTC).isoformat(timespec="microseconds")
            # A legacy task has no reliable historical creation date. Backfill
            # only on its first actual successful edit (never reads/no-op saves
            # or a client-provided timestamp), in the same atomic draft write.
            raw_created = previous.get("_release", {}).get("created_at")
            try:
                reliable_created = bool(datetime.fromisoformat(raw_created).tzinfo)
            except (TypeError, ValueError, OverflowError):
                reliable_created = False
            if not reliable_created:
                value["_release"].update(
                    created_at=datetime.now(UTC).isoformat(timespec="microseconds"),
                    created_at_source="first_modified")
        self.store.compare_and_put_setting(name, previous, value)
        return self._draft_view(value)

    def publish(self, config_id: str, *, expected_version: int, expected_revision: int,
                target_metadata: dict | None = None) -> dict:
        name, previous = self._require_current(config_id, expected_version, expected_revision)
        draft = self._draft_view(previous)
        if not draft["has_unpublished_changes"]:
            return draft
        published = draft["published_version"] is not None
        value = IntegrationConfig.from_dict(dict(draft, enabled=False, status="saved")).to_dict()
        value.update(version=previous["version"] + 1 if published else 1,
                     enabled=bool(previous.get("enabled")) if published else False,
                     status=previous.get("status", "saved") if published else "saved")
        if target_metadata is not None and any(row.get("use_target_default") for row in value["mappings"]):
            # Server-refreshed publication evidence, never the client-supplied snapshot.
            value["target_options"]["target_metadata_review"] = deepcopy(target_metadata)
        # Revalidate an active release before writing it, including nonempty mappings.
        IntegrationConfig.from_dict(value)
        value["_release"] = {"schema": 1, "published": True,
                             "revision": self._revision(previous) + 1,
                             "created_at": previous.get("_release", {}).get("created_at"),
                             "created_at_source": previous.get("_release", {}).get("created_at_source"),
                             "draft": IntegrationConfig.from_dict(dict(value, enabled=False, status="saved")).to_dict(),
                             "modified_at": datetime.now(UTC).isoformat(timespec="microseconds"),
                             "published_at": datetime.now(UTC).isoformat(timespec="seconds")}
        if draft.get("editor_state"):
            value["_release"]["editor_state"] = deepcopy(draft["editor_state"])
            value["_release"]["draft"]["editor_state"] = deepcopy(draft["editor_state"])
        self.store.compare_and_put_setting(name, previous, value)
        return self._draft_view(value)

    def set_status(self, config_id: str, *, enabled: bool, expected_version: int,
                   expected_revision: int | None) -> dict:
        name, previous = self._require_current(config_id, expected_version, expected_revision)
        if not previous.get("_release", {}).get("published", True):
            raise ValueError("任务尚未发布，请先发布草稿，再启用任务。")
        if previous.get("enabled") == enabled and previous.get("status") == ("enabled" if enabled else "disabled"):
            return self._draft_view(previous)
        value = deepcopy(previous)
        value.update(enabled=enabled, status="enabled" if enabled else "disabled")
        IntegrationConfig.from_dict(value)
        if enabled:
            value.get("_release", {}).pop("paused_by_binding", None)
        # Status changes do not create editing changes. Preserve an existing
        # independent draft, but do not reconstruct an identical full copy.
        value["_release"] = dict(value.get("_release", {}), schema=1, published=True,
            revision=self._revision(previous) + 1,
            modified_at=datetime.now(UTC).isoformat(timespec="microseconds"))
        self.store.compare_and_put_setting(name, previous, value)
        return self._draft_view(value)

    def discard_draft(self, config_id: str, *, expected_version: int, expected_revision: int) -> dict:
        name, previous = self._require_current(config_id, expected_version, expected_revision)
        draft = self._draft_view(previous)
        if draft["published_version"] is None:
            raise ValueError("未发布任务没有可恢复的发布配置；不需要时请删除任务。")
        if not draft["has_unpublished_changes"]:
            return draft
        value = deepcopy(previous)
        value["_release"] = dict(previous["_release"], revision=self._revision(previous) + 1,
            modified_at=datetime.now(UTC).isoformat(timespec="microseconds"),
            draft=IntegrationConfig.from_dict(dict(previous, enabled=False, status="saved")).to_dict())
        if previous.get("_release", {}).get("editor_state"):
            value["_release"]["draft"]["editor_state"] = deepcopy(previous["_release"]["editor_state"])
        self.store.compare_and_put_setting(name, previous, value)
        return self._draft_view(value)

    def _require_current(self, config_id: str, version: int, revision: int | None) -> tuple[str, dict]:
        name = self.PREFIX + _config_id(config_id)
        value = self.store.setting(name)
        if value is None:
            raise ValueError("任务不存在或已删除，请刷新任务列表。")
        if value["version"] != version:
            raise ValueError("发布版本已改变，请重新载入后操作。")
        self._check_revision(value, revision)
        return name, value
