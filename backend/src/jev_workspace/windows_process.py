"""Windows TCP owner discovery and handle-bound termination; no shell or name-wide kill."""
from __future__ import annotations

import ctypes
import socket
from ctypes import wintypes


def tcp_listeners(port: int) -> list[dict]:
    api = ctypes.WinDLL("iphlpapi", use_last_error=True)
    api.GetExtendedTcpTable.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD),
                                       wintypes.BOOL, wintypes.ULONG, ctypes.c_int, wintypes.ULONG]
    api.GetExtendedTcpTable.restype = wintypes.DWORD
    result = []
    for family, row_size, address_offset, address_size, port_offset, pid_offset in (
        (socket.AF_INET, 24, 4, 4, 8, 20),
        (socket.AF_INET6, 56, 0, 16, 20, 52),
    ):
        size = wintypes.DWORD(0)
        status = api.GetExtendedTcpTable(None, ctypes.byref(size), False, family, 3, 0)
        if status not in (0, 122):
            raise OSError(status, "无法查询本机TCP端口进程")
        for _ in range(4):
            buffer = ctypes.create_string_buffer(max(size.value, 4))
            status = api.GetExtendedTcpTable(buffer, ctypes.byref(size), False, family, 3, 0)
            if status != 122:
                break
        if status:
            raise OSError(status, "无法查询本机TCP端口进程")
        count = int.from_bytes(buffer.raw[:4], "little")
        if 4 + count * row_size > len(buffer):
            raise OSError("TCP进程表长度无效")
        for index in range(count):
            row = buffer.raw[4 + index * row_size:4 + (index + 1) * row_size]
            local_port = int.from_bytes(row[port_offset:port_offset + 2], "big")
            if local_port == port:
                result.append({"pid": int.from_bytes(row[pid_offset:pid_offset + 4], "little"),
                               "host": socket.inet_ntop(family, row[address_offset:address_offset + address_size]),
                               "port": port})
    return result


def terminate_exact(pid: int, identity: dict, timeout: float) -> None:
    """Validate creation time and image on the SAME handle that will be terminated."""
    from pathlib import Path

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    handle = kernel.OpenProcess(0x1000 | 0x100000 | 1, False, pid)
    if not handle:
        raise OSError(ctypes.get_last_error(), "无法打开目标进程，请检查权限或重新查询状态")
    try:
        image, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
        created, exited, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
        if not kernel.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(size)) or not kernel.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel_time), ctypes.byref(user_time)
        ):
            raise OSError("无法重新核验进程身份，未结束进程")
        actual = {"executable": str(Path(image.value).resolve()),
                  "created": str((created.dwHighDateTime << 32) | created.dwLowDateTime)}
        if actual != identity:
            raise OSError("进程身份已变化，未结束进程，请重新查询状态")
        if not kernel.TerminateProcess(handle, 1):
            raise OSError(ctypes.get_last_error(), "强制结束失败，请检查Windows权限")
        if kernel.WaitForSingleObject(handle, int(timeout * 1000)) != 0:
            raise OSError("已发送强制结束请求，但进程尚未退出，禁止重复启动")
    finally:
        kernel.CloseHandle(handle)
