"""Isolated allowlist. No changes to the attendance client's read-only transport."""
import json
import time
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

from ..core.integrations.dingtalk.errors import DingTalkApiError
from .dingtalk_transport import MAX_BYTES, CollectionTransport, invalid_constant

DEPARTMENT = "/topapi/v2/department/get"
CHILDREN = "/topapi/v2/department/listsub"
MEMBERS = "/topapi/v2/user/list"
USER = "/topapi/v2/user/get"
ON_JOB = "/topapi/smartwork/hrm/employee/queryonjob"
DEPARTMENT_UPDATE = "/topapi/v2/department/update"
USER_UPDATE = "/topapi/v2/user/update"
OAUTH = "/v1.0/oauth2/accessToken"
DISMISSED = "/v1.0/hrm/employees/dismissions"


class Deadline:
    def __init__(self, seconds):
        self.end = time.monotonic() + seconds

    def is_set(self):
        return time.monotonic() >= self.end

    def wait(self, seconds):
        time.sleep(max(0, min(seconds, self.end - time.monotonic())))
        return self.is_set()


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError()
    return result


class AdminTransport(CollectionTransport):
    def __init__(self, deadline, before_write=None):
        super().__init__(cancel_event=deadline)
        self.before_write = before_write

    def __call__(self, method, path, payload, timeout):
        self.checkpoint(self.cancel_event.end)
        if (method, path) in {("GET", "/gettoken"), ("POST", DEPARTMENT), ("POST", CHILDREN), ("POST", MEMBERS)}:
            return super().__call__(method, path, payload, timeout)
        data = dict(payload)
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        write = path in {DEPARTMENT_UPDATE, USER_UPDATE}
        if method == "POST" and (path in {USER, ON_JOB} or (write and self.before_write)):
            url = "https://oapi.dingtalk.com" + path + "?" + urlencode(data.pop("__query__"))
        elif method == "POST" and path == OAUTH:
            url = "https://api.dingtalk.com" + OAUTH
        elif method == "GET" and path == DISMISSED:
            headers["x-acs-dingtalk-access-token"] = data.pop("accessToken")
            url = "https://api.dingtalk.com" + DISMISSED + "?" + urlencode(data)
        else:
            raise DingTalkApiError(kind="protocol")
        body = json.dumps(data, allow_nan=False).encode() if method == "POST" else None
        request = Request(url, data=body, headers=headers, method=method)
        if write:
            self.before_write()
        deadline = min(self.cancel_event.end, time.monotonic() + timeout)
        self.checkpoint(deadline)
        try:
            with self.opener.open(request, timeout=min(8, deadline - time.monotonic())) as response:
                length = response.headers.get("Content-Length")
                if length is not None and (not length.isdecimal() or int(length) > MAX_BYTES):
                    raise DingTalkApiError(kind="response_limit")
                buf = bytearray()
                while True:
                    self.checkpoint(deadline)
                    chunk = response.read1(min(16384, MAX_BYTES + 1 - len(buf)))
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if len(buf) > MAX_BYTES:
                        raise DingTalkApiError(kind="response_limit")
                if length is not None and len(buf) != int(length):
                    raise ValueError()
            result = json.loads(buf, object_pairs_hook=unique_fields, parse_constant=invalid_constant)
            if not isinstance(result, dict):
                raise DingTalkApiError(kind="protocol")
            return result
        except HTTPError as error:
            error.close()
            raise DingTalkApiError(kind="rate_limit" if error.code == 429 else "http") from None
        except (ValueError, RecursionError):
            raise DingTalkApiError(kind="protocol") from None
        except (OSError, URLError, HTTPException):
            raise DingTalkApiError(kind="network") from None
