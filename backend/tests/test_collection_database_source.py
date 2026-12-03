"""Read-side contract boundaries independent of external server availability."""
from datetime import date, datetime
from decimal import Decimal

import pytest

from jev_workspace.collection.contracts import DatabaseSource
from jev_workspace.collection.database_source import (
    DatabaseReader,
    DatabaseReadError,
    normalize_row,
)


def reader():
    return DatabaseReader({"name": "read", "engine": "mssql", "host": "127.0.0.1", "database": "Test", "username": "reader"}, "NEVER_RETURN")


def test_cleanup_errors_never_escape_or_mask_safe_error(monkeypatch):
    class Broken:
        def rollback(self):
            raise RuntimeError("password=NEVER_RETURN")
        def close(self):
            raise RuntimeError("password=NEVER_RETURN")
    monkeypatch.setattr("jev_workspace.collection.database_source.mssql_connect", lambda **_: Broken())
    with reader().connect():
        pass
    with pytest.raises(DatabaseReadError, match="结构已变化"), reader().connect():
        raise DatabaseReadError("结构已变化")
    with pytest.raises(DatabaseReadError) as error, reader().connect():
        raise RuntimeError("password=NEVER_RETURN")
    assert "NEVER_RETURN" not in str(error.value)


def test_exact_decimal_date_bit_and_timezone_normalization():
    row={"key": Decimal("1.0000"), "day": date(2026,12,1), "flag": b"\x00", "time": datetime(2026,12,1,8)}
    metadata={"columns":[{"name":name,"type":kind} for name,kind in [("key","decimal"),("day","date"),("flag","bit"),("time","datetime")]]}
    result=normalize_row(row,metadata,480)
    assert result=={"key":"1","day":"2026-12-01","flag":False,"time":"2026-12-01T08:00:00+08:00"}
    assert normalize_row({"key":Decimal("-0.00")},metadata,480)["key"]=="0"
    for value in [b"\x02", 255]:
        with pytest.raises(DatabaseReadError,match="BIT"):
            normalize_row({"flag":value},metadata,480)


@pytest.mark.parametrize("kind,precision,message", [("varchar",None,"唯一键"),("datetime2",7,"唯一键"),("binary",None,"唯一键")])
def test_unsafe_identity_types_fail_before_read(monkeypatch,kind,precision,message):
    source=reader()
    meta={"columns":[{"name":"id","type":kind,"nullable":False,"datetime_precision":precision}],"unique_keys":[["id"]],"fingerprint":"a"*64}
    monkeypatch.setattr(source,"describe",lambda *_:meta)
    spec=DatabaseSource(connection_ref="s",table="Facts",columns=["id"],key_fields=["id"],schema_fingerprint="a"*64)
    with pytest.raises(DatabaseReadError,match=message):
        source.validate(spec)


def test_time_precision_and_structure_change_are_detected(monkeypatch):
    source=reader()
    meta={"columns":[{"name":"id","type":"bigint","nullable":False},{"name":"changed","type":"datetime2","nullable":False,"datetime_precision":7}],"unique_keys":[["id"]],"fingerprint":"a"*64}
    monkeypatch.setattr(source,"describe",lambda *_:meta)
    spec=DatabaseSource(connection_ref="s",table="Facts",columns=["id","changed"],key_fields=["id"],schema_fingerprint="a"*64)
    with pytest.raises(DatabaseReadError,match="微秒"):
        source.validate(spec)
    meta["columns"][1]["datetime_precision"]=6
    assert source.validate(spec)==meta
    meta["fingerprint"]="b"*64
    with pytest.raises(DatabaseReadError,match="结构"):
        source.validate(spec)
