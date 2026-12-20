"""Explicit saved-mapping projections; never infer an NX crosswalk or match key."""
from __future__ import annotations

from dataclasses import dataclass

from jev_workspace.core.integrations.kingdee.document_inspection import (
    DOCUMENT_ENTITIES,
)
from jev_workspace.core.integrations.kingdee.inspection import OBJECTS
from jev_workspace.core.integrations.reconciliation import CompareField


def _volatile_key(node):
    changing = {"当前日期", "当前日期时间", "当前时间", "当前执行批次号", "上次成功执行时间"}
    return ((node.kind in {"variable", "function"} and node.value in changing)
            or any(_volatile_key(child) for child in node.args))


@dataclass(frozen=True)
class ReconciliationSelection:
    fields: tuple[str, ...]
    keys: tuple[str, ...]
    detail_fields: tuple[str, ...] = ()
    detail_keys: tuple[str, ...] = ()

    def validate(self, config):
        catalog = {m.target: m for m in config.mappings}
        mapped = {m.target for m in config.mappings}
        expressions = {m.target: m.expression for m in config.mappings}
        for fields, keys, scope in ((self.fields, self.keys, "header"),
                                    (self.detail_fields, self.detail_keys, "detail")):
            if not isinstance(fields, tuple) or not isinstance(keys, tuple):
                raise ValueError("比较范围和匹配键必须为不可变字段序列。")  # noqa: TRY004 - editor validation contract
            if any(not isinstance(p, str) for p in fields + keys):
                raise ValueError("比较字段必须使用保存映射中的字段路径。")
            if len(set(fields)) != len(fields) or len(set(keys)) != len(keys):
                raise ValueError("比较字段或匹配键不能重复。")
            if not set(keys) <= set(fields):
                raise ValueError("匹配键必须包含在本次比较字段内。")
            for path in fields:
                if path not in mapped or path not in catalog or catalog[path].scope != scope:
                    raise ValueError("比较字段必须来自已保存任务的同层级填充映射。")
                if path == "GroupFieldKey":
                    raise ValueError("分组字段标识是接口参数，不是可比较的业务数据。")
            if any(_volatile_key(expressions[p]) for p in keys):
                raise ValueError("匹配键不能依赖当前时间、执行批次或上次执行时间；重跑会改变身份。")
            if any(catalog[p].target_type != "text" for p in keys):
                raise ValueError("观察用匹配键必须为文本编码；不能自动转换数字内码。")
            if fields and not keys:
                raise ValueError("每个比较层级必须明确选择匹配键，不能按行号配对。")
        if not self.fields or not self.keys:
            raise ValueError("请至少选择一个表头观察用匹配键和比较范围。")
        kind = normalized_kind(config)
        if kind in DOCUMENT_ENTITIES and (not self.detail_fields or not self.detail_keys):
            raise ValueError("单据必须选择主要分录的比较字段和匹配键，禁止用表头相同代替整单比较。")
        if kind not in DOCUMENT_ENTITIES and self.detail_fields:
            raise ValueError("基础资料对账不接受猜测的明细实体。")
        return self

    def compare_fields(self, config, *, detail=False):
        catalog = {m.target: m for m in config.mappings}
        kinds = {"text": "text", "decimal": "decimal", "integer": "decimal", "date": "date",
                 "boolean": "exact", "datetime": "exact"}
        return tuple(CompareField(path, kinds[catalog[path].target_type])
                     for path in (self.detail_fields if detail else self.fields))


def normalized_kind(config):
    kind = "purchase_in_stock" if config.target_type == "purchase_inbound" else config.target_type
    if config.target_system != "kingdee" or kind not in OBJECTS:
        raise ValueError("当前只支持已列出的八类目标系统任务。")
    return kind


def _lookup(data, path):
    for part in path.split("."):
        if not isinstance(data, dict) or part not in data:
            raise ValueError("来源投影缺少已选映射路径，不能把缺失当作空值。")
        data = data[part]
    return data


def project_source(document, selection):
    result = {path: _lookup(document["data"], path) for path in selection.fields}
    result["_source_identity"] = document["source_key"]
    if selection.detail_fields:
        paths = {p.split("[].", 1)[0] for p in selection.detail_fields}
        if len(paths) != 1:
            raise ValueError("当前仅支持一个已明确的主要分录集合。")
        lines = _lookup(document["data"], next(iter(paths)))
        if not isinstance(lines, list):
            raise ValueError("来源主要分录不是完整列表。")
        result["lines"] = [{p: _lookup(row, p.split("[].", 1)[1]) for p in selection.detail_fields}
                           for row in lines]
    return result


def target_projection_spec(config, selection, metadata):
    """Resolve actual field keys/entities, not textual stripping of arbitrary paths."""
    selection.validate(config)
    kind = normalized_kind(config)
    if kind == "material_group":
        from jev_workspace.core.integrations.kingdee.inspection import _identifier
        for path in selection.fields:
            _identifier(path)
            if "." in path:
                raise ValueError("分组查询暂不支持嵌套字段投影。")
        from jev_workspace.core.integrations.kingdee.group_binding import (
            task_group_field,
        )
        return {"form_id": "BD_MATERIAL", "group_field_key": task_group_field(config), "identity": "FID", "entry_identity": None,
                "header": {p: "FID" if p.casefold() == "grouppkid" else p for p in selection.fields}, "detail": {},
                "unscanned_entities": ["分组层级校验与未选择的字段"]}
    from jev_workspace.target_catalog import FORM_IDS
    if metadata.get("Id", "").casefold() != FORM_IDS[kind].casefold():
        raise ValueError("目标元数据不是当前任务的业务对象。")
    entities = metadata.get("Entrys", [])
    heads = [e for e in entities if e.get("EntityType") == "HeadEntity"]
    if len(heads) != 1 or not metadata.get("PkFieldName"):
        raise ValueError("目标头实体或主键不唯一。")
    selected_entities = set()
    resolved = {"header": {}, "detail": {}}
    for scope, fields in (("header", selection.fields), ("detail", selection.detail_fields)):
        for path in fields:
            parts = path.removeprefix("Model.").split(".")
            entity_key = None
            if parts[0].endswith("[]"):
                entity_key = parts.pop(0)[:-2]
                if scope != "detail" or entity_key.casefold() != DOCUMENT_ENTITIES[kind].casefold():
                    raise ValueError("明细映射必须属于当前对象的主要分录，不能替换成其他子实体。")
            elif any(e.get("Key", "").casefold() == parts[0].casefold() for e in entities):
                entity_key = parts.pop(0)
            if len(parts) not in (1, 2):
                raise ValueError(f"尚未支持此目标查询路径：{path}")
            allowed = {"EntryEntity"} if scope == "detail" else {"HeadEntity", "SubHeadEntity"}
            candidates = [(e, f) for e in entities if e.get("EntityType") in allowed
                          and (entity_key is None or e.get("Key", "").casefold() == entity_key.casefold())
                          for f in e.get("Fields", []) if f.get("Key", "").casefold() == parts[0].casefold()]
            if len(candidates) != 1:
                raise ValueError(f"实际元数据中的目标字段不存在或不唯一：{path}")
            entity, field = candidates[0]
            from .kingdee.value_codecs import reference_identity
            lookup = field.get("LookUpObjectFormId")
            suffix = reference_identity(lookup, field["Key"])[0] if lookup else None
            if len(parts) == 2 and parts[1] != suffix:
                raise ValueError(f"尚未支持此目标查询路径：{path}；请按目标身份 {suffix or field['Key']} 核对。")
            if bool(lookup) != (len(parts) == 2):
                raise ValueError(f"引用字段必须明确比较编码.FNumber，不能把显示名称或内码当编码：{path}")
            # ExecuteBillQuery accepts field keys, not Save entity paths. Reject
            # global collisions instead of guessing which entity its join selects.
            if sum(f.get("Key", "").casefold() == field["Key"].casefold()
                   for e in entities for f in e.get("Fields", [])) != 1:
                raise ValueError(f"目标查询字段跨实体重名，禁止猜测查询归属：{path}")
            query = field["Key"] + ("." + suffix if suffix else "")
            if query.casefold() in {v.casefold() for v in resolved[scope].values()}:
                raise ValueError("多个保存映射实际指向同一目标字段，请先消除别名冲突。")
            resolved[scope][path] = query
            selected_entities.add(entity["Key"])
    entry_identity = None
    if selection.detail_fields:
        entries = [e for e in entities if e.get("Key") == DOCUMENT_ENTITIES[kind]]
        if len(entries) != 1 or not entries[0].get("EntryPkFieldName"):
            raise ValueError("主要分录实体内码未明确，不能完整分页。")
        entry_identity = entries[0]["Key"] + "_" + entries[0]["EntryPkFieldName"]
    return {"form_id": metadata["Id"], "identity": metadata["PkFieldName"],
            "entry_identity": entry_identity, **resolved,
            "unscanned_entities": [e["Key"] for e in entities if e["Key"] not in selected_entities]}
