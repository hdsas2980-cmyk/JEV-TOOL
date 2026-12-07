"""Evidence gate for omitting a mapped field in favor of a target default."""


def has_target_default(field: dict | None) -> bool:
    if not field or field.get("available") is not True or field.get("deprecated_path"):
        return False
    # A declared form default permits the user to delegate the value to the
    # target; it is not a guarantee that Save fills omitted API fields. Unknown
    # operation behavior must not become an invented local prohibition.
    evidence = field.get("default_evidence") or {}
    if evidence.get("api_omission_allowed") is False:
        return False
    if (evidence.get("api_omission_allowed") is True
            and evidence.get("kind") == "target_rule" and evidence.get("operation_source")):
        return True
    value = field.get("metadata_default")
    return (isinstance(value, (str, bool, int, float))
            and (not isinstance(value, str) or bool(value.strip())))


def default_errors(rows, catalog):
    fields = {field["path"].casefold(): field for field in catalog.get("fields", []) if field.get("path")}
    return [f"目标字段 {row['target']} 未确认默认值或目标接口明确禁止省略，不能勾选目标默认值；请刷新目标字段，或取消勾选并填写表达式。"
            for row in rows if row.get("use_target_default")
            and not has_target_default(fields.get(str(row.get("target") or "").casefold()))]
