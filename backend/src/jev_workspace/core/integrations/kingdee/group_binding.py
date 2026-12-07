"""Explicit operation grouping, independent of local business field names."""
from .inspection import _identifier


def task_group_field(config):
    mappings = [m for m in config.mappings if m.target.casefold() == "groupfieldkey"]
    if not mappings or (len(mappings) == 1 and mappings[0].use_target_default):
        return ""  # Ask the target for its default; never guess a field identifier.
    if len(mappings) != 1:
        raise ValueError("分组字段映射重复，请保留一项。")
    expression = mappings[0].expression
    if expression.kind != "constant":
        raise ValueError("分组字段依赖来源记录；请通过原命令查询，不能猜测独立查询目录。")
    return "" if expression.value == "" else _identifier(expression.value)
