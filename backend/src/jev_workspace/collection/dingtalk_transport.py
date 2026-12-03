"""Fixed-origin, bounded transport for generic collection's DingTalk adapter.

The legacy attendance client retains its configured transport. This callable is
injected only by collection Resources; it never uses environment proxies, follows
redirects, or accepts caller-supplied URLs. Preview retains its tighter 2-call cap.
"""
import json
import math
import time
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from ..core.integrations.dingtalk.basic import DingTalkCancelled
from ..core.integrations.dingtalk.errors import DingTalkApiError

MAX_BYTES = 2 * 1024 * 1024
READ_ROUTES = frozenset({('GET', '/gettoken'), ('POST', '/attendance/list'),
                        ('POST', '/topapi/v2/department/get'),
                        ('POST', '/topapi/v2/department/listsub'),
                        ('POST', '/topapi/v2/user/list')})


def invalid_constant(_):
    raise ValueError('Invalid JSON constant')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never include Location, the original query/token, or provider HTML.
        if fp is not None:
            fp.close()
        raise DingTalkApiError(kind='redirect')


class CollectionTransport:
    def __init__(self, *, cancel_event=None):
        self.cancel_event = cancel_event
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def checkpoint(self, deadline):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise DingTalkCancelled()
        if time.monotonic() >= deadline:
            raise DingTalkApiError(kind='network')

    def __call__(self, method, path, payload, timeout):
        if (method, path) not in READ_ROUTES:
            raise DingTalkApiError(kind='protocol')
        seconds = float(timeout)
        if not math.isfinite(seconds) or seconds <= 0:
            raise DingTalkApiError(kind='network')
        deadline = time.monotonic() + min(seconds, 30)
        self.checkpoint(deadline)
        data = dict(payload or {})
        query = dict(data.pop('__query__', {}) or {})
        body = None
        if method == 'GET':
            query.update(data)
        else:
            body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        url = 'https://oapi.dingtalk.com' + path
        if query:
            url += '?' + urlencode(query)
        request = Request(url, data=body, method=method,
                          headers={'Accept': 'application/json', 'Content-Type': 'application/json'})
        try:
            with self.opener.open(request, timeout=min(seconds, 8)) as response:
                length = response.headers.get('Content-Length', '')
                if length and not length.isdecimal():
                    raise DingTalkApiError(kind='protocol')
                if length and (len(length) > 10 or int(length) > MAX_BYTES):
                    raise DingTalkApiError(kind='response_limit')
                chunks, size = [], 0
                while True:
                    self.checkpoint(deadline)
                    chunk = response.read1(min(16384, MAX_BYTES + 1 - size))
                    self.checkpoint(deadline)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise DingTalkApiError(kind='response_limit')
                    chunks.append(chunk)
                if length and size != int(length):
                    raise DingTalkApiError(kind='protocol')
            result = json.loads(b''.join(chunks), parse_constant=invalid_constant)
            if not isinstance(result, dict):
                raise DingTalkApiError(kind='protocol')
            self.checkpoint(deadline)
            return result
        except HTTPError as error:
            error.close()
            raise DingTalkApiError(kind='rate_limit' if error.code == 429 else 'http') from None
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise DingTalkApiError(kind='protocol') from None
        except (URLError, OSError, HTTPException):
            raise DingTalkApiError(kind='network') from None
