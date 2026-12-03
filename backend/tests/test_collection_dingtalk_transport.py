"""Generic collection's actual transport boundary; no real DingTalk requests."""
import io
import json
from contextlib import contextmanager
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

from jev_workspace.collection import dingtalk_transport as module
from jev_workspace.collection.contracts import DingTalkSource
from jev_workspace.collection.dingtalk import collect
from jev_workspace.collection.resources import Resources
from jev_workspace.core.integrations.dingtalk.basic import (
    DingTalkBasicClient,
    DingTalkCancelled,
)
from jev_workspace.core.integrations.dingtalk.errors import DingTalkApiError
from jev_workspace.core.kingdee.storage import KingdeeStore


class Response(io.BytesIO):
    def __init__(self, data, headers=None):
        super().__init__(data); self.headers = headers or {}


class Opener:
    def __init__(self, result=None):
        self.seen = []; self.result = result if result is not None else b'{"ok":true}'
    def open(self, req, timeout):
        self.seen.append((req, timeout))
        if isinstance(self.result, Exception): raise self.result
        return self.result if isinstance(self.result, Response) else Response(self.result)


@contextmanager
def redirect_server():
    hits = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path; hits.append(path)
            if path.startswith('/redirect'):
                self.send_response(int(path.removeprefix('/redirect')))
                self.send_header('Location', '/destination?private=SyntheticSecret')
                self.end_headers()
            else:
                payload = b'{"ok":true}'
                self.send_response(200); self.send_header('Content-Length', str(len(payload)))
                self.end_headers(); self.wfile.write(payload)
        def log_message(self, *args): pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True); thread.start()
    try: yield 'http://127.0.0.1:'+str(server.server_port), hits
    finally: server.shutdown(); server.server_close(); thread.join(5)


def test_baseline_default_follows_redirect_but_collection_factory_blocks_it():
    with redirect_server() as (url, hits):
        legacy = DingTalkBasicClient(base_url=url)
        assert legacy._request_json('GET', '/redirect302', {}, 2) == {'ok':True}
        assert hits == ['/redirect302','/destination']
        hits.clear()
        transport = module.CollectionTransport()
        with pytest.raises(DingTalkApiError) as error:
            transport.opener.open(Request(url+'/redirect302'), timeout=2)
        assert hits == ['/redirect302']
        assert error.value.kind == 'redirect' and not error.value.retryable
        assert 'SyntheticSecret' not in str(error.value) and 'destination' not in str(error.value)


@pytest.mark.parametrize('code', [301,302,303,307,308])
def test_actual_redirect_receiver_never_reached(code):
    with redirect_server() as (url, hits):
        with pytest.raises(DingTalkApiError, match='拒绝跳转'):
            module.CollectionTransport().opener.open(Request(url+'/redirect'+str(code)), timeout=2)
        assert hits == ['/redirect'+str(code)]


@pytest.mark.parametrize('method,path', [('GET','https://evil.invalid'),('POST','//evil.invalid/path'),('GET','/attendance/list'),('POST','/gettoken'),('POST','/attendance/list?override=1'),('POST','/unknown/write')])
def test_only_fixed_known_read_routes_before_any_io(method,path):
    transport = module.CollectionTransport(); opener = Opener(); transport.opener = opener
    with pytest.raises(DingTalkApiError) as error: transport(method,path,{},2)
    assert error.value.kind == 'protocol' and not opener.seen


@pytest.mark.parametrize('method,path', sorted(module.READ_ROUTES))
def test_fixed_https_origin_correct_query_body_and_input_not_modified(method,path):
    transport = module.CollectionTransport(); opener = Opener(); transport.opener = opener
    payload = {'department_id': '1', '__query__': {'access_token':'SyntheticToken'}}
    original = json.dumps(payload)
    assert transport(method,path,payload,15) == {'ok':True}
    req, timeout = opener.seen[0]; url = urlsplit(req.full_url)
    assert (url.scheme,url.netloc,url.path)==('https','oapi.dingtalk.com',path)
    assert parse_qs(url.query)['access_token']==['SyntheticToken']
    assert 0 < timeout <= 8 and json.dumps(payload)==original
    if method=='POST': assert json.loads(req.data)=={'department_id':'1'}
    else: assert req.data is None and parse_qs(url.query)['department_id']==['1']


def test_environment_proxy_cannot_become_implicit_credential_destination(monkeypatch):
    monkeypatch.setenv('HTTPS_PROXY','http://127.0.0.1:9')
    transport=module.CollectionTransport()
    # Empty ProxyHandler is omitted by urllib's handler registry; no proxy_open handler remains.
    assert not any(hasattr(h,'proxy_open') for h in transport.opener.handlers)
    assert any(isinstance(h,module.NoRedirect) for h in transport.opener.handlers)


@pytest.mark.parametrize('declared', [False,True])
def test_response_size_limit_is_bounded_and_response_closed(declared):
    transport=module.CollectionTransport()
    response=Response(b'x'*(module.MAX_BYTES+1), {'Content-Length':str(module.MAX_BYTES+1)} if declared else {})
    transport.opener=Opener(response)
    with pytest.raises(DingTalkApiError) as error: transport('GET','/gettoken',{},2)
    assert error.value.kind=='response_limit' and not error.value.retryable and response.closed


@pytest.mark.parametrize('value', [b'not json SyntheticSecret',b'[]',b'null',b'"string"',b'\xff'])
def test_invalid_response_is_sanitized(value):
    transport=module.CollectionTransport();transport.opener=Opener(value)
    with pytest.raises(DingTalkApiError) as error: transport('GET','/gettoken',{},2)
    assert error.value.kind=='protocol' and 'SyntheticSecret' not in str(error.value)


@pytest.mark.parametrize('error,kind',[(HTTPError('https://private/?secret',429,'secret',{},None),'rate_limit'),(HTTPError('https://private/?secret',500,'secret',{},None),'http'),(URLError('SyntheticSecret'),'network'),(TimeoutError('SyntheticSecret'),'network')])
def test_network_http_errors_keep_safe_existing_classification(error,kind):
    transport=module.CollectionTransport();transport.opener=Opener(error)
    with pytest.raises(DingTalkApiError) as result: transport('GET','/gettoken',{},2)
    assert result.value.kind==kind and 'secret' not in str(result.value).lower()


@pytest.mark.parametrize('timeout',[0,-1,float('inf'),float('nan')])
def test_invalid_deadline_rejected_before_io(timeout):
    transport=module.CollectionTransport();opener=Opener();transport.opener=opener
    with pytest.raises(DingTalkApiError):transport('GET','/gettoken',{},timeout)
    assert not opener.seen


def test_cancellation_before_open_and_after_read_has_no_result():
    cancel=Event();transport=module.CollectionTransport(cancel_event=cancel);opener=Opener();transport.opener=opener
    cancel.set()
    with pytest.raises(DingTalkCancelled): transport('GET','/gettoken',{},2)
    assert not opener.seen
    cancel.clear()
    class CancellingResponse(Response):
        def read1(self,size): cancel.set();return super().read1(size)
    response=CancellingResponse(b'{"ok":true}');transport.opener=Opener(response)
    with pytest.raises(DingTalkCancelled):transport('GET','/gettoken',{},2)
    assert response.closed


def test_total_deadline_checked_after_each_bounded_read(monkeypatch):
    ticks=[0];monkeypatch.setattr(module.time,'monotonic',lambda:ticks[0])
    class SlowResponse(Response):
        def read1(self,size): ticks[0]+=3;return super().read1(size)
    response=SlowResponse(b'{"ok":true}');transport=module.CollectionTransport();transport.opener=Opener(response)
    with pytest.raises(DingTalkApiError) as error:transport('GET','/gettoken',{},2)
    assert error.value.kind=='network' and response.closed


def test_resources_injects_boundary_and_cancel_but_preserves_explicit_preview(tmp_path):
    store=KingdeeStore(tmp_path/'sqlite.db')
    try:
        resources=Resources(store)
        resources.save_resource(0,'applications','app',{'name':'Synthetic','app_key':'key','app_secret':'SyntheticSecret'})
        cancel=Event();client=resources.application_client('app',cancel_event=cancel)
        assert isinstance(client._transport,module.CollectionTransport) and client._transport.cancel_event is cancel
        preview=lambda *args:{'ok':True}
        assert resources.application_client('app',transport=preview)._transport is preview
        legacy=DingTalkBasicClient()
        assert legacy._transport==legacy._request_json
    finally:store.close()


@pytest.mark.parametrize('failure',['redirect','response_limit'])
def test_transport_rejection_prevents_collection_target_write(failure):
    transport=module.CollectionTransport();transport.opener=Opener(module.DingTalkApiError(kind=failure))
    client=DingTalkBasicClient(app_key='synthetic',access_token='SyntheticToken',transport=transport,qps_interval_seconds=0)
    class Sink:
        target='isolated';calls=0
        def status(self):return {'ready':True}
        def write_records(self,*args):self.calls+=1;raise AssertionError('must not write')
    sink=Sink();source=DingTalkSource(application_ref='a',people_scope='selected',user_ids=['person'],window='fixed',date_from=date(2026,11,1),date_to=date(2026,11,1))
    with pytest.raises(DingTalkApiError) as error:collect(source,client,sink,'synthetic',cancel=Event())
    assert error.value.kind==failure and sink.calls==0 and len(transport.opener.seen)==1


@pytest.mark.parametrize('declared,kind',[('100','protocol'),('-1','protocol'),('invalid','protocol'),('9'*5000,'response_limit')])
def test_truncated_or_invalid_length_cannot_be_a_successful_empty_result(declared,kind):
    response=Response(b'{"recordresult":[]}',{'Content-Length':declared})
    transport=module.CollectionTransport();transport.opener=Opener(response)
    with pytest.raises(DingTalkApiError) as error:transport('POST','/attendance/list',{},2)
    assert error.value.kind==kind and response.closed


@pytest.mark.parametrize('constant',['NaN','Infinity','-Infinity'])
def test_non_json_numbers_fail_closed(constant):
    transport=module.CollectionTransport();transport.opener=Opener(('{"value":'+constant+'}').encode())
    with pytest.raises(DingTalkApiError) as error:transport('POST','/attendance/list',{},2)
    assert error.value.kind=='protocol'


def test_redirect_closes_original_response_without_reading_body():
    response=Response(b'SyntheticSecret')
    with pytest.raises(DingTalkApiError):module.NoRedirect().redirect_request(None,response,302,'',{},'http://private')
    assert response.closed

@pytest.mark.parametrize('case,expected', [('normal',None),('short','protocol'),('oversize','response_limit'),('http429','rate_limit')])
def test_real_local_http_response_flows_through_production_reader(case,expected):
    # Only the test adapter rewrites the fixed official Request to an owned local
    # server. Product code has no base_url, proxy or host override parameter.
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length','0')))
            if case=='http429':
                self.send_response(429);self.send_header('Content-Length','0');self.end_headers();return
            payload=b'{"recordresult":[]}'
            self.send_response(200)
            length=module.MAX_BYTES+1 if case=='oversize' else len(payload)+(1 if case=='short' else 0)
            self.send_header('Content-Length',str(length));self.end_headers()
            if case!='oversize':self.wfile.write(payload)
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        transport=module.CollectionTransport();wire=transport.opener
        class LocalOnly:
            def open(self,request,timeout):
                assert request.full_url=='https://oapi.dingtalk.com/attendance/list'
                return wire.open(Request('http://127.0.0.1:'+str(server.server_port)+'/wire',data=request.data,method='POST'),timeout=timeout)
        transport.opener=LocalOnly()
        if expected:
            with pytest.raises(DingTalkApiError) as error:transport('POST','/attendance/list',{},2)
            assert error.value.kind==expected
        else:assert transport('POST','/attendance/list',{},2)=={'recordresult':[]}
    finally:server.shutdown();server.server_close();thread.join(5)
