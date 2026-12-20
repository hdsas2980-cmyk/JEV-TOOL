"""Compile target paths once and fold joined rows into parent-scoped collections."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .kingdee import entry_links


def put(target, path, value):
    *parents, key = path.split(".")
    for part in parents:
        target = target.setdefault(part, {})
    target[key] = value


def collections(path):
    parts = path.split(".")
    if parts[-1].endswith("[]"):
        raise ValueError(f"目标集合必须映射到具体字段，不能把标量填入整个集合：{path}")
    result = []
    for i, part in enumerate(parts):
        name = part.removesuffix("[]")
        if not name or "[" in name or "]" in name:
            raise ValueError(f"目标字段路径无效：{path}")
        if name != part:
            result.append(".".join(parts[: i + 1]))
    # A validated Kingdee Link is one association per owner, not a joined rowset.
    return result[:1] if path in entry_links.ALL_PATHS else result


@dataclass
class Branch:
    parent: str
    relative: str
    source: str = ""
    key: str = ""
    leaves: list = field(default_factory=list)


def compile_layout(paths, bindings, keys, *, default_source="", wire_paths=None):
    """Bindings map canonical target collection paths to source aliases, not ordinals."""
    layout = {"": Branch("", "")}
    shapes = {}
    # Evaluation uses the saved expression; the wire and the update identity
    # tree must use the same casing as the bound entity/field definitions.
    for target in paths:
        path = wire_paths.get(target.casefold(), target) if wire_paths is not None else target
        parent = ""
        for branch in collections(path):
            relative = branch.removeprefix(parent + ".")[:-2]
            layout.setdefault(branch, Branch(parent, relative))
            parent = branch
        layout[parent].leaves.append((target, path.removeprefix(parent + ".")))
        prefix = ""
        parts = path.split(".")
        for i, part in enumerate(parts):
            name = part.removesuffix("[]")
            prefix += "." + name.casefold()
            shape = (part, i == len(parts) - 1)
            if shapes.setdefault(prefix, shape) != shape:
                raise ValueError(f"目标对象、集合或字段路径冲突：{path}")
    if not isinstance(bindings, dict):
        raise ValueError("第四步明细来源应按目标集合选择来源实体。")  # noqa: TRY004 - configuration API uses ValueError
    if wire_paths is not None:
        folded = {str(k).casefold(): v for k, v in bindings.items()}
        if len(folded) != len(bindings):
            raise ValueError("目标集合来源存在大小写冲突，请核对明细来源。")
        bindings = {p: folded[p.casefold()] for p in layout if p.casefold() in folded}
    roots = sum(not b.parent for p, b in layout.items() if p)
    for path, branch in layout.items():
        if not path:
            continue
        alias = bindings.get(
            path, default_source if not branch.parent and roots == 1 else ""
        )
        if not isinstance(alias, str) or alias not in keys or not keys[alias]:
            raise ValueError(
                f"目标集合 {path} 的来源实体或唯一键未配置，请在第四步选择明细来源，第二步设置唯一键。"
            )
        branch.source = alias
        branch.key = f"{alias}.{keys[alias]}"
    return layout


@dataclass
class Node:
    # Compare only the current level. Descendants grow as later JOIN rows arrive.
    values: dict
    entry_id: Any = None
    children: dict = field(default_factory=dict)

    def render(self, layout, id_columns):
        data = self.values.copy()
        identities = []
        for path, nodes in self.children.items():
            branch = layout[path]
            rows, ids, children = [], [], []
            row_keys = []
            for row_key, node in nodes.items():
                row, nested = node.render(layout, id_columns)
                if not row:
                    continue  # No own fields and no matching children on this LEFT JOIN.
                rows.append(row)
                ids.append(node.entry_id)
                row_keys.append(str(row_key))
                children.append(nested)
            if not rows:
                continue
            put(data, branch.relative, rows)
            identity = {
                "path": path[:-2],
                "entry_field": id_columns.get(path),
                "entries": ids,
                "source_keys": row_keys,
            }
            if any(children):
                identity["children"] = children
            identities.append(identity)
        return data, identities


def append_row(root, layout, row, evaluate, index, id_columns, warnings, root_label, *, omit_empty=()):
    """One ordered pass. No quantity aggregation, value-based dedup or cross-parent IDs."""
    active = {}
    for path, branch in layout.items():
        key = row.get(branch.key) if path else None
        if path:
            if isinstance(key, str) and not key.strip():
                raise ValueError(
                    f"目标集合 {path} 的来源唯一键 {branch.key} 是空字符串，请核对来源行。"
                )
            if key is None:
                # A NULL-extended outer join has no row to evaluate or append.
                if branch.key not in row:
                    raise ValueError(f"目标集合 {path} 未读取来源唯一键 {branch.key}。")
                if any(
                    v is not None
                    for k, v in row.items()
                    if k.startswith(branch.source + ".")
                ):
                    raise ValueError(
                        f"目标集合 {path} 的来源 {branch.source} 有数据但唯一键 {branch.key} 为空，请核对第二步。"
                    )
                continue
            if branch.parent not in active:
                raise ValueError(
                    f"{path} 来源 {branch.key}={key} 缺少父行 {layout[branch.parent].key}，请核对关联。"
                )
        values = {}
        for target, relative in branch.leaves:
            value = evaluate(target)
            if value is None and target.casefold() in omit_empty:
                continue  # An absent dimension is not an instruction to clear a combination.
            if target in entry_links.ALL_PATHS:
                entry_links.put_link(values, target, value, index)
            else:
                put(values, relative, value)
        if not path:
            if root is None:
                root = Node(values)
            elif root.values != values:
                raise ValueError(
                    f"来源 {root_label} 的映射表头不一致；请检查 JOIN 是否匹配多个不同表头值。"
                )
            active[""] = root
            continue
        siblings = active[branch.parent].children.setdefault(path, {})
        entry = row.get(id_columns.get(path))
        node = siblings.get(key)
        if node is None:
            node = siblings[key] = Node(values, entry)
        elif (node.values, node.entry_id) != (values, entry):
            changed = next(
                (k for k in dict.fromkeys((*values, *node.values)) if values.get(k) != node.values.get(k)), "kdEntryID"
            )
            raise ValueError(
                f"来源明细 {branch.key}={key} 映射出不同分录：{path}.{changed}；请检查 JOIN 关系。"
            )
        elif len(layout) == 2:
            warnings.append(
                f"来源明细 {branch.key}={key} 重复且映射相同，保留一条分录。"
            )
        active[path] = node
    return root
