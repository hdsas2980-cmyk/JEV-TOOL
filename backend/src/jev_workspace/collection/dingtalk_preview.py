"""Bounded, admin-requested source preview. No record or credential persistence."""
import json
import time
from datetime import UTC, date, datetime
from threading import Lock
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pydantic import Field

from ..collection_store import COLUMNS, CollectionStore
from ..core.integrations.dingtalk.basic import _normalize_attendance_record
from .activity import activity
from .contracts import Contract, Ref
from .repository import CollectionConflict

MAX_BYTES = 262144
MAX_RECORDS = 5
_preview_lock = Lock()


class PreviewRequest(Contract):
    expected_revision: int = Field(ge=0, strict=True)
    application_ref: Ref
    user_id: str = Field(min_length=1, max_length=128, pattern=r"^[^\s,，\x00-\x1f\x7f]+$")
    work_date: date
    confirm: bool = Field(default=False, strict=True)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("预览不接受重定向。")


class PreviewTransport:
    """Fixed official origin, two requests, no redirects/retries, bounded body/time."""
    def __init__(self):
        self.deadline = time.monotonic() + 20
        self.calls = 0
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def __call__(self, method, path, payload, timeout):
        if (method, path) not in {("GET", "/gettoken"), ("POST", "/attendance/list")} or self.calls >= 2:
            raise ValueError("预览请求超出范围。")
        self.calls += 1
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("预览超时。")
        data = dict(payload or {})
        query = data.pop("__query__", {})
        body = None
        if method == "GET":
            query = {**query, **data}
        else:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        url = "https://oapi.dingtalk.com" + path + "?" + urlencode(query)
        req = Request(url, data=body, method=method,
                      headers={"Accept": "application/json", "Content-Type": "application/json"})
        # read1 performs at most one buffered network read. A slow peer cannot keep
        # an unbounded read(size) alive; each iteration checks the total deadline.
        with self.opener.open(req, timeout=min(float(timeout), remaining, 8)) as response:
            chunks, size = [], 0
            while True:
                if time.monotonic() >= self.deadline:
                    raise ValueError("预览超时。")
                chunk = response.read1(min(16384, MAX_BYTES + 1 - size))
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("预览响应过大。")
                chunks.append(chunk)
        result = json.loads(b"".join(chunks))
        if not isinstance(result, dict):
            raise TypeError("预览响应不是对象。")
        return result


def masked_fields(record):
    """Do not echo scalar data, IDs, timestamps, hashes, payload JSON or nested keys."""
    def masked(value):
        if value is None:
            return None
        kind = "boolean" if isinstance(value, bool) else "number" if isinstance(value, (int, float)) else "object" if isinstance(value, dict) else "array" if isinstance(value, list) else "text"
        return "<已脱敏:" + kind + ">"
    return {key: masked(value) for key, value in record.items()}


def preview(resources, body):
    if not body.confirm:
        raise ValueError("请确认读取指定人员的一天考勤样例；预览不写入任何采集记录。")
    if not _preview_lock.acquire(blocking=False):
        raise CollectionConflict("已有钉钉预览请求，请稍后再试。")
    try:
        with activity.work("collection"):
            state = resources.read()
            if state["revision"] != body.expected_revision:
                raise CollectionConflict("应用配置已变化，请重新打开预览。")
            client = resources.application_client(body.application_ref, transport=PreviewTransport())
            try:
                client._get_access_token()
            except Exception:  # noqa: BLE001 - source errors may contain credentials or personal records
                raise ValueError("应用授权验证失败；请核对凭据与网络，未读取考勤。") from None
            try:
                # Single person, one day, first page only. Do not fetch_people or
                # fetch_attendance: those methods intentionally traverse all pages.
                result = client._call("POST", "/attendance/list", {
                    "workDateFrom": body.work_date.isoformat() + " 00:00:00",
                    "workDateTo": body.work_date.isoformat() + " 23:59:59",
                    "userIdList": [body.user_id], "offset": 0, "limit": MAX_RECORDS,
                }, refresh_invalid_token=False)
            except Exception:  # noqa: BLE001 - source errors may contain credentials or personal records
                raise ValueError("考勤接口读取失败；应用令牌已获取，请核对考勤权限、人员范围、限流与网络。") from None
            try:
                page = result.get("recordresult", result.get("recordResult"))
                if not isinstance(page, list) or len(page) > MAX_RECORDS or not isinstance(result.get("hasMore", False), bool):
                    raise ValueError()
                samples = []
                known = set(COLUMNS) | {"userid", "user_id", "checkTime", "check_time", "work_date", "record_id", "updateTime", "updated_at"}
                for raw in page:
                    if not isinstance(raw, dict):
                        raise TypeError()
                    normalized = _normalize_attendance_record(raw)
                    if normalized["ding_userid"] != body.user_id:
                        raise ValueError("响应人员不匹配。")
                    target = CollectionStore.record(normalized, "preview-only", datetime.now(UTC).isoformat())
                    samples.append({"source": masked_fields({k:v for k,v in raw.items() if k in known}),
                                    "parsed": masked_fields(normalized), "target": masked_fields(target),
                                    "omitted_source_fields": len(set(raw) - known)})
            except Exception:  # noqa: BLE001 - source errors may contain credentials or personal records
                raise ValueError("考勤响应不符合固定记录契约或预览上限；未保存记录。") from None
            if resources.read()["revision"] != body.expected_revision:
                raise CollectionConflict("预览期间配置已变化，结果已丢弃；请重新打开预览。")
            return {"record_count": len(samples), "samples": samples, "has_more": result.get("hasMore", False),
                    "persisted": False, "network_used": True, "target_verified": False,
                    "message": "仅验证指定人员一天的首批样例；全部值已脱敏。未发现人员、未遍历分页、未连接目标库。空结果不证明人员范围或完整权限正确。"}
    finally:
        _preview_lock.release()
