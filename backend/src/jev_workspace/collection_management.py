"""Local GUI/CLI collection storage operations, never public HTTP routes."""
from contextlib import contextmanager

from .collection_store import CollectionError, CollectionStore
from .settings_api import SettingsUpdate, read_config, validate_configuration


@contextmanager
def stopped(root):
    from .runtime import service_guard
    guard = service_guard(root)
    if not guard.acquire():
        raise CollectionError("请先停止JEV服务，再初始化、迁移或切换采集存储。")
    try:
        yield
    finally:
        guard.release()

def namespace(saved):
    import hashlib
    return "dingtalk:" + hashlib.sha256(saved.get("JEV_DINGTALK_APP_KEY", "unconfigured").encode()).hexdigest()[:32]

def dispatch(root, action, payload=None):
    _, saved = read_config(root / "jev.env")
    if action == "collection-status":
        return CollectionStore(root, saved).status()
    payload = dict(payload or {})
    confirmed = payload.pop("confirm", False)
    request = SettingsUpdate.model_validate(payload)
    if any(not key.startswith("JEV_COLLECTION_") for key in request.values):
        raise CollectionError("采集操作只接受采集存储参数。")
    _, _, _, proposed = validate_configuration(root / "jev.env", request, desktop=True)
    store = CollectionStore(root, proposed)
    if action == "collection-test":
        return store.test()
    if not confirmed:
        raise CollectionError("请确认指定采集目标；操作不会切换运行配置。")
    with stopped(root):
        if action == "collection-initialize":
            return store.initialize()
        if action == "collection-migrate":
            # Migration uses saved module identity and the current, not draft, cache driver.
            if any(proposed.get(k) != saved.get(k, str(v)) for k, v in request.values.items()):
                raise CollectionError("迁移前请先保存并核对目标参数。")
            from .core.attendance.storage import AttendanceStore
            from .core.deployment.environment import load_environment_file
            from .core.kingdee.storage import KingdeeStore
            from .data_management import paths
            from .db_drivers import runtime_storage_config
            load_environment_file(root / "jev.env")
            storage = runtime_storage_config()
            if storage["JEV_STORAGE_TARGET"] == "sqlite":
                cache = AttendanceStore(paths(root)["cache"], job_path=paths(root)["core"])
                core = KingdeeStore(paths(root)["core"])
            else:
                cache = AttendanceStore(":external:", engine=storage["JEV_STORAGE_TARGET"], external_config=storage)
                core = KingdeeStore(":external:", engine=storage["JEV_STORAGE_TARGET"], external_config=storage)
            try:
                from .module_settings import RECORD, _decode
                module, unavailable = _decode(core.setting(RECORD) or {})
                if "JEV_DINGTALK_APP_KEY" in unavailable:
                    raise CollectionError("钉钉应用标识无法解密，请先在Web配置正确的应用。")
                return store.migrate_cache(cache, namespace(module))
            finally:
                core.close()
                cache.close()
    raise CollectionError("不支持的采集存储操作。")
