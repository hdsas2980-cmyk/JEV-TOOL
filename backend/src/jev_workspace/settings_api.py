"""A reviewed allowlist of editable JEV constants; never export secrets from env."""
from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import tempfile
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .security import require_admin

router = APIRouter(dependencies=[Depends(require_admin)])
_config_lock = threading.RLock()

# Existing env remains the maintenance authority; no duplicated SQL settings.
SPECS = {
    "JEV_HOST": {"label": "监听地址", "kind": "host", "default": "0.0.0.0"},
    "JEV_PORT": {"label": "服务端口", "kind": "integer", "default": "8766", "minimum": 1, "maximum": 65535},
    "JEV_COOKIE_SECURE": {"label": "仅HTTPS传输管理会话", "kind": "boolean", "default": "true"},
    "JEV_ADMIN_SESSION_SECONDS": {"label": "管理登录有效期（秒）", "kind": "integer", "default": "28800", "minimum": 300, "maximum": 86400},
    "JEV_TOKEN_TTL_SECONDS": {"label": "NX短期凭据有效期（秒）", "kind": "integer", "default": "600", "minimum": 60, "maximum": 3600},
    "JEV_OCR_WARMUP": {"label": "启动时预热识别模型", "kind": "boolean", "default": "false"},
    "JEV_API_KEY": {"label": "服务间凭据（JEV-API-KEY）", "kind": "secret", "default": "", "help": "仅用于NX服务换取短期Token，不作为浏览器人工登录密码。"},
    "JEV_DINGTALK_APP_KEY": {"label": "钉钉应用标识", "kind": "secret", "default": "", "help": "仅由考勤服务端调用钉钉，不在前端回显。"},
    "JEV_DINGTALK_APP_SECRET": {"label": "钉钉应用密钥", "kind": "secret", "default": "", "help": "仅由考勤服务端调用钉钉，不在前端回显。"},
    "JEV_ATTENDANCE_SCHEDULER_ENABLED": {"label": "考勤定时采集", "kind": "boolean", "default": "false"},
    "JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP": {"label": "启动后立即采集", "kind": "boolean", "default": "false"},
    "JEV_ATTENDANCE_PEOPLE_INTERVAL_SECONDS": {"label": "人员采集间隔（秒）", "kind": "integer", "default": "86400", "minimum": 60, "maximum": 31536000},
    "JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS": {"label": "记录采集间隔（秒）", "kind": "integer", "default": "3600", "minimum": 60, "maximum": 31536000},
    "JEV_ATTENDANCE_RECORD_LOOKBACK_DAYS": {"label": "记录回溯天数", "kind": "integer", "default": "2", "minimum": 1, "maximum": 7},
}


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    values: dict[str, str] = Field(max_length=30)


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


def settings_view(request: Request):
    raw, saved = read_config(request.app.state.settings.config_file)
    items = []
    for key, spec in SPECS.items():
        current = os.getenv(key, spec["default"])
        value = saved.get(key, current)
        secret = spec["kind"] == "secret"
        item = {"key": key, **spec, "secret": secret, "configured": bool(value), "restart_required": True}
        if not secret:
            item.update(value=value, effective_value=current)
        items.append(item)
    return {"revision": hashlib.sha256(raw).hexdigest(), "items": items,
            "active_token_ttl_seconds": request.app.state.access_tokens._ttl_seconds,
            "save_effect": "restart_required"}


@router.get("/v1/workspace/settings")
def get_settings(request: Request):
    with _config_lock:
        return settings_view(request)


@router.put("/v1/workspace/settings")
def update_settings(request: Request, payload: SettingsUpdate):
    updates = {}
    for key, value in payload.values.items():
        spec = SPECS.get(key)
        if spec is None:
            raise HTTPException(422, "存在不允许通过管理面修改的配置项。")
        if len(value) > 1024 or any(c in value for c in "\r\n\x00"):
            raise HTTPException(422, spec["label"] + "含无效字符或过长。")
        if spec["kind"] == "secret" and value == "":
            continue  # Blank preserves existing; no accidental credential erasure.
        if spec["kind"] == "boolean" and value not in {"true", "false"}:
            raise HTTPException(422, spec["label"] + "必须为true或false。")
        if spec["kind"] == "integer":
            if not value.isascii() or not value.isdecimal() or not spec["minimum"] <= int(value) <= spec["maximum"]:
                raise HTTPException(422, spec["label"] + "超出允许范围。")
            value = str(int(value))
        if spec["kind"] == "host":
            try:
                ipaddress.ip_address(value)
            except ValueError:
                if value != "localhost":
                    raise HTTPException(422, "监听地址必须为IP地址或localhost。") from None
        if key == "JEV_API_KEY" and not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", value):
            raise HTTPException(422, "长期接口密钥必须为32～256位字母数字、短横线或下划线。")
        updates[key] = value
    path = request.app.state.settings.config_file
    with _config_lock:
        raw, _ = read_config(path)
        if hashlib.sha256(raw).hexdigest() != payload.expected_revision:
            raise HTTPException(409, "配置文件已改变，请重新读取后保存。")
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
        return {**settings_view(request), "restart_required": bool(updates),
                "updated_keys": list(updates), "message": "已保存配置文件；需由维护人员重启唯一服务后生效。"}
