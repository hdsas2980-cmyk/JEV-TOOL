"""Private read-only stdio session for desktop hosts; never a network API.

A host starts one owned helper and closes its stdin on exit. Only snapshots are
allowed here; writes continue through the revision-checked desktop controller.
The installation root is fixed at process launch and cannot be supplied by a page.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TextIO

ACTIONS = frozenset({"settings", "module-settings", "data-status", "status"})
REQUEST_LIMIT = 4096
RESPONSE_LIMIT = 2 * 1024 * 1024


def serve(root: Path, source: TextIO, destination: TextIO, *, dispatch=None) -> int:
    root = root.resolve(strict=True)
    if not (root / "jev.env").is_file():
        raise ValueError("本机配置文件不存在。")
    if dispatch is None:
        from .desktop_host import HostController
        controller = HostController(root)
        dispatch = lambda _root, action: controller.dispatch(action)
    while True:
        raw = source.readline(REQUEST_LIMIT + 1)
        if not raw:
            return 0
        # A partial oversized line cannot be resynchronized safely. Stop this
        # helper only, leaving the business Runtime and other applications alone.
        if len(raw.encode("utf-8")) > REQUEST_LIMIT or not raw.endswith("\n"):
            _write(destination, {"id": None, "ok": False, "error": "本机读取请求过长或未完整结束。"})
            return 2
        identifier = None
        try:
            request = json.loads(raw, object_pairs_hook=_unique_object)
            if not isinstance(request, dict) or set(request) != {"id", "action"}:
                raise ValueError()
            identifier = request["id"]
            if type(identifier) is not int or not 1 <= identifier <= 2147483647:
                identifier = None
                raise ValueError()
            if not isinstance(request["action"], str) or request["action"] not in ACTIONS:
                raise ValueError()
            result = dispatch(root, request["action"])
            response = {"id": identifier, "ok": True, "result": result}
            encoded = json.dumps(response, ensure_ascii=False, allow_nan=False)
            if len(encoded.encode("utf-8")) > RESPONSE_LIMIT:
                raise ValueError()
        except Exception:  # noqa: BLE001 - never echo arbitrary errors, payload or credentials
            response = {"id": identifier, "ok": False, "error": "本机读取失败，请检查配置或刷新重试。"}
        _write(destination, response)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError()
        result[key] = value
    return result


def _write(destination, response):
    destination.write(json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n")
    destination.flush()
