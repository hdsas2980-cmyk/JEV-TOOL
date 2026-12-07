"""Allowlisted desktop errors. Never forward arbitrary exception/driver text."""
from fastapi import HTTPException

_CODES = {
    "请先正常停止当前实例，再切换版本或配置；不会强制结束。": "service_must_stop",
    "数据目录被其他/漂移实例占用；拒绝切换或重复启动。": "instance_occupied",
    "配置文件已改变，请重新读取后保存。": "settings_changed",
    "配置已变化，请重新读取。": "settings_changed",
    "开发环境只能监听本机回环地址。": "development_loopback_only",
    "端口已分配给另一个运行配置。": "port_assigned",
}


def desktop_error(error):
    detail = error.detail if isinstance(error, HTTPException) else None
    code = _CODES.get(detail) if isinstance(detail, str) else None
    if code is None and isinstance(error, HTTPException) and error.status_code == 422:
        code = "settings_invalid"
    return {"ok": False, "error_code": code or "operation_failed"}
