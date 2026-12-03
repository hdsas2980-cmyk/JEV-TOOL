"""Web-owned per-target backups; uses shared snapshot/native backup primitives."""
from pathlib import Path
from .. import data_management
from ..settings_api import read_config
from .activity import activity
from .repository import CollectionConflict
from .resources import Resources


def preview(resources, identifier):
    state = resources.read()
    item = state.get("targets", {}).get(identifier)
    if not item:
        raise ValueError("采集目标配置不存在。")
    return {"revision":state["revision"], "target_id":identifier, "name":item["name"],
            "engine":item["engine"], "database":item.get("database","JEV_SC"),
            "scope":"selected-target-database-only", "core_included":False,
            "consistency":"per-database-online-snapshot" if item["engine"]=="sqlite" else
                "native-copy-only" if item["engine"]=="mssql" else "single-transaction-logical-dump",
            "message":"备份所选目标库的全部表，不包含其他目标库、核心配置或身份。恢复须停用相关写入并配对保留核心配置与身份；不会自动恢复或切换连接。"}


def create(store, root, identifier, revision, *, confirm):
    if confirm is not True:
        raise ValueError("请先核对所选采集库并确认备份。")
    root = Path(root).resolve()
    with activity.maintenance(), data_management.data_lock(root):
        resources = Resources(store)
        state = resources.read()
        if state["revision"] != revision:
            raise CollectionConflict("采集配置已变化，请重新预览备份。")
        scope = preview(resources, identifier)
        target = resources.target_store(root, identifier, state=state)
        try:
            if target.engine == "sqlite":
                result = data_management._backup(root, False, "collection-target", only_files=(target.database+".db",),
                    collection_database=target.database)
            else:
                _, host = read_config(root / "jev.env")
                saved = target.config | {"JEV_STORAGE_ENGINE":target.engine,
                    "JEV_STORAGE_BACKUP_TOOL":host.get("JEV_STORAGE_BACKUP_TOOL", "")}
                result = data_management._external_backup(root, saved, "collection-target")
            verified = data_management.verify_backup(root, result["id"])
        except Exception:
            # Driver paths, stderr and connection input must never reach Web responses.
            raise ValueError("采集库备份未完成或校验失败；请核对目标可用性、备份权限及本机备份工具。已有文件保留，不切换连接或回退本地库。") from None
        if resources.read()["revision"] != revision:
            raise CollectionConflict("备份期间采集配置发生变化；已生成文件保留，但本次不作为配置配对备份。")
        return {"id":result["id"], "verified":verified["verified"], "files":verified["files"],
                "target_id":identifier, "database":target.database,"engine":target.engine,
                "consistency":result["consistency"],"scope":scope["scope"],
                "core_included":False,"target_changed":False,"automatic_restore":False}
