"""Core protocol selection must not change collection or integration policy."""
import os
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from jev_workspace import db_drivers as drivers, mssql_tls as tls, storage_external
from jev_workspace.settings_api import HOST_SPECS, validate_values


BASE = dict(JEV_STORAGE_TARGET='mssql', JEV_STORAGE_HOST='127.0.0.1',
            JEV_STORAGE_DATABASE='JEV', JEV_STORAGE_USERNAME='synthetic')
LOCAL = BASE | {tls.CORE_KEY: tls.LOCAL_2012}


@pytest.mark.parametrize('host', ['.', 'localhost', '::1', '127.0.0.1,1433', '192.0.2.1', 'db.local'])
def test_legacy_host_guard_before_connect(host, monkeypatch):
    monkeypatch.setattr(storage_external, 'mssql_connect', lambda **kw: pytest.fail('unexpected connect'))
    with pytest.raises(HTTPException, match='127.0.0.1'):
        validate_values(LOCAL, {'JEV_STORAGE_HOST': host}, HOST_SPECS)
    with pytest.raises(ValueError, match='127.0.0.1'):
        storage_external.connect_external(LOCAL | {'JEV_STORAGE_HOST': host})


def test_no_fallback_or_collection_override(monkeypatch):
    attempts = []
    def fail(**kw):
        attempts.append(kw)
        raise OSError('synthetic')
    monkeypatch.setattr(storage_external, 'mssql_connect', fail)
    with pytest.raises(OSError):
        storage_external.connect_external(BASE)
    with pytest.raises(ValueError):
        storage_external.connect_external(LOCAL | {'JEV_STORAGE_TLS_MODE': 'verify'})
    with pytest.raises(ValueError):
        storage_external.connect_external(BASE | {tls.CORE_KEY: 'auto'})
    assert len(attempts) == 1
    assert (attempts[0]['tds_version'], attempts[0]['encryption']) == ('7.4', 'require')
    assert tls.source_options('7.3') == {'tds_version': '7.3', 'encryption': 'request'}


def test_saved_runtime_gui_and_legacy_rows(monkeypatch):
    for key, value in LOCAL.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv('JEV_STORAGE_ENGINE', 'mssql')
    monkeypatch.setenv('TDSHOST', 'ignored.invalid')
    monkeypatch.setenv('TDSVER', '7.4')
    seen = []
    raw = MagicMock()
    cur = raw.cursor.return_value
    cur.fetchone.return_value = (Decimal(1),)
    def connect(**kw):
        assert not set(tls.ENV_KEYS).intersection(os.environ)
        seen.append(kw)
        return raw
    monkeypatch.setattr('pymssql.connect', connect)
    assert drivers.test_target(LOCAL)['connected']
    runtime = drivers.runtime_storage_config()
    db = storage_external.connect_external(runtime)
    assert len(seen) == 2
    assert all((kw['tds_version'], kw['encryption']) == ('7.0', 'request') for kw in seen)
    assert os.environ['TDSHOST'] == 'ignored.invalid' and os.environ['TDSVER'] == '7.4'
    cur.fetchone.return_value = None
    assert db.cursor().fetchone() is None
    cur.fetchall.return_value = [{'id': Decimal(2**63 - 1), 'v': Decimal('4.30')}]
    row = db.cursor().fetchall()[0]
    assert type(row['id']) is int and row['id'] == 2**63 - 1
    assert type(row['v']) is Decimal and row['v'] == Decimal('4.30')
    cur.fetchmany.return_value = [(Decimal(-2**63), Decimal(2**63), None)]
    a, b, v = db.cursor().fetchmany(1)[0]
    assert type(a) is int and a == -2**63 and type(b) is Decimal and v is None
    monkeypatch.setenv('JEV_STORAGE_HOST', 'db.local')
    with pytest.raises(ValueError, match='127.0.0.1'):
        drivers.runtime_storage_config()


def test_native_environment_restored_on_failure(monkeypatch):
    monkeypatch.setenv('TDSPORT', '2345')
    def reject(**options):
        assert 'TDSPORT' not in os.environ
        raise OSError('synthetic')
    monkeypatch.setattr('pymssql.connect', reject)
    with pytest.raises(OSError):
        storage_external.connect_external(LOCAL)
    assert os.environ['TDSPORT'] == '2345'
