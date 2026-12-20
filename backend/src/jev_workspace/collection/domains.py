"""Workspace projections. A domain narrows existing object grants, never grants access."""
from typing import Literal

Domain = Literal["sync", "dingtalk"]
SOURCES = {"sync": "database.reader", "dingtalk": "dingtalk.attendance"}
RESOURCE = {"sync": "databases", "dingtalk": "applications"}


def task_kind(task):
    return task.get("draft", {}).get("source", {}).get("kind")


def run_kind(run, tasks):
    # Use the execution snapshot, not a later draft. Older records need an exact version match.
    adapter = (run.get("adapter") or {}).get("id")
    if adapter:
        return adapter
    task = tasks.get(run.get("task_id"), {})
    return next((v["definition"]["source"]["kind"] for v in task.get("releases", [])
                 if v.get("version") == run.get("version")), None)


def available_domains(grants, state, username):
    """Keep existing wildcard semantics; a shared target is not a source grant."""
    visible = set()
    tasks = state["tasks"]
    for grant in grants:
        kind, ids = grant["kind"], grant["ids"]
        for domain, source in SOURCES.items():
            if kind == RESOURCE[domain] or (kind == "tasks" and (
                    "*" in ids or any(task_kind(tasks.get(i, {})) == source for i in ids))):
                visible.add(domain)
    for item in state.get("checkpoints", {}).values():
        if item.get("owner") == username:
            visible.update(domain for domain, source in SOURCES.items() if item["editor"]["kind"] == source)
    if not visible and any(g["kind"] == "targets" for g in grants):
        visible.add("sync")
    return [domain for domain in SOURCES if domain in visible]
