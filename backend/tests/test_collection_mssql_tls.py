"""Explicit collection TLS policy without changing legacy module connection policy."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from jev_workspace import db_drivers
from jev_workspace.collection.database_source import DatabaseConnection, DatabaseReader, DatabaseReadError
from jev_workspace.collection.resources import Target, Resources
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.mssql_tls import ENV_KEYS
from jev_workspace.releases.data_compatibility import collection_capabilities
from jev_workspace.storage_external import connect_external


@pytest.fixture
def ca(tmp_path,monkeypatch):
    path=tmp_path/'public-ca.pem';path.write_text('synthetic public certificate')
    monkeypatch.setattr('jev_workspace.mssql_tls.ssl.create_default_context',lambda **kw: object())
    return str(path)


def fake_driver(monkeypatch, connect):
    monkeypatch.setattr(db_drivers.importlib,'import_module',lambda name:SimpleNamespace(connect=connect))


def test_verified_options_are_private_no_credentials_and_restore_native_environment(ca,monkeypatch):
    for key in ENV_KEYS:monkeypatch.setenv(key,'prior-'+key)
    observed={}
    def connect(**kw):
        file=Path(os.environ['FREETDSCONF']);observed.update(file=file,text=file.read_text(),kw=kw)
        assert all(key not in os.environ for key in ENV_KEYS if key!='FREETDSCONF')
        return 'connection'
    fake_driver(monkeypatch,connect)
    assert db_drivers.mssql_connect(server='192.168.50.1',port=1433,user='test',password='NoLeakSecret',tls_ca=ca,tls_server_name='db.example')=='connection'
    assert 'ca file = ' in observed['text'] and 'certificate hostname = db.example' in observed['text']
    assert 'check certificate hostname = yes' in observed['text'] and 'encryption = require' in observed['text']
    assert 'NoLeakSecret' not in observed['text'] and not observed['file'].exists()
    assert observed['kw']['server']=='jev_verified' and 'tls_ca' not in observed['kw']
    assert all(os.environ[key]=='prior-'+key for key in ENV_KEYS)


def test_failure_restores_environment_and_removes_private_config(ca,monkeypatch):
    for key in ENV_KEYS:monkeypatch.delenv(key,raising=False)
    files=[]
    def connect(**kw):
        files.append(Path(os.environ['FREETDSCONF']));raise RuntimeError('driver failure')
    fake_driver(monkeypatch,connect)
    with pytest.raises(RuntimeError):db_drivers.mssql_connect(server='127.0.0.1',tls_ca=ca)
    assert not files[0].exists() and all(key not in os.environ for key in ENV_KEYS)


@pytest.mark.parametrize('host',['192.168.1.2','localhost','0.0.0.0','169.254.169.254','example.test','127.0.0.1.example.test'])
def test_unverified_exception_never_accepts_remote_or_dns(host):
    with pytest.raises(ValueError,match='回环IP'):
        Target(name='target',engine='mssql',host=host,username='reader',tls_mode='local-encrypted')


@pytest.mark.parametrize('values',[{'tls_ca':'path'},{'tls_server_name':'server'},{'tls_mode':'disabled'}])
def test_unverified_exception_cannot_ignore_declared_ca_or_identity(values):
    with pytest.raises(ValueError):
        Target.model_validate(dict(name='target',engine='mssql',host='127.0.0.1',username='reader',tls_mode='local-encrypted')|values)


def test_missing_ca_never_connects_or_falls_back(monkeypatch):
    fake_driver(monkeypatch,lambda **kw:pytest.fail('network attempted'))
    with pytest.raises(ValueError,match='CA文件'):db_drivers.mssql_connect(server='127.0.0.1',tls_ca='')
    with pytest.raises(DatabaseReadError):
        DatabaseReader(dict(name='source',engine='mssql',host='127.0.0.1',database='master',username='reader'),'synthetic').test()


def test_legacy_factory_policy_unchanged_without_explicit_collection_opt_in(monkeypatch):
    seen=[];fake_driver(monkeypatch,lambda **kw:seen.append(kw))
    original=dict(server='127.0.0.1',port=14333,encryption='require',user='reader')
    db_drivers.mssql_connect(**original)
    assert seen==[original]


def test_legacy_connect_waits_until_verified_environment_restored(ca,monkeypatch):
    monkeypatch.delenv('FREETDSCONF',raising=False)
    entered,release,legacy_attempted,legacy_connected=Event(),Event(),Event(),Event()
    def connect(**kw):
        if kw['server']=='jev_verified':
            assert 'FREETDSCONF' in os.environ;entered.set();assert release.wait(5)
        else:
            assert 'FREETDSCONF' not in os.environ;legacy_connected.set()
    fake_driver(monkeypatch,connect)
    with ThreadPoolExecutor(max_workers=2) as pool:
        verified=pool.submit(db_drivers.mssql_connect,server='127.0.0.1',tls_ca=ca)
        assert entered.wait(3)
        def legacy():
            legacy_attempted.set();return db_drivers.mssql_connect(server='other')
        other=pool.submit(legacy)
        try:
            assert legacy_attempted.wait(3);assert not legacy_connected.is_set()
        finally:release.set()
        verified.result(timeout=5);other.result(timeout=5)
    assert legacy_connected.is_set()


def test_target_policy_flows_through_shared_store_without_mutating_other_modules(tmp_path,monkeypatch):
    store=KingdeeStore(tmp_path/'sqlite.db');repo=Resources(store)
    repo.save_resource(0,'targets','local',dict(name='Local',engine='mssql',host='127.0.0.1',username='test',password='Synthetic',tls_mode='local-encrypted'))
    sink=repo.target_store(tmp_path,'local')
    assert sink.config['JEV_STORAGE_TLS_MODE']=='local-encrypted'
    seen=[];monkeypatch.setattr('jev_workspace.storage_external.mssql_connect',lambda **kw:seen.append(kw))
    connect_external(sink.config)
    assert seen[0]['tls_mode']=='local-encrypted' and seen[0]['tls_ca']==''
    legacy={k:v for k,v in sink.config.items() if k not in ('JEV_STORAGE_TLS_MODE','JEV_STORAGE_TLS_SERVER_NAME')}
    connect_external(legacy)
    assert 'tls_mode' not in seen[1] and 'tls_ca' not in seen[1]
    assert 'collection_verified_mssql_tls_v1' in collection_capabilities(json.dumps(repo.read()))


def test_source_and_target_default_verified_and_non_mssql_cannot_bypass():
    assert DatabaseConnection(name='s',engine='mssql',host='127.0.0.1',database='db',username='u').tls_mode=='verify'
    assert Target(name='t',engine='mssql',host='127.0.0.1',username='u').tls_mode=='verify'
    for engine in ['sqlite','mysql']:
        with pytest.raises(ValueError):Target(name='t',engine=engine,host='127.0.0.1',username='u',tls_mode='local-encrypted')


def test_tls_change_requires_fresh_password_and_marked_contract(tmp_path):
    repo=Resources(KingdeeStore(tmp_path/'sqlite.db'))
    profile=dict(name='Local',engine='mssql',host='127.0.0.1',username='test',password='Synthetic',tls_mode='local-encrypted')
    repo.save_resource(0,'targets','local',profile)
    changed=profile|{'tls_mode':'verify','tls_ca':'server-ca.pem'};changed.pop('password')
    with pytest.raises(ValueError,match='重新输入'):repo.save_resource(1,'targets','local',changed)
    assert repo.read()['revision']==1


@pytest.mark.parametrize('marker',[None,False,2,'1'])
def test_unknown_tls_contract_fails_closed(marker):
    with pytest.raises(ValueError):collection_capabilities(json.dumps({'schema':1,'tls_contract':marker}))

def test_real_mssql_certificate_chain_hostname_and_explicit_loopback_policy():
    """SELECT-only on the explicitly configured local test instance, no server changes."""
    path=os.getenv('COLLECTION_TEST_TARGET_CONFIG')
    if not path:pytest.skip('Explicit isolated external test configuration required')
    saved=json.loads(Path(path).read_text(encoding='utf-8'))['mssql']
    ca=saved.get('JEV_COLLECTION_TLS_CA','');name=saved.get('JEV_COLLECTION_TLS_SERVER_NAME','')
    assert ca and name,'This acceptance requires an explicitly provisioned loopback peer trust fixture'
    profile=dict(name='TLS test',engine='mssql',host=saved['JEV_COLLECTION_HOST'],port=int(saved['JEV_COLLECTION_PORT']),database='master',username=saved['JEV_COLLECTION_USERNAME'])
    password=saved['JEV_COLLECTION_PASSWORD']
    valid=profile|{'tls_ca':ca,'tls_server_name':name}
    assert DatabaseReader(valid,password).test()['connected']
    with pytest.raises(DatabaseReadError):DatabaseReader(valid|{'tls_server_name':'invalid-hostname.example.invalid'},password).test()
    wrong=json.loads(Path(path).read_text(encoding='utf-8'))['mysql']['JEV_COLLECTION_TLS_CA']
    with pytest.raises(DatabaseReadError):DatabaseReader(valid|{'tls_ca':wrong},password).test()
    with pytest.raises(DatabaseReadError):DatabaseReader(profile,password).test()
    assert DatabaseReader(profile|{'tls_mode':'local-encrypted'},password).test()['connected']
    # The same identity/CA options reach target storage's existing shared driver.
    config={'JEV_STORAGE_TARGET':'mssql','JEV_STORAGE_DATABASE':'master','JEV_STORAGE_HOST':profile['host'],
            'JEV_STORAGE_PORT':str(profile['port']),'JEV_STORAGE_USERNAME':profile['username'],'JEV_STORAGE_PASSWORD':password,
            'JEV_STORAGE_TLS_MODE':'verify','JEV_STORAGE_TLS_CA':ca,'JEV_STORAGE_TLS_SERVER_NAME':name}
    db=connect_external(config)
    try:
        with db.cursor() as cursor:cursor.execute('SELECT 1');assert cursor.fetchone()[0]==1
    finally:db.close()
    with pytest.raises(Exception):connect_external(config|{'JEV_STORAGE_TLS_SERVER_NAME':'wrong.example.invalid'})

def test_explicit_null_ca_is_not_a_legacy_policy_bypass(monkeypatch):
    fake_driver(monkeypatch,lambda **kw:pytest.fail('unverified fallback attempted'))
    with pytest.raises(ValueError,match='CA文件'):db_drivers.mssql_connect(server='127.0.0.1',tls_ca=None)


def test_certificate_identity_is_included_in_secret_rotation_audit():
    from jev_workspace.collection.credentials import resource_identity
    item={'engine':'mssql','host':'127.0.0.1','tls_ca':'root.pem','tls_mode':'verify','tls_server_name':'db.test'}
    assert resource_identity('databases',item)==item
    assert resource_identity('targets',item)==item


def test_policy_validation_text_never_echoes_connection_password():
    body=dict(name='test',engine='mssql',host='192.168.1.2',username='user',password='NoLeakInErrorAa1!',tls_mode='local-encrypted')
    for model,extra in [(Target,{}),(DatabaseConnection,{'database':'source'})]:
        with pytest.raises(ValueError) as error:model.model_validate(body|extra)
        assert 'NoLeakInErrorAa1!' not in str(error.value)
