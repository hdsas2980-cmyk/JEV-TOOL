import json
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import pytest

from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.core.integrations.kingdee.client import KingdeeClientError
from jev_workspace.core.integrations.kingdee.inspection import KingdeeInspection
from jev_workspace.core.integrations.kingdee.target_query import read_target_document
from jev_workspace.core.services.kingdee import KingdeeRequestError, KingdeeService


@pytest.fixture
def app(tmp_path):
    # External compatibility paths now explicitly use the enabled gateway.
    return create_app(Settings(root=tmp_path, gateway_enabled=True))


class Reader:
    def __init__(self):
        self.calls = []
        self.rows = [[120590, "01"]]
        self.model = {"Id": 120590, "Number": "01", "Name": "原料库",
                      "DocumentStatus": "C", "ForbidStatus": "A",
                      "Entries": [{"FEntryID": 901, "Qty": Decimal("1.0000000000000000001")}]}
        self.metadata = {"PkFieldName": "FStockId", "Entrys": [{"EntityType": "HeadEntity", "Fields": [
            {"Key": "FNumber", "PropertyName": "Number"},
            {"Key": "FDocumentStatus", "PropertyName": "DocumentStatus",
             "Extends": [{"Value": "C", "Caption": "本账套审核状态"}]},
            {"Key": "FForbidStatus", "PropertyName": "ForbidStatus"}]},
            {"EntityType": " subentity ", "Key": "FEntity", "EntryName": "Entries",
             "EntryPkFieldName": "FEntryID", "Fields": []}]}

    def business_info(self, form):
        self.calls.append(("QueryBusinessInfo", form))
        return self.metadata

    def _request(self, method, data):
        self.calls.append((method, data))
        if method == "ExecuteBillQuery":
            assert data["Limit"] == data["TopRowCount"] == 2
            assert data["StartRow"] == 0
            return self.rows
        assert method == "View"
        return {"Result": {"ResponseStatus": {"IsSuccess": True}, "Result": self.model}}

    def group_records(self, form_id, group_field_key):
        self.calls.append(("QueryGroupInfo", form_id, group_field_key))
        return [{"FID": 7, "FNUMBER": "G01", "FNAME": "原料"}]


@pytest.mark.parametrize("selector", [{"target_number": "01"}, {"target_id": "120590"}])
def test_exact_target_read_returns_full_model_and_live_status(selector):
    reader = Reader()
    result = read_target_document(reader, "BD_STOCK", "warehouse", **selector)
    assert result["kingdee_fid"] == "120590"
    assert result["kingdee_bill_no"] == "01"
    assert result["kingdee_document_status_name"] == "本账套审核状态"
    assert result["kingdee_forbid_status"] == "A"
    assert result["kingdee_entry_ids"] == [{"entity": "FEntity", "entry_id": "901", "index": 0}]
    assert result["kingdee_document_exists"] is result["kingdee_status_verified"] is True
    assert result["target_data_format"] == "kingdee_view"
    assert json.loads(result["target_data_json"])["Entries"][0]["Qty"] == "1.0000000000000000001"
    assert reader.calls[-1] == ("View", {"formid": "BD_STOCK", "data": {
        "CreateOrgId": 0, "Id": "120590", "IsSortBySeq": True}})


def test_exact_lookup_escapes_literals_without_accepting_sql():
    reader = Reader()
    number = "x' OR '1'='1"
    reader.rows[0][1] = reader.model["Number"] = number
    read_target_document(reader, "BD_STOCK", "warehouse", target_number=number)
    assert reader.calls[1][1]["FilterString"] == "FNumber = 'x'' OR ''1''=''1'"
    with pytest.raises(ValueError):
        read_target_document(reader, "BD_STOCK;delete", "warehouse", target_number="01")


def test_empty_target_is_not_a_command_history_miss():
    reader = Reader()
    reader.rows = []
    result = read_target_document(reader, "BD_STOCK", "warehouse", target_number="missing")
    assert result["kingdee_query_status"] == "not_found"
    assert result["kingdee_document_exists"] is False
    assert result["target_data_json"] is None
    assert [c[0] for c in reader.calls] == ["QueryBusinessInfo", "ExecuteBillQuery"]


@pytest.mark.parametrize("rows", [[[], []], {"error": "secret"}, [[1, "01", "unexpected"]], [[True, "01"]]])
def test_malformed_queries_never_become_absence(rows):
    reader = Reader()
    reader.rows = rows
    with pytest.raises(KingdeeClientError):
        read_target_document(reader, "BD_STOCK", "warehouse", target_number="01")


def test_duplicate_number_requires_explicit_target_id():
    reader = Reader()
    reader.rows = [[1, "01"], [2, "01"]]
    with pytest.raises(KingdeeClientError) as error:
        read_target_document(reader, "BD_STOCK", "warehouse", target_number="01")
    assert error.value.code == "target_identity_ambiguous"
    assert "View" not in [c[0] for c in reader.calls]


@pytest.mark.parametrize("mutate", [lambda r: r.model.update(Id=99),
                                    lambda r: r.model.update(Number="changed"),
                                    lambda r: r.rows.__setitem__(0, [120590, "other"]),
                                    lambda r: r.model.update(DocumentStatus={"bad": "value"})])
def test_identity_changes_and_invalid_status_fail_closed(mutate):
    reader = Reader()
    mutate(reader)
    with pytest.raises(KingdeeClientError):
        read_target_document(reader, "BD_STOCK", "warehouse", target_number="01")


def test_no_document_status_does_not_claim_verified_or_missing():
    reader = Reader()
    reader.metadata["Entrys"][0]["Fields"].pop(1)
    result = read_target_document(reader, "BD_STOCK", "warehouse", target_id="120590")
    assert result["kingdee_query_status"] == "status_unavailable"
    assert result["kingdee_document_exists"] is True
    assert result["kingdee_status_verified"] is False


@pytest.mark.parametrize("selector", [{"target_id": "7"}, {"target_number": "g01"}])
def test_group_never_reads_material_document_with_the_same_id(selector):
    reader = Reader()
    result = read_target_document(reader, "BD_MATERIAL", "material_group", group_field_key="FCustomGrouping", **selector)
    assert result["kingdee_query_status"] == "found"
    assert result["kingdee_document_exists"] is True
    assert result["target_data_format"] == "kingdee_group"
    assert reader.calls == [("QueryGroupInfo", "BD_MATERIAL", "FCustomGrouping")]


@pytest.mark.parametrize("kwargs", [{}, {"target_id": "1", "target_number": "x"},
                                   {"target_id": " "}, {"target_number": "x\n"}])
def test_invalid_selectors_rejected_before_network(kwargs):
    reader = Reader()
    with pytest.raises(ValueError):
        read_target_document(reader, "BD_STOCK", "warehouse", **kwargs)
    assert reader.calls == []


def test_readonly_transport_view_is_bounded_and_reauthenticates():
    calls = []
    client = SimpleNamespace(_session_id="old")
    def post(path, payload, session, **kwargs):
        calls.append((path, payload, session, kwargs))
        if session == "old":
            raise KingdeeClientError("kingdee_auth_failed", "expired")
        return {"Result": {}}
    def login():
        client._session_id = "new"
    client._post, client.login = post, login
    api = KingdeeInspection(client)
    payload = {"formid": "BD_STOCK", "data": {"Id": "120590"}}
    api._request("View", payload)
    assert len(calls) == 2
    assert calls[1][1] == payload
    assert calls[1][3] == {"allow_list": False, "max_response_bytes": 8388608,
                           "no_redirects": True, "preserve_decimals": True}
    for method in ("Save", "Delete", "Audit", "Submit", "ExecuteService"):
        with pytest.raises(ValueError):
            api._request(method, {})


def make_service(monkeypatch, config):
    service = KingdeeService.in_memory()
    saved = deepcopy(config)
    saved.update(target_type="warehouse", target_profile_id="bound", enabled=False, status="saved")
    service.configurations.save(saved)
    reader = Reader()
    monkeypatch.setattr(service.targets, "readonly_inspection", lambda c: (reader, "private-hash"))
    return service, reader


def test_service_reads_disabled_task_without_source_history_or_persistence(monkeypatch, config):
    service, _reader = make_service(monkeypatch, config)
    before = list(service.store._connection.iterdump())
    result = service.query_target(config["id"], target_number="01")
    assert result["lookup_mode"] == "target_number"
    assert result["target_form_id"] == "BD_STOCK"
    assert result["command_id"] is None
    assert result["record_id"] is None
    assert result["command_history_queried"] is False
    assert result["delivery_status"] == "not_applicable"
    assert result["nx_writeback_persisted"] is False
    assert list(service.store._connection.iterdump()) == before
    assert service.store.integration_execution_records(config["id"]) == []
    service.store.close()


@pytest.mark.parametrize("kind,expected", list(KingdeeService._DOCUMENT_FORMS.items()) +
                         list(KingdeeService._TASK_DOCUMENT_FORMS.items()))
def test_every_task_type_uses_dispatch_form_not_old_inspection_catalog(monkeypatch, config, kind, expected):
    service, _reader = make_service(monkeypatch, config)
    saved = service.configurations.get(config["id"])
    saved["target_type"] = kind
    if kind == "material_group":
        saved["mappings"] = [{"target": "GroupFieldKey", "expression": {"kind": "constant", "value": "FCustomGrouping"}}]
    service.configurations.save(saved)
    result = service.query_target(config["id"], **({"target_number": "G01"} if kind == "material_group" else {"target_number": "01"}))
    assert result["target_form_id"] == expected
    service.store.close()


def test_invalid_binding_or_deleted_task_never_reads_other_account(monkeypatch, config):
    service, reader = make_service(monkeypatch, config)
    with pytest.raises(KingdeeRequestError) as missing:
        service.query_target("missing", target_number="01")
    assert missing.value.code == "integration_task_not_found"
    saved = service.configurations.get(config["id"])
    saved["target_options"]["route_review"] = {"form_id": "BD_SUPPLIER"}
    service.configurations.save(saved)
    with pytest.raises(KingdeeRequestError) as mismatch:
        service.query_target(config["id"], target_number="01")
    assert mismatch.value.code == "target_query_binding_invalid"
    assert reader.calls == []
    service.store.close()


def token_headers(client):
    token = client.post("/v1/auth/login", json={"username":"admin","password":"IsolatedWorkspacePassword!"}).json()["access_token"]
    return {"Authorization": "Bearer " + token}


def test_api_target_read_without_outbox_and_legacy_miss_remain_distinct(client, app, monkeypatch, config):
    service, _ = make_service(monkeypatch, config)
    monkeypatch.setattr(app.state, "kingdee_service", service)
    headers = token_headers(client)
    url = "/v1/nx/integration/commands"
    result = client.get(url, params={"task_id": config["id"], "target_number": "01"}, headers=headers)
    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    body = result.json()
    assert body["contract_version"] == 2
    assert body["lookup_mode"] == "target_number"
    assert "delivery_status" not in body and "nx_writeback_persisted" not in body
    assert body["task_id"] == config["id"] and body["target_number"] == "01"
    assert not any(value is None for value in body.values())
    assert body["kingdee_fid"] == "120590"
    assert body["target_data"]["Id"] == 120590
    assert "responseJson" not in body and "record_id" not in body and "command_id" not in body
    # Source RecordID is intentionally not a public lookup mode; callers use
    # the returned command_id for delivery history, or target identifiers for Kingdee.
    removed_mode = client.get(url, params={"task_id": config["id"], "record_id": "1"}, headers=headers)
    assert removed_mode.status_code == 422
    assert removed_mode.json()["error"] == "invalid_command_lookup"
    assert "RecordID 不用于此查询接口" in removed_mode.json()["message"]
    service.store.close()


@pytest.mark.parametrize("query", ["task_id=t&target_id=1&target_number=A", "task_id=t&record_id=1&target_id=1",
                                  "command_id=c&target_id=1", "task_id=t&record_id=1", "target_id=1", "task_id=t",
                                  "task_id=t&target_id=1&target_id=2", "task_id=t&target_number=%20",
                                  "task_id=t&target_number=A%0A", "task_id=t&target_id=1&FormId=BD_STOCK"])
def test_api_rejects_ambiguous_unsafe_or_duplicate_parameters(client, query):
    result = client.get("/v1/nx/integration/commands?" + query, headers=token_headers(client))
    assert result.status_code == 422
    if "target_id=1&target_id=2" in query:
        assert result.json()["code"] == "invalid_parameters"
    else:
        assert result.json()["error"] == "invalid_command_lookup"


def test_api_command_id_history_lookup_remains_available(client, app, monkeypatch, config):
    service, _reader = make_service(monkeypatch, config)
    monkeypatch.setattr(app.state, "kingdee_service", service)
    monkeypatch.setattr(service, "query_command", lambda command_id: {
        "outbox_id": command_id, "status": "saved", "source_system": "nx-task:" + config["id"]
    })
    result = client.get("/v1/nx/integration/commands", params={"command_id": "cmd-existing"},
                        headers=token_headers(client))
    assert result.status_code == 200
    assert result.json()["command_id"] == "cmd-existing"
    assert result.json()["lookup_mode"] == "command_id"
    service.store.close()


def test_api_requires_short_token_even_for_existing_target(client):
    result = client.get("/v1/nx/integration/commands", params={"task_id": "t", "target_number": "01"})
    assert result.status_code == 401


@pytest.mark.parametrize("failure,expected,status", [("network", "target_query_failed", 502),
                         ("duplicate", "target_identity_ambiguous", 409),
                         ("binding", "target_query_binding_invalid", 409),
                         ("deleted", "integration_task_not_found", 404)])
def test_api_failures_sanitized_not_misreported_as_not_found(client, app, monkeypatch, config, failure, expected, status):
    service, reader = make_service(monkeypatch, config)
    monkeypatch.setattr(app.state, "kingdee_service", service)
    def fail(*args):
        raise RuntimeError("password=private-secret; upstream business data")
    if failure == "network":
        reader._request = fail
    elif failure == "duplicate":
        reader.rows = [[1, "01"], [2, "01"]]
    elif failure == "binding":
        monkeypatch.setattr(service.targets, "readonly_inspection", fail)
    task = "deleted" if failure == "deleted" else config["id"]
    result = client.get("/v1/nx/integration/commands", params={"task_id": task, "target_number": "01"}, headers=token_headers(client))
    assert result.status_code == status
    assert result.json()["error"] == expected
    assert result.json()["details"]["kingdee_document_exists"] is None
    assert result.json()["details"]["new_dispatch_started"] is False
    assert "private-secret" not in result.text
    service.store.close()


def test_view_entry_id_alias_for_declared_business_entry():
    reader = Reader()
    reader.metadata["Entrys"][1].update(EntityType="EntryEntity", EntryPkFieldName="FEntryID")
    reader.model["Entries"] = [{"Id": 289424, "Seq": 1, "MaterialId": {"Id": 777}}]
    reader.metadata["Entrys"].append({"EntityType": "SubHeadEntity", "Key": "Finance", "EntryName": "Finance", "EntryPkFieldName": "FEntryID"})
    reader.model["Finance"] = [{"Id": 999}]
    result = read_target_document(reader, "BD_STOCK", "warehouse", target_id="120590")
    assert result["kingdee_entry_ids"] == [{"entity": "FEntity", "entry_id": "289424", "index": 0}]

@pytest.mark.parametrize('selector,exists', [({'target_id':'7'}, True), ({'target_number':'G01'}, True),
                                             ({'target_number':'missing'}, False), ({'target_id':'8'}, False)])
def test_gateway_group_reads_are_not_command_results(client, app, monkeypatch, config, selector, exists):
    service, reader = make_service(monkeypatch, config)
    try:
        saved = service.configurations.get(config['id'])
        saved.update(target_type='material_group', mappings=[{
            'target':'GroupFieldKey', 'expression':{'kind':'constant', 'value':'FMaterialGroup'}}])
        service.configurations.save(saved)
        monkeypatch.setattr(app.state, 'kingdee_service', service)
        response = client.get('/g/modules/integration/commands', params={'task_id':config['id'], **selector},
                              headers=token_headers(client))
        assert response.status_code == 200
        body = response.json()
        assert body['task_id'] == config['id'] and selector.items() <= body.items()
        assert body['kingdee_document_exists'] is exists
        assert body['kingdee_query_status'] == ('found' if exists else 'not_found')
        assert body['message'] == ('目标记录存在。' if exists else '未找到目标记录。')
        assert not {'delivery_status', 'nx_writeback_persisted', 'kingdee_status_verified', 'command_id',
                    'kingdee_document_status', 'kingdee_status_checked_at', 'record_id'} & body.keys()
        if exists:
            assert body['kingdee_fid'] == '7' and body['target_data']['FNAME'] == '原料'
        else:
            assert not {'kingdee_fid', 'kingdee_bill_no', 'target_data'} & body.keys()
        assert reader.calls == [('QueryGroupInfo', 'BD_MATERIAL', 'FMaterialGroup')]
    finally:
        service.close()
