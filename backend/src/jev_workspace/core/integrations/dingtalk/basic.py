"""DingTalk basic server API client used by the attendance collector.

The client is deliberately transport-injectable. Production requests are disabled until
the operator provisions the official basic-app credentials; tests can use a fake client
without contacting DingTalk.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .errors import DingTalkApiError, numeric_code, response_error


class DingTalkConfigurationError(RuntimeError):
    """The official basic application is not configured."""


class DingTalkCancelled(Exception):
    """The caller cancelled this client; not an API failure or retry signal."""


class DingTalkBasicClient:
    """Minimal legacy-basic API adapter for people and attendance facts."""

    def __init__(
        self,
        *,
        app_key: str = "",
        app_secret: str = "",
        base_url: str = "https://oapi.dingtalk.com",
        root_department_id: str = "1",
        timeout_seconds: float = 15.0,
        page_size: int = 50,
        max_pages: int = 1000,
        access_token: str = "",
        qps_interval_seconds: float = 0.2,
        max_retry: int = 5,
        backoff_base_seconds: float = 2.0,
        backoff_max_seconds: float = 60.0,
        transport: Callable[[str, str, dict[str, Any] | None, float], dict[str, Any]] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self.app_key = app_key.strip()
        self.app_secret = app_secret.strip()
        self.base_url = base_url.rstrip("/")
        self.root_department_id = root_department_id.strip() or "1"
        self.timeout_seconds = max(float(timeout_seconds), 1.0)
        self.page_size = min(max(int(page_size), 1), 100)
        self.max_pages = min(max(int(max_pages), 1), 5000)
        self.qps_interval_seconds = max(float(qps_interval_seconds), 0.0)
        self.max_retry = min(max(int(max_retry), 0), 10)
        self.backoff_base_seconds = max(float(backoff_base_seconds), 0.0)
        self.backoff_max_seconds = max(float(backoff_max_seconds), self.backoff_base_seconds)
        self._configured_access_token = access_token.strip()
        self._access_token_value = self._configured_access_token
        self._access_token_expires_at = float("inf") if access_token else 0.0
        self._access_token_lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._last_request_at = 0.0
        self._transport = transport or self._request_json
        # Per-run only: legacy clients without an event retain their behavior.
        self._cancel_event = cancel_event

    @classmethod
    def from_environment(cls) -> DingTalkBasicClient:
        return cls(
            app_key=_first_environment_value(
                "JEV_DINGTALK_APP_KEY", "DINGTALK_CLIENT_ID", "DINGTALK_APP_KEY"
            ),
            app_secret=_first_environment_value(
                "JEV_DINGTALK_APP_SECRET", "DINGTALK_CLIENT_SECRET", "DINGTALK_APP_SECRET"
            ),
            base_url=os.getenv("JEV_DINGTALK_BASE_URL", "https://oapi.dingtalk.com"),
            root_department_id=os.getenv("JEV_DINGTALK_ROOT_DEPARTMENT_ID", "1"),
            timeout_seconds=float(os.getenv("JEV_DINGTALK_TIMEOUT_SECONDS", "15")),
            page_size=int(os.getenv("JEV_DINGTALK_PAGE_SIZE", "50")),
            max_pages=int(os.getenv("JEV_DINGTALK_MAX_PAGES", "1000")),
            access_token=os.getenv("JEV_DINGTALK_ACCESS_TOKEN", ""),
            qps_interval_seconds=float(os.getenv("JEV_DINGTALK_QPS_INTERVAL_SECONDS", "0.2")),
            max_retry=int(os.getenv("JEV_DINGTALK_MAX_RETRY", "5")),
            backoff_base_seconds=float(os.getenv("JEV_DINGTALK_BACKOFF_BASE_SECONDS", "2")),
            backoff_max_seconds=float(os.getenv("JEV_DINGTALK_BACKOFF_MAX_SECONDS", "60")),
        )

    @property
    def configured(self) -> bool:
        return bool(self._configured_access_token or (self.app_key and self.app_secret))

    def fetch_people(self) -> list[dict[str, Any]]:
        self._check_cancelled()
        self._require_configured()
        departments = self._fetch_department_tree(self.root_department_id)
        department_ids = {str(item["dept_id"]) for item in departments}
        if not department_ids:
            department_ids.add(self.root_department_id)
        by_userid: dict[str, dict[str, Any]] = {}
        for department_id in sorted(department_ids):
            for person in self._list_department_users(department_id):
                userid = str(person.get("ding_userid") or "").strip()
                if not userid:
                    continue
                previous = by_userid.get(userid)
                if previous is None:
                    by_userid[userid] = person
                else:
                    previous["department_ids"] = sorted(
                        set(previous.get("department_ids", []))
                        | set(person.get("department_ids", []))
                    )
                    if not previous.get("position") and person.get("position"):
                        previous["position"] = person["position"]

        return list(by_userid.values())

    def _fetch_department_tree(self, root_id: str) -> list[dict[str, Any]]:
        root_response = self._call_with_backoff("POST", "/topapi/v2/department/get", {"dept_id": root_id})
        root_result = root_response.get("result")
        if not isinstance(root_result, dict):
            raise DingTalkApiError(kind="protocol")
        root = {
            "dept_id": str(root_id),
            "name": root_result.get("name") or root_result.get("dept_name") or "根部门",
            "parent_id": root_result.get("parent_id"),
        }
        departments = [root]
        seen = {str(root_id)}
        queue = [str(root_id)]
        while queue:
            department = queue.pop(0)
            response = self._call_with_backoff("POST", "/topapi/v2/department/listsub", {"dept_id": department})
            children = response.get("result")
            if not isinstance(children, list):
                raise DingTalkApiError(kind="protocol")
            for item in children:
                if not isinstance(item, dict):
                    raise DingTalkApiError(kind="protocol")
                department_id = str(item.get("dept_id") or item.get("id") or "").strip()
                if not department_id:
                    raise DingTalkApiError(kind="protocol")
                if department_id in seen:
                    continue
                seen.add(department_id)
                departments.append(
                    {
                        "dept_id": department_id,
                        "name": item.get("name"),
                        "parent_id": item.get("parent_id") or department,
                    }
                )
                queue.append(department_id)
        return departments

    def _list_department_users(self, department_id: str) -> list[dict[str, Any]]:
        users: list[dict[str, Any]] = []
        seen_cursors: set[int] = set()
        cursor = 0
        for _ in range(self.max_pages):
            if cursor in seen_cursors:
                raise DingTalkApiError(kind="pagination")
            seen_cursors.add(cursor)
            response = self._call_with_backoff(
                "POST",
                "/topapi/v2/user/list",
                {"dept_id": department_id, "cursor": cursor, "size": min(self.page_size, 100), "order_field": "modify_desc"},
            )
            result = response.get("result")
            if not isinstance(result, dict) or not isinstance(result.get("list"), list) or type(result.get("has_more", False)) is not bool:
                raise DingTalkApiError(kind="protocol")
            for user in result["list"]:
                if not isinstance(user, dict) or not isinstance(user.get("userid"), str) or not user["userid"].strip():
                    raise DingTalkApiError(kind="protocol")
                user_department_ids = user.get("dept_id_list")
                if not isinstance(user_department_ids, list):
                    user_department_ids = [department_id]
                users.append(
                    {
                        "ding_userid": str(user.get("userid") or ""),
                        "name": user.get("name"),
                        "mobile": user.get("mobile"),
                        "job_number": user.get("jobnumber") or user.get("job_number"),
                        "position": user.get("title"),
                        "active": user.get("active", True) is not False,
                        "status_source": "dingtalk_basic",
                        "department_ids": [str(item) for item in user_department_ids if item is not None],
                        "source_updated_at": user.get("updated_at"),
                        "payload": user,
                    }
                )
            if not result.get("has_more"):
                break
            next_cursor = result.get("next_cursor")
            if isinstance(next_cursor, str) and next_cursor.isascii() and next_cursor.isdecimal() and len(next_cursor) <= 20:
                next_cursor = int(next_cursor)
            if type(next_cursor) is not int or next_cursor < 0 or not result["list"]:
                raise DingTalkApiError(kind="pagination")
            cursor = next_cursor
        else:
            raise DingTalkApiError(kind="pagination")
        return users

    def fetch_attendance(
        self,
        work_date_from: date,
        work_date_to: date,
        userids: Iterable[str],
    ) -> list[dict[str, Any]]:
        self._check_cancelled()
        self._require_configured()
        if work_date_to < work_date_from:
            raise ValueError("work_date_to 不能早于 work_date_from。")
        if work_date_to - work_date_from > timedelta(days=6):
            raise ValueError("钉钉 attendance/list 单次日期范围不得超过 7 天。")
        normalized_users = sorted({str(userid).strip() for userid in userids if str(userid).strip()})
        if not normalized_users:
            return []
        records: list[dict[str, Any]] = []
        for offset in range(0, len(normalized_users), 50):
            user_batch = normalized_users[offset : offset + 50]
            page_offset = 0
            for _ in range(self.max_pages):
                response = self._call_with_backoff(
                    "POST",
                    "/attendance/list",
                    {
                        "workDateFrom": _dingtalk_datetime(work_date_from),
                        "workDateTo": f"{work_date_to.isoformat()} 23:59:59",
                        "userIdList": user_batch,
                        "offset": page_offset,
                        "limit": 50,
                    },
                )
                page = response.get("recordresult", response.get("recordResult"))
                more = response.get("hasMore", False)
                if not isinstance(page, list) or type(more) is not bool or any(not isinstance(item, dict) for item in page):
                    raise DingTalkApiError(kind="protocol")
                if more and not page:
                    raise DingTalkApiError(kind="pagination")
                records.extend(_normalize_attendance_record(item) for item in page)
                if not more:
                    break
                page_offset += 50
            else:
                raise DingTalkApiError(kind="pagination")
        return records

    def _call(self, method: str, path: str, payload: dict[str, Any], *, refresh_invalid_token=True) -> dict[str, Any]:
        # These POSTs are reads. Never replay an arbitrary future write endpoint.
        read_paths = {"/attendance/list", "/topapi/v2/department/get",
                      "/topapi/v2/department/listsub", "/topapi/v2/user/list"}
        for attempt in range(2):
            token = self._get_access_token()
            response = self._request_transport(method, path, {**payload, "__query__": {"access_token": token}})
            error = response_error(response)
            if error is None:
                return response
            if (attempt == 0 and refresh_invalid_token and error.kind == "token"
                    and path in read_paths and not self._configured_access_token
                    and self.app_key and self.app_secret):
                self._check_cancelled()
                with self._access_token_lock:
                    # A concurrent request may already have refreshed this token.
                    if self._access_token_value == token:
                        self._access_token_value = ""
                        self._access_token_expires_at = 0
                continue
            raise error
        raise AssertionError("unreachable")

    def _call_with_backoff(self, method: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(self.max_retry + 1):
            try:
                return self._call(method, path, payload)
            except DingTalkApiError as error:
                retries = min(self.max_retry, 3) if error.kind == "busy" else self.max_retry
                if attempt >= retries or not error.retryable:
                    raise
                wait = min(self.backoff_base_seconds * (2**attempt), self.backoff_max_seconds)
                self._wait(wait)
        raise AssertionError("unreachable")

    def _get_access_token(self) -> str:
        if self._configured_access_token:
            return self._configured_access_token
        with self._access_token_lock:
            if self._access_token_value and time.time() < self._access_token_expires_at - 60:
                return self._access_token_value
            response = self._request_transport(
                "GET", "/gettoken", {"appkey": self.app_key, "appsecret": self.app_secret}
            )
            error = response_error(response, token_endpoint=True)
            if error:
                raise error
            token = response.get("access_token")
            expires = numeric_code(response.get("expires_in", 7200))
            if not isinstance(token, str) or not token.strip() or expires is None or expires <= 0:
                raise DingTalkApiError(kind="protocol")
            token = token.strip()
            self._access_token_value = token
            self._access_token_expires_at = time.time() + int(expires)
            return token

    def _require_configured(self) -> None:
        if not self.configured:
            raise DingTalkConfigurationError(
                "未配置钉钉基础应用。请设置 JEV_DINGTALK_APP_KEY 与 "
                "JEV_DINGTALK_APP_SECRET，或仅用于测试配置 JEV_DINGTALK_ACCESS_TOKEN。"
            )

    def _request_json(
        self, method: str, path: str, payload: dict[str, Any] | None, timeout: float
    ) -> dict[str, Any]:
        payload = payload or {}
        query = dict(payload.get("__query__") or {})
        body_payload = {key: value for key, value in payload.items() if key != "__query__"}
        url = f"{self.base_url}{path}"
        if query:
            url += "?" + urlencode(query)
        body = None
        headers = {"Accept": "application/json"}
        if method.upper() == "POST":
            body = json.dumps(body_payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        else:
            query = {**query, **body_payload}
            url = f"{self.base_url}{path}"
            if query:
                url += "?" + urlencode(query)
        request = Request(url, data=body, headers=headers, method=method.upper())
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            raise DingTalkApiError(kind="rate_limit" if error.code == 429 else "http") from None
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise DingTalkApiError(kind="protocol") from None
        except (URLError, TimeoutError):
            raise DingTalkApiError(kind="network") from None

    def _request_transport(
        self, method: str, path: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Serialize all DingTalk calls and enforce the configured minimum interval."""
        self._check_cancelled()
        with self._request_lock:
            self._check_cancelled()
            wait = self.qps_interval_seconds - (time.monotonic() - self._last_request_at)
            if wait > 0:
                self._wait(wait)
            self._check_cancelled()
            try:
                response = self._transport(method, path, payload, self.timeout_seconds)
            except Exception:
                self._check_cancelled()
                raise
            self._last_request_at = time.monotonic()
            # Finish the in-flight request, but never fetch another page after stop.
            self._check_cancelled()
            return response

    def _check_cancelled(self) -> None:
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise DingTalkCancelled()

    def _wait(self, seconds: float) -> None:
        if self._cancel_event is None:
            time.sleep(seconds)
        elif self._cancel_event.wait(seconds):
            raise DingTalkCancelled()


def _dingtalk_datetime(value: date) -> str:
    return datetime(value.year, value.month, value.day).strftime("%Y-%m-%d %H:%M:%S")


def _normalize_attendance_record(item: dict[str, Any]) -> dict[str, Any]:
    userid = item.get("userId") or item.get("userid") or item.get("user_id") or ""
    check_time = (
        item.get("userCheckTime")
        or item.get("checkTime")
        or item.get("check_time")
        or item.get("workDate")
    )
    work_date = item.get("workDate") or item.get("work_date")
    work_date = _normalize_work_date(work_date)
    source_id = item.get("recordId") or item.get("id") or item.get("record_id")
    return {
        "ding_userid": str(userid),
        "source_record_id": str(source_id) if source_id is not None else "",
        "work_date": work_date,
        "check_time": check_time,
        "source_updated_at": item.get("updateTime") or item.get("updated_at"),
        "payload": item,
    }


def _normalize_work_date(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, str) and len(value) >= 10 and value[:4].isdigit() and value[4] == "-":
        return value[:10]
    try:
        timestamp = float(value)
    except (TypeError, ValueError):
        return str(value)[:10]
    if timestamp > 1e11:
        return datetime.fromtimestamp(
            (timestamp + 8 * 3600 * 1000) / 1000, tz=UTC
        ).date().isoformat()
    return str(value)[:10]


def _first_environment_value(*names: str) -> str:
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return ""
