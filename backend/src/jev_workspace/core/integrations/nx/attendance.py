"""Optional outbound adapter from Jev's attendance cache to NX WebAPI."""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class NxAttendanceConfigurationError(RuntimeError):
    """NX attendance import has not been provisioned yet."""


class NxAttendanceClient:
    def __init__(
        self,
        *,
        base_url: str,
        path: str = "/api/attendance/records/import",
        token: str = "",
        auth_header: str = "Authorization",
        timeout_seconds: float = 15.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.path = path if path.startswith("/") else "/" + path
        self.token = token.strip()
        self.auth_header = auth_header.strip() or "Authorization"
        self.timeout_seconds = max(float(timeout_seconds), 1.0)

    @classmethod
    def from_environment(cls) -> NxAttendanceClient | None:
        base_url = os.getenv("JEV_NX_ATTENDANCE_BASE_URL", "").strip()
        if not base_url:
            return None
        return cls(
            base_url=base_url,
            path=os.getenv("JEV_NX_ATTENDANCE_IMPORT_PATH", "/api/attendance/records/import"),
            token=os.getenv("JEV_NX_ATTENDANCE_API_TOKEN", ""),
            auth_header=os.getenv("JEV_NX_ATTENDANCE_AUTH_HEADER", "Authorization"),
            timeout_seconds=float(os.getenv("JEV_NX_ATTENDANCE_TIMEOUT_SECONDS", "15")),
        )

    def import_records(self, *, batch_id: str, records: Iterable[dict[str, Any]]) -> dict[str, Any]:
        if not self.token:
            raise NxAttendanceConfigurationError(
                "已配置 NX 地址但未配置 JEV_NX_ATTENDANCE_API_TOKEN。"
            )
        payload = {
            "source": "dingtalk",
            "sync_batch_id": batch_id,
            "records": list(records),
        }
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        headers[self.auth_header] = (
            f"Bearer {self.token}" if self.auth_header.lower() == "authorization" else self.token
        )
        request = Request(
            f"{self.base_url}{self.path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except HTTPError as error:
            raise RuntimeError(f"NX 考勤入库接口 HTTP {error.code}。") from None
        except (URLError, TimeoutError) as error:
            raise RuntimeError(f"NX 考勤入库接口请求失败：{type(error).__name__}。") from None
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {"raw": raw[:500]}
        return parsed if isinstance(parsed, dict) else {"data": parsed}
