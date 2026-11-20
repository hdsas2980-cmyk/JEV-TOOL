import json
from contextlib import contextmanager

from jev_workspace.core.api.integration_trigger import _error
from jev_workspace.core.kingdee.source_reader import (
    SourceRecordLookupError,
    SqlServerReader,
)
from jev_workspace.core.services.kingdee import _source_trigger_error


def response_body(response):
    return json.loads(response.body.decode("utf-8"))


def test_source_record_not_found_error_distinguishes_lookup_and_stable_key():
    error = _source_trigger_error(
        SourceRecordLookupError(
            "source_record_not_found",
            "来源记录不存在；触发字段为 RecordID，稳定唯一键为 uGroupID。",
            lookup_field="RecordID",
            canonical_key="uGroupID",
            match_count=0,
        ),
        stage="source_lookup",
    )
    body = response_body(_error(error))
    assert body["error"] == "source_record_not_found"
    assert body["details"]["stage"] == "source_lookup"
    assert body["details"]["step"] == "source"
    assert body["details"]["field"] == "target_options/trigger_selector"
    assert body["details"]["configured_key"] == "RecordID"
    assert body["details"]["lookup_field"] == "RecordID"
    assert body["details"]["canonical_key"] == "uGroupID"
    assert body["details"]["match_count"] == 0
    assert "RecordID" in body["details"]["action"]
    assert "uGroupID" in body["message"]
    assert body["details"]["new_dispatch_started"] is False


def test_source_record_not_unique_error_is_distinct():
    error = _source_trigger_error(
        SourceRecordLookupError(
            "source_record_not_unique",
            "来源记录不唯一。",
            lookup_field="Code",
            canonical_key="RecordID",
            match_count=2,
        ),
        stage="source_lookup",
    )
    body = response_body(_error(error))
    assert body["error"] == "source_record_not_unique"
    assert body["details"]["lookup_field"] == "Code"
    assert body["details"]["canonical_key"] == "RecordID"
    assert body["details"]["match_count"] == 2


def test_record_id_trigger_resolves_a_different_stable_unique_key():
    executed = {}

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, sql, params):
            executed["sql"] = sql
            executed["params"] = params

        def fetchall(self):
            return [{"record_key": "UG001"}]

    class Connection:
        def cursor(self):
            return Cursor()

    class Reader(SqlServerReader):
        @contextmanager
        def connection(self, _source):
            yield Connection()

    result = Reader().find_key(
        {}, schema="dbo", table="UNITGROUP", key="uGroupID", record_id="4571"
    )

    assert result == "UG001"
    assert "SELECT TOP (2) [uGroupID] AS [record_key]" in executed["sql"]
    assert "WHERE [RecordID]=%s" in executed["sql"]
    assert "WHERE [uGroupID]=%s" not in executed["sql"]
    assert executed["params"] == ("4571",)


def test_source_field_and_connection_errors_have_distinct_codes():
    field = _source_trigger_error(
        ValueError("来源记录唯一键/变更检测字段不存在：UNITGROUP.missing"),
        stage="source_assembly",
    )
    connection = _source_trigger_error(
        ValueError("来源读取失败，请检查网络、只读账号、TDS 版本及表字段配置。"),
        stage="source_assembly",
    )
    assert field.code == "source_field_invalid"
    assert field.details["field"] == "source_entities"
    assert connection.code == "source_connection_failed"
    assert connection.details["field"] == "source_id"


def test_unknown_source_failure_does_not_expose_driver_diagnostics():
    error = _source_trigger_error(
        RuntimeError("login failed for secret-user at 10.20.30.40"),
        stage="source_assembly",
    )
    body = response_body(_error(error))
    serialized = json.dumps(body, ensure_ascii=False)
    assert body["error"] == "source_document_incomplete"
    assert "secret-user" not in serialized
    assert "10.20.30.40" not in serialized
    assert body["details"]["action"]
