from jev_workspace.dashboard import CallMetrics, business_module, MODULES


def test_empty_window_is_not_fake_success():
    clock=[1800000000.0]
    stats=CallMetrics(lambda:clock[0])
    result=stats.snapshot()
    assert result['summary']==dict(calls=0, errors=0, error_rate=None, avg_ms=None)
    assert len(result['trend'])==24 and result['resets_on_restart']
    assert result['coverage_start']==result['started_at']


def test_rollup_and_expiry():
    clock=[1800000000.0]
    stats=CallMetrics(lambda:clock[0])
    stats.record('gateway',200,30)
    stats.record('ocr',422,70)
    stats.record('not-a-module',200,3)
    assert stats.snapshot(1)['summary']==dict(calls=2, errors=1, error_rate=50.0, avg_ms=50.0)
    assert len(stats.snapshot(1)['trend'])==12
    clock[0]+=3601
    assert stats.snapshot(1)['summary']['calls']==0
    assert stats.snapshot(24)['summary']['calls']==2
    clock[0]+=86400
    assert stats.snapshot()['summary']['calls']==0 and not stats._buckets


def test_metrics_memory_bounded():
    clock=[1800000000.0]
    stats=CallMetrics(lambda:clock[0])
    for _ in range(1600):
        for module in MODULES: stats.record(module,200,1)
        clock[0]+=60
    assert len(stats._buckets)<=1440


def test_business_routes_exclude_polls_and_config():
    for path in ['/v1/workspace/dashboard','/v1/workspace/status','/v1/gateway/workspace',
                 '/v1/gateway/sources/x/catalog','/v1/ocr/status','/v1/attendance/collection-status',
                 '/v1/integration/tasks','/v1/nx/attendance/health']:
        assert business_module(path,'GET') is None
    assert business_module('/g/a-secret-object','GET')=='gateway'
    assert business_module('/g/a','OPTIONS') is None
    assert business_module('/v1/ocr/recognitions','POST')=='ocr'
    assert business_module('/v1/nx/integration/external-executions','POST')=='integration'
    assert business_module('/v1/integration/tasks/id/preview','POST')=='integration'
    assert business_module('/g/modules/integration/executions','POST')=='integration'


def test_overview_requires_auth(client):
    assert client.get('/v1/workspace/dashboard').status_code==401


def test_overview_is_readonly_and_poll_not_counted(admin,monkeypatch):
    app=admin.app
    monkeypatch.setattr(app.state.kingdee_service.sources,'sources',lambda:[])
    monkeypatch.setattr(app.state.kingdee_service.targets,'list',lambda:[])
    r=admin.get('/v1/workspace/dashboard')
    assert r.status_code==200
    result=r.json()
    assert len(result['modules'])==6 and result['summary']['calls']==0
    assert next(x for x in result['modules'] if x['key']=='gateway')['state']=='disabled'
    integration = next(x for x in result['modules'] if x['key']=='integration')
    assert {'任务', '来源', '目标', '投递总数', '待处理', '失败'} == {r['label'] for r in integration['resources']}
    assert admin.get('/v1/workspace/dashboard').json()['summary']['calls']==0
    assert admin.get('/v1/workspace/dashboard?hours=7').status_code==422
    assert 'password' not in r.text.lower() and 'source_id' not in r.text


def test_module_failure_is_isolated_and_sanitized(admin,monkeypatch):
    def fail(): raise RuntimeError('secret-password-do-not-return')
    monkeypatch.setattr(admin.app.state.collection_service.resources,'read',fail)
    response=admin.get('/v1/workspace/dashboard')
    result=response.json()
    assert response.status_code==200 and 'secret-password' not in response.text
    assert {x['key'] for x in result['modules'] if x['state']=='error'} >= {'sync','dingtalk'}
    assert next(x for x in result['modules'] if x['key']=='system')['state']=='ready'


def test_failed_business_request_counted_but_not_named(admin):
    admin.post('/v1/ocr/recognitions', json={})
    result=admin.get('/v1/workspace/dashboard?hours=1').json()
    assert result['summary']['calls']==1 and result['summary']['errors']==1
    assert result['summary']['avg_ms']>=0
    assert 'recognitions' not in str(result)


def test_shared_execution_routes_use_resolved_adapter_not_path_guess():
    assert business_module('/g/modules/collection/run','POST','database.reader') == 'sync'
    assert business_module('/v1/collection/tasks/run','POST','dingtalk.attendance') == 'dingtalk'
    assert business_module('/g/modules/collection/status','GET','database.reader') == 'sync'
    assert business_module('/g/modules/collection/status','GET') == 'gateway'
    assert business_module('/g/modules/dingtalk/organization','POST') == 'dingtalk'
