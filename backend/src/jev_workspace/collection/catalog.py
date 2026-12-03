"""Capability catalog is explicit: design support is not runtime support."""
from copy import deepcopy

CATALOG = [
    {"id": "dingtalk.attendance", "version": 1, "title": "钉钉考勤", "family": "business_api",
     "status": "finite", "can_create": True, "can_publish": True, "lifecycle": "finite",
     "authentication": "platform_application", "format": "builtin_json", "schema_mode": "fixed_contract",
     "description": "应用授权 · 人员与时间窗口 · 固定考勤接口",
     "sections": ["application", "people", "window"], "reason": "支持手动、间隔轮询与每日定时；保存、发布、启用计划分开，旧配置不会自动迁移。"},
    {"id": "database.reader", "version": 1, "title": "数据库读取", "family": "database",
     "status": "finite", "can_create": True, "can_publish": True, "lifecycle": "finite",
     "authentication": "database_readonly", "format": "typed_rows", "schema_mode": "database_metadata",
     "description": "只读连接 · 表 / SQL 查询 · 全量或增量",
     "sections": ["connection", "table", "cursor"], "reason": "支持只读全量/增量、按键更新与持久水位；本机SQL Server 2019和MySQL 8已验证，SQL Server 2012待实机验证。"},
]


def catalog():
    return deepcopy(CATALOG)


def capability(kind, version=1):
    if type(version) is not int:
        return None
    return next((item for item in catalog() if item["id"] == kind and item["version"] == version), None)


def adapter_identity(source):
    if not capability(source.kind, source.adapter_version):
        raise ValueError("当前运行时不支持指定来源适配器版本。")
    return {"id": source.kind, "version": source.adapter_version}


def task_supported(task):
    """Quarantine the whole task when any retained definition needs a retired adapter."""
    definitions = [task.get("draft", {})] + [r.get("definition", {}) for r in task.get("releases", [])]
    return all(capability(d.get("source", {}).get("kind"), d.get("source", {}).get("adapter_version", 1))
               is not None for d in definitions)
