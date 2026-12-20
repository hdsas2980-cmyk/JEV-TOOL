"""Allowlisted desktop errors. Never forward arbitrary exception/driver text."""
from fastapi import HTTPException

from .releases.store import ReleaseError

_CODES = {
    'identity_key_unavailable': 'identity_key_unavailable',
    'identity_file_invalid': 'identity_file_invalid',
    "请先正常停止当前实例，再切换版本或配置；不会强制结束。": "service_must_stop",
    "数据目录被其他/漂移实例占用；拒绝切换或重复启动。": "instance_occupied",
    "配置文件已改变，请重新读取后保存。": "settings_changed",
    "运行配置hash漂移；请核对并显式接纳变更，未启动或切换。": "settings_changed",
    "配置已变化，请重新读取。": "settings_changed",
    "配置已变化，请重新读取并核对后再接纳。": "settings_changed",
    "配置在核对后已变化，请重新读取并确认。": "settings_changed",
    "配置在核对期间已变化，未接纳。": "settings_changed",
    "监听地址或端口无效。": "settings_invalid",
    "监听地址必须为IP地址或localhost。": "settings_invalid",
    "受管端口必须位于1024到65535之间。": "settings_invalid",
    "运行配置未通过登录与部署安全校验，未修改。": "settings_invalid",
    "配置违反受管安装合同（端口/身份/调度/写入）；未自动修正。": "settings_invalid",
    "运行配置试图覆盖代码/前端/数据库身份，拒绝漂移。": "config_identity",
    "运行配置含重复键，拒绝不明确的覆盖。": "config_duplicate",
    "开发环境只能监听本机回环地址。": "development_loopback_only",
    "端口已分配给另一个运行配置。": "port_assigned",
}


def desktop_error(error):
    detail = error.detail if isinstance(error, HTTPException) else None
    if isinstance(error, ReleaseError):
        detail = str(error)
        if isinstance(error.__cause__, HTTPException) and error.__cause__.detail == "开发环境只能监听本机回环地址。":
            detail = error.__cause__.detail
    code = _CODES.get(detail) if isinstance(detail, str) else None
    if code is None and isinstance(error, HTTPException) and error.status_code == 422:
        code = "settings_invalid"
    return {"ok": False, "error_code": code or "operation_failed"}
