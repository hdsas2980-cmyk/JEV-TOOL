"""A reviewed allowlist of editable JEV constants; never export secrets from env."""
from __future__ import annotations

import hashlib
import ipaddress
import math
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .security import require_admin

router = APIRouter(dependencies=[Depends(require_admin)])
_config_lock = threading.RLock()

# Schemas are shared validation metadata, not duplicate editable storage owners.
SPECS = {
    "JEV_HOST": {"label": "监听地址", "kind": "host", "default": "0.0.0.0"},
    "JEV_PORT": {"label": "服务端口", "kind": "integer", "default": "8766", "minimum": 1, "maximum": 65535},
    "JEV_JWT_TTL_SECONDS": {"label": "JWT有效期（秒）", "kind": "integer", "default": "1800", "minimum": 300, "maximum": 86400, "group": "system"},
    "JEV_COOKIE_SECURE": {"label": "仅HTTPS传输管理会话", "kind": "boolean", "default": "false"},
    "JEV_OCR_WARMUP": {"label": "启动时预热识别模型", "kind": "boolean", "default": "false"},
    "JEV_DINGTALK_APP_KEY": {"label": "钉钉应用标识", "kind": "secret", "default": "", "help": "仅由考勤服务端调用钉钉，不在前端回显。"},
    "JEV_DINGTALK_APP_SECRET": {"label": "钉钉应用密钥", "kind": "secret", "default": "", "help": "仅由考勤服务端调用钉钉，不在前端回显。"},
    "JEV_ATTENDANCE_SCHEDULER_ENABLED": {"label": "考勤定时采集", "kind": "boolean", "default": "false"},
    "JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP": {"label": "启动后立即采集", "kind": "boolean", "default": "false"},
    "JEV_ATTENDANCE_PEOPLE_INTERVAL_SECONDS": {"label": "人员采集间隔（秒）", "kind": "integer", "default": "86400", "minimum": 60, "maximum": 31536000},
    "JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS": {"label": "记录采集间隔（秒）", "kind": "integer", "default": "3600", "minimum": 60, "maximum": 31536000},
    "JEV_ATTENDANCE_RECORD_LOOKBACK_DAYS": {"label": "记录回溯天数", "kind": "integer", "default": "2", "minimum": 1, "maximum": 7},
}


GROUPS = [
    {"key": "system", "label": "系统参数"}, {"key": "ocr", "label": "OCR 参数"},
    {"key": "attendance", "label": "考勤参数"},
    {"key": "gateway", "label": "网关参数"},
]
SPECS.update({
    "JEV_GATEWAY_ENABLED": {"label": "启用网关服务", "kind": "boolean", "default": "false"},
    "JEV_GATEWAY_ALLOW_WRITES": {"label": "允许网关受控写入", "kind": "boolean", "default": "false"},
})
for _key, _spec in SPECS.items():
    _spec["group"] = ("gateway" if _key.startswith("JEV_GATEWAY_") else
                      "attendance" if _key.startswith(("JEV_ATTENDANCE_", "JEV_DINGTALK_")) else
                      "ocr" if _key == "JEV_OCR_WARMUP" else "system")


# Local installation administration only; never added to the HTTP allowlist.
DESKTOP_GROUPS = GROUPS + [{"key": "security", "label": "账户与部署"},
                         {"key": "data", "label": "数据管理参数"}]
DESKTOP_SPECS = {
    "JEV_DEPLOYMENT_PROFILE": {"label": "部署模式", "kind": "choice", "default": "production", "options": {"production": "生产", "development": "开发（仅本机）"}, "group": "security"},
    "JEV_STORAGE_TARGET": {"label": "运行数据库目标（迁移后切换）", "kind": "choice", "default": "sqlite", "options": {"sqlite": "SQLite", "mssql": "SQL Server", "mysql": "MySQL"}, "group": "data"},
    "JEV_STORAGE_HOST": {"label": "数据库主机", "kind": "text", "default": "", "group": "data"},
    "JEV_STORAGE_PORT": {"label": "数据库端口（0使用驱动默认）", "kind": "integer", "default": "0", "minimum": 0, "maximum": 65535, "group": "data"},
    "JEV_STORAGE_DATABASE": {"label": "数据库名称", "kind": "text", "default": "", "group": "data"},
    "JEV_STORAGE_USERNAME": {"label": "数据库账号", "kind": "text", "default": "", "group": "data"},
    "JEV_STORAGE_PASSWORD": {"label": "数据库密码", "kind": "secret", "default": "", "group": "data"},
    "JEV_STORAGE_TLS_CA": {"label": "MySQL TLS CA证书", "kind": "text", "default": "", "group": "data"},
    "JEV_STORAGE_BACKUP_TOOL": {"label": "MySQL备份工具（mysqldump.exe）", "kind": "text", "default": "", "group": "data"},
    "JEV_BACKUP_ENABLED": {"label": "自动备份（服务运行时）", "kind": "boolean", "default": "false", "group": "data"},
    "JEV_BACKUP_INTERVAL_HOURS": {"label": "自动备份间隔（小时）", "kind": "integer", "default": "24", "minimum": 1, "maximum": 8760, "group": "data"},
    "JEV_BACKUP_INCLUDE_CACHE": {"label": "备份包含采集记录", "kind": "boolean", "default": "true", "group": "data"},
}
DESKTOP_GROUPS += [{"key": "collection", "label": "采集存储"}]
DESKTOP_SPECS.update({
    "JEV_COLLECTION_ENGINE": {"label": "采集记录数据库", "kind": "choice", "default": "sqlite", "options": {"sqlite": "SQLite · JEV_SC.db", "mssql": "SQL Server · JEV_SC", "mysql": "MySQL · JEV_SC"}, "group": "collection"},
    "JEV_COLLECTION_HOST": {"label": "数据库主机", "kind": "text", "default": "", "group": "collection"},
    "JEV_COLLECTION_PORT": {"label": "数据库端口（0使用默认）", "kind": "integer", "default": "0", "minimum": 0, "maximum": 65535, "group": "collection"},
    "JEV_COLLECTION_USERNAME": {"label": "数据库账号", "kind": "text", "default": "", "group": "collection"},
    "JEV_COLLECTION_PASSWORD": {"label": "数据库密码", "kind": "secret", "default": "", "group": "collection"},
    "JEV_COLLECTION_TLS_CA": {"label": "MySQL TLS CA证书", "kind": "text", "default": "", "group": "collection"},
})
MODULE_SPECS = {key: spec for key, spec in SPECS.items() if spec["group"] in {"attendance", "ocr", "gateway"}}
# Collection transport settings belong to the module, not the Windows host.
for _key, _label, _default, _minimum, _maximum in [
    ("JEV_ATTENDANCE_MAX_WORKERS", "采集并发数", "2", 1, 4),
    ("JEV_DINGTALK_PAGE_SIZE", "人员分页大小", "50", 1, 100),
    ("JEV_DINGTALK_MAX_PAGES", "最大分页数", "1000", 1, 10000),
    ("JEV_DINGTALK_MAX_RETRY", "请求重试次数", "5", 0, 20),
    ("JEV_OCR_THREADS", "识别线程数", "2", 1, 64),
]:
    MODULE_SPECS[_key] = {"label": _label, "kind": "integer", "default": _default,
                          "minimum": _minimum, "maximum": _maximum,
                          "group": "ocr" if _key == "JEV_OCR_THREADS" else "attendance"}
for _key, _label, _default, _minimum, _maximum in [
    ("JEV_DINGTALK_TIMEOUT_SECONDS", "钉钉请求超时（秒）", "15", 1, 300),
    ("JEV_DINGTALK_QPS_INTERVAL_SECONDS", "请求间隔（秒）", "0.2", 0.05, 60),
    ("JEV_DINGTALK_BACKOFF_BASE_SECONDS", "重试初始等待（秒）", "2", 0.1, 120),
    ("JEV_DINGTALK_BACKOFF_MAX_SECONDS", "重试最大等待（秒）", "60", 1, 600),
]:
    MODULE_SPECS[_key] = {"label": _label, "kind": "number", "default": _default,
                          "minimum": _minimum, "maximum": _maximum, "group": "attendance"}
for _key, _label, _default, _kind in [
    ("JEV_DINGTALK_BASE_URL", "钉钉接口地址", "https://oapi.dingtalk.com", "url"),
    ("JEV_DINGTALK_ROOT_DEPARTMENT_ID", "采集根部门 ID", "1", "text"),
    ("JEV_DINGTALK_ACCESS_TOKEN", "钉钉指定 Access Token", "", "secret"),
]:
    MODULE_SPECS[_key] = {"label": _label, "kind": _kind, "default": _default, "group": "attendance"}
HOST_SPECS = {key: spec for key, spec in SPECS.items() if key not in MODULE_SPECS} | DESKTOP_SPECS
HOST_GROUPS = [group for group in DESKTOP_GROUPS if group["key"] in {"system", "security", "data", "collection"}]
MODULE_GROUPS = [group for group in GROUPS if group["key"] in {"attendance", "ocr", "gateway"}]
REVEAL_KEYS = {"JEV_STORAGE_PASSWORD", "JEV_COLLECTION_PASSWORD"}


def reveal_secret(path, key, expected_revision):
    if key not in REVEAL_KEYS:
        raise HTTPException(422, "不允许查看此字段。")
    raw, saved = read_config(path)
    if hashlib.sha256(raw).hexdigest() != expected_revision:
        raise HTTPException(409, "配置已变化，请重新读取。")
    # Hash-only legacy passwords are never represented as recoverable plaintext.
    return {"key": key, "value": saved.get(key, ""), "available": bool(saved.get(key))}


@contextmanager
def configuration_lock(path):
    # Coordinate HTTP and short-lived desktop controller processes using the same file lock.
    from .runtime import DeploymentGuard
    name = "JevWorkspace.Settings." + hashlib.sha256(str(path.resolve()).casefold().encode()).hexdigest()[:20]
    guard = DeploymentGuard(name=name, lock_path=path.parent / ".jev-settings.lock")
    guard.name = name
    with _config_lock:
        if not guard.acquire():
            raise HTTPException(409, "配置正在保存，请稍后重试。")
        try:
            yield
        finally:
            guard.release()


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    values: dict[str, str] = Field(max_length=60)


def read_config(path: Path):
    raw = path.read_bytes() if path.exists() else b""
    values = {}
    for line in raw.decode("utf-8-sig").splitlines():
        if line.strip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key.strip()] = value
    return raw, values


def configuration_view(path: Path, effective=None, active_token_ttl_seconds=None, *, desktop=False):
    from .releases.configuration import binding
    managed = binding(path)
    raw, saved = read_config(path)
    items = []
    for key, spec in (HOST_SPECS if desktop else {}).items():
        current = (effective or {}).get(key)
        value = saved.get(key, spec["default"])
        secret = spec["kind"] == "secret"
        item = {"key": key, **spec, "secret": secret, "configured": bool(value), "restart_required": True}
        if managed and key in {"JEV_HOST", "JEV_PORT"}:
            item.update(help="修改监听地址或端口前请先停止服务。")
        if not secret:
            item.update(value=value, effective_value=current)
        items.append(item)
    return {"revision": hashlib.sha256(raw).hexdigest(), "items": items, "groups": HOST_GROUPS if desktop else [],
            "config_file": str(path), "active_token_ttl_seconds": active_token_ttl_seconds,
            "save_effect": "restart_required"}


def settings_view(request: Request):
    from .module_settings import module_view
    state = request.app.state
    return module_view(state.kingdee_service.store, getattr(state, "module_effective", {}))


@router.get("/v1/workspace/settings")
def get_settings(request: Request):
    return settings_view(request)


@router.put("/v1/workspace/settings")
def update_settings(request: Request, payload: SettingsUpdate):
    from .module_settings import save_modules
    result = save_modules(request.app.state.kingdee_service.store, payload,
                          config_file=request.app.state.settings.config_file)
    return {**settings_view(request), **result}


def validate_configuration(path: Path, payload: SettingsUpdate, *, desktop=False):
    """Validate a configuration edit without writing it.

    Desktop connection tests use this preview so the GUI can test the values
    currently on screen while keeping jev.env as the single source of truth.
    Blank secret fields retain the saved value, matching the save contract.
    """
    raw, existing = read_config(path)
    if hashlib.sha256(raw).hexdigest() != payload.expected_revision:
        raise HTTPException(409, "配置文件已改变，请重新读取后保存。")
    updates, proposed = validate_values(existing, payload.values, HOST_SPECS if desktop else {})
    if desktop and any(key.startswith("JEV_COLLECTION_") for key in payload.values):
        identity = ("ENGINE", "HOST", "PORT", "USERNAME")
        changed = any(proposed.get("JEV_COLLECTION_" + key, HOST_SPECS["JEV_COLLECTION_" + key]["default"])
                      != existing.get("JEV_COLLECTION_" + key, HOST_SPECS["JEV_COLLECTION_" + key]["default"])
                      for key in identity)
        if changed and proposed.get("JEV_COLLECTION_ENGINE", "sqlite") != "sqlite" and not updates.get("JEV_COLLECTION_PASSWORD"):
            raise HTTPException(422, "更换采集数据库类型、主机、端口或账号时，请重新输入数据库密码；不会向新目标发送旧密码。")
    return raw, existing, updates, proposed


def validate_values(existing, values, specs):
    updates = {}
    for key, value in values.items():
        spec = specs.get(key)
        if spec is None:
            raise HTTPException(422, "存在不允许通过管理面修改的配置项。")
        if len(value) > 1024 or any(c in value for c in "\r\n\x00"):
            raise HTTPException(422, spec["label"] + "含无效字符或过长。")
        if spec["kind"] == "secret" and value == "":
            continue  # Blank preserves existing; no accidental credential erasure.
        if spec["kind"] == "boolean" and value not in {"true", "false"}:
            raise HTTPException(422, spec["label"] + "必须为true或false。")
        if spec["kind"] == "choice" and value not in spec["options"]:
            raise HTTPException(422, spec["label"] + "选项无效。")
        if spec["kind"] == "integer":
            if not value.isascii() or not value.isdecimal() or not spec["minimum"] <= int(value) <= spec["maximum"]:
                raise HTTPException(422, spec["label"] + "超出允许范围。")
            value = str(int(value))
        if spec["kind"] == "number":
            try:
                number = float(value)
                if not math.isfinite(number) or not spec["minimum"] <= number <= spec["maximum"]:
                    raise ValueError()
            except ValueError:
                raise HTTPException(422, spec["label"] + "超出允许范围。") from None
        if spec["kind"] == "url" and value:
            from urllib.parse import urlsplit
            try:
                parsed = urlsplit(value)
            except ValueError:
                raise HTTPException(422, spec["label"] + "格式无效。") from None
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
                raise HTTPException(422, spec["label"] + "必须为不含凭据的HTTP(S)地址。")
        if spec["kind"] == "host":
            try:
                ipaddress.ip_address(value)
            except ValueError:
                if value != "localhost":
                    raise HTTPException(422, "监听地址必须为IP地址或localhost。") from None
        updates[key] = value
    proposed = existing | updates
    if proposed.get("JEV_DEPLOYMENT_PROFILE", "production") == "development" and proposed.get("JEV_HOST", "0.0.0.0") not in {"127.0.0.1", "localhost", "::1"}:
        raise HTTPException(422, "开发环境只能监听本机回环地址。")
    return updates, proposed


def _save_configuration(path: Path, payload: SettingsUpdate, *, desktop=False):
    from .releases.configuration import managed_edit
    with managed_edit(path), configuration_lock(path):
        raw, _existing, updates, _ = validate_configuration(path, payload, desktop=desktop)
        output, remaining = [], dict(updates)
        for line in raw.decode("utf-8-sig").splitlines():
            key = line.split("=", 1)[0].strip() if "=" in line and not line.strip().startswith("#") else None
            if key in updates:
                if key in remaining:
                    # Quote all values so leading/trailing whitespace in a secret survives restart.
                    if '"' in remaining[key]:
                        raise HTTPException(422, "配置值不允许包含双引号。")
                    output.append(key + '="' + remaining.pop(key) + '"')
            else:
                output.append(line)
        for key, value in remaining.items():
            if '"' in value:
                raise HTTPException(422, "配置值不允许包含双引号。")
            output.append(key + '="' + value + '"')
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                             prefix=".jev-settings-", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write("\n".join(output) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        return {**configuration_view(path, desktop=desktop), "restart_required": bool(updates),
                "updated_keys": list(updates), "message": "已保存，重启服务后生效。"}


def save_configuration(path: Path, payload: SettingsUpdate, *, desktop=False):
    if any(key.startswith("JEV_COLLECTION_") for key in payload.values):
        from .collection_management import stopped
        from .collection_store import CollectionError, CollectionStore
        with stopped(path.parent):
            _, _, _, proposed = validate_configuration(path, payload, desktop=desktop)
            target = CollectionStore(path.parent, proposed)
            if not target.status()["ready"]:
                raise CollectionError("请先测试连接并初始化采集目标，再保存切换；原配置未修改。")
            return _save_configuration(path, payload, desktop=desktop)
    return _save_configuration(path, payload, desktop=desktop)
