"""Target authority through payload assembly; never contact a real target."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.preview import ReadPlan, preview_rows, validate_target
from jev_workspace.target_catalog import merge_target_metadata, prepare_target_configuration, target_constraint_errors


def metadata():
    return {"Id": "BD_SUPPLIER", "Entrys": [{"Key": "CustomHead", "EntityType": "HeadEntity", "Fields": [
        {"Key": "FExtensionText", "Name": "扩展文本", "ElementType": 1, "FieldType": 231},
        {"Key": "FExtensionAmount", "ElementType": 2, "FieldType": 106},
        {"Key": "FExtensionRef", "LookUpObjectFormId": "BD_STOCK"},
        {"Key": "FHidden", "NewVisible": "false", "NewLocked": "true", "MustInput": "false"},
        {"Key": "FExtensionEnum", "Extends": [{"Value": "A", "Caption": "选项甲", "Invalid": "false"}]},
        {"Key": "FComplex", "ElementType": 24},
    ]}]}


def bound(config, *, fields=None):
    value = deepcopy(config)
    value["target_profile_id"] = "bound-target"
    value["mappings"] = fields or [
        {"target": "Model.FExtensionText", "expression": {"kind": "constant", "value": "扩展"}},
        {"target": "Model.FExtensionAmount", "target_type": "decimal", "expression": {"kind": "constant", "value": 12.5}},
        {"target": "Model.FExtensionRef.FNumber", "expression": {"kind": "constant", "value": "WH01"}},
        {"target": "Model.FHidden", "expression": {"kind": "constant", "value": "hidden"}},
        {"target": "Model.FExtensionEnum", "expression": {"kind": "constant", "value": "A"}},
    ]
    return IntegrationConfig.from_dict(value)


def target_reader(data=None):
    calls = []
    def read(form):
        calls.append(form)
        return deepcopy(data if data is not None else metadata())
    return SimpleNamespace(readonly_inspection=lambda config: (
        SimpleNamespace(business_info=read), "isolated-binding")), calls


def test_target_fields_not_in_local_catalog_reach_payload(config, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("local business field catalog is not target authority")
    monkeypatch.setattr("jev_workspace.core.integrations.kingdee.catalog.target_fields", forbidden)
    targets, calls = target_reader()
    resolved, catalog = prepare_target_configuration(targets, bound(config), allow_unbound=False)
    assert len(calls) == 1
    validate_target(resolved, field_catalog=catalog)
    plan = ReadPlan("", ("s.RecordID",), {"s.RecordID": "s.RecordID"}, 50)
    result = preview_rows(resolved, plan, [{"s.RecordID": 1}], field_catalog=catalog)
    assert result["errors"] == []
    model = result["documents"][0]["data"]["Model"]
    assert model == {"FExtensionText": "扩展", "FExtensionAmount": 12.5,
                     "FExtensionRef": {"FNumber": "WH01"}, "FHidden": "hidden", "FExtensionEnum": "A"}
    assert len(calls) == 1  # validation/assembly reuse the same observation
    assert not result["target_written"]


@pytest.mark.parametrize("key,value", [("account_id", "other"), ("profile_id", "other"), ("code", "material"), ("source", "client")])
def test_catalog_binding_mismatch_never_authorizes(config, key, value):
    targets, _ = target_reader()
    resolved, catalog = prepare_target_configuration(targets, bound(config))
    catalog[key] = value
    with pytest.raises(ValueError, match="绑定不一致"):
        validate_target(resolved, field_catalog=catalog)


def test_client_review_cannot_replace_current_target(config):
    value = bound(config).to_dict()
    value["target_options"]["target_metadata_review"] = {
        "fields": [{"path": "Model.FInvented", "available": True, "metadata_default": "forged"}]}
    value["mappings"] = [{"target": "Model.FInvented", "expression": {"kind": "constant", "value": "x"}}]
    targets, calls = target_reader()
    with pytest.raises(ValueError, match="当前目标元数据未返回"):
        prepare_target_configuration(targets, IntegrationConfig.from_dict(value))
    assert len(calls) == 1


def test_read_failure_is_redacted_without_local_fallback(config):
    def fail(*args):
        raise RuntimeError("secret-password endpoint.internal")
    with pytest.raises(ValueError, match="未开始投递") as error:
        prepare_target_configuration(SimpleNamespace(readonly_inspection=fail), bound(config))
    assert "secret-password" not in str(error.value)
    assert "endpoint.internal" not in str(error.value)


def test_unbound_draft_does_not_authorize_execution(config):
    with pytest.raises(ValueError, match="未绑定"):
        prepare_target_configuration(SimpleNamespace(), IntegrationConfig.from_dict(config), allow_unbound=False)


def test_unsupported_field_remains_visible_with_capability_reason(config):
    targets, _ = target_reader()
    resolved, catalog = prepare_target_configuration(targets, bound(config))
    field = next(f for f in catalog["fields"] if f["key"] == "FComplex")
    assert field["available"] is True and field["mapping_supported"] is False
    value = resolved.to_dict()
    value["mappings"] = [{"target": field["path"], "expression": {"kind": "constant", "value": "x"}}]
    with pytest.raises(ValueError, match="存在，但JEV暂不能组装"):
        validate_target(IntegrationConfig.from_dict(value), field_catalog=catalog)


def test_collection_required_rules_do_not_cross_activate():
    catalog = {"field_authority": "target", "fields": [
        {"path": "Model.A[].Code", "label": "A编号", "scope": "detail", "required": True, "collection_paths": ["Model.A[]"]},
        {"path": "Model.B[].Code", "label": "B编号", "scope": "detail", "required": True, "collection_paths": ["Model.B[]"]},
        {"path": "Model.A[].Name", "label": "A名称", "scope": "detail"},
    ]}
    errors = target_constraint_errors({"mappings": [{"target": "Model.A[].Name", "scope": "detail"}]}, catalog)
    assert any("A编号" in e for e in errors)
    assert not any("B编号" in e for e in errors)


def test_group_documented_operation_is_not_a_form_field_whitelist():
    data = metadata()
    data["Entrys"][0]["Fields"].append({"Key": "FMaterialGroup", "LookUpObjectFormId": "BOS_FORMGROUP"})
    catalog = merge_target_metadata("material_group", data)
    assert catalog["field_authority"] == "target_operation_documentation"
    assert {f["path"] for f in catalog["fields"] if f["required"]} == {"FNumber", "FName"}
    assert not target_constraint_errors({"mappings": [{"target": p, "target_type": "text"} for p in ["FNumber", "FName", "NewTargetParameter"]]}, catalog)


@pytest.mark.parametrize("form", ["BD_MATERIAL", "", None])
def test_target_response_must_identify_requested_form(config, form):
    data = metadata()
    data["Id"] = form
    targets, _ = target_reader(data)
    with pytest.raises(ValueError, match="未以本地清单替代"):
        prepare_target_configuration(targets, bound(config))


def test_unbound_object_catalog_has_no_business_field_contract(admin):
    result = admin.get("/v1/integration/catalog")
    assert result.status_code == 200
    types = result.json()["types"]
    assert types
    assert all(t["fields"] == [] and t["field_authority"] == "unbound" for t in types)


def test_reconciliation_uses_saved_custom_mapping_not_local_field_list(config):
    from jev_workspace.core.integrations.reconciliation_projection import ReconciliationSelection, target_projection_spec
    value = bound(config, fields=[{"target": "Model.FExtensionText", "expression": {"kind": "constant", "value": "code"}}])
    selection = ReconciliationSelection(("Model.FExtensionText",), ("Model.FExtensionText",))
    selection.validate(value)
    assert selection.compare_fields(value)[0].name == "Model.FExtensionText"
    data = metadata()
    data["PkFieldName"] = "FID"
    spec = target_projection_spec(value, selection, data)
    assert spec["header"] == {"Model.FExtensionText": "FExtensionText"}


def test_expanded_metadata_does_not_expand_parameter_driven_payload(config):
    from jev_workspace.core.integrations.business_parameters import apply_business_parameters
    value = bound(config).to_dict()
    value["target_type"] = "other_out_stock"
    value["target_options"]["business_parameters"] = {"target": {"organization_code": "100"}, "mapping": {"owner_code": "100", "settle_currency_code": "CNY"}}
    instance = IntegrationConfig.from_dict(value)
    catalog = merge_target_metadata("other_out_stock", {"Id": "STK_MisDelivery", "Entrys": [{"Key": "Head", "EntityType": "HeadEntity", "Fields": [
        {"Key": "FOwnerIdHead", "LookUpObjectFormId": "ORG_Organizations"},
        {"Key": "FNewCurrencyId", "LookUpObjectFormId": "BD_Currency"},
    ]}]})
    result = apply_business_parameters(instance, field_catalog=catalog)
    assert [m.to_dict() for m in result.mappings] == [m.to_dict() for m in instance.mappings]


def test_grouping_discovery_uses_target_properties_not_business_field_names():
    data = {"Entrys": [{"Key": "Head", "Fields": [
        {"Key": "FCustomGrouping", "GroupFieldTableName": "T_CUSTOM_GROUP"},
        {"Key": "FOtherGrouping", "LookUpObjectFormId": "BOS_FORMGROUP"},
        {"Key": "FMaterialGroup"},
    ]}]}
    catalog = merge_target_metadata("material_group", data)
    assert {f["key"] for f in catalog["grouping_fields"]} == {"FCustomGrouping", "FOtherGrouping"}
    parameter = next(f for f in catalog["fields"] if f["path"] == "GroupFieldKey")
    assert "suggested_value" not in parameter  # ambiguous, never choose first
    data["Entrys"][0]["Fields"] = data["Entrys"][0]["Fields"][:1]
    single = merge_target_metadata("material_group", data)
    assert next(f for f in single["fields"] if f["path"] == "GroupFieldKey")["suggested_value"] == "FCustomGrouping"


def test_group_reader_forwards_explicit_target_field_without_name_whitelist():
    from jev_workspace.core.integrations.kingdee.inspection import KingdeeInspection
    reader = KingdeeInspection(None)
    calls = []
    def request(method, data):
        calls.append((method, data))
        return {"Result": {"ResponseStatus": {"IsSuccess": True}, "NeedReturnData": [{"FID": 1, "FNUMBER": "G1"}]}}
    reader._request = request
    assert reader.group_records("BD_MATERIAL", "FCustomGrouping")[0]["FID"] == 1
    assert calls == [("QueryGroupInfo", {"FormId": "BD_MATERIAL", "GroupFieldKey": "FCustomGrouping"})]
    with pytest.raises(ValueError):
        reader.group_records("BD_MATERIAL", "field; select")
    assert len(calls) == 1


@pytest.mark.parametrize("payload", [
    {"Model": {"FCustomIdentity": 12}},
    {"Model": {"fcustomidentity": "12"}},
    {"Model": {"Rows": [{"FCustomEntryIdentity": 1}]}}])
def test_create_only_checks_target_custom_identity(payload):
    from jev_workspace.core.integrations.kingdee.create_only import validate_new_identity
    data = {"Id": "CustomForm", "PkFieldName": "FCustomIdentity", "Entrys": [
        {"Key": "Head", "EntityType": "HeadEntity", "Fields": []},
        {"Key": "Rows", "EntityType": "EntryEntity", "EntryPkFieldName": "FCustomEntryIdentity", "Fields": []}]}
    with pytest.raises(ValueError, match="已有目标内码"):
        validate_new_identity(payload, data, "CustomForm")
    validate_new_identity({"Model": {"FID": 99, "FCustomIdentity": 0}}, data, "CustomForm")


def test_history_group_query_uses_original_payload_not_current_task(monkeypatch):
    from jev_workspace.core.integrations.targets import TargetProfiles, reference_binding
    profile = {"id": "target", "system": "kingdee", "base_url": "http://test.invalid/K3Cloud", "account_id": "acct"}
    calls = []
    reader = SimpleNamespace(group_records=lambda form, field: calls.append((form, field)) or [])
    targets = TargetProfiles(None)
    monkeypatch.setattr(targets, "_get", lambda profile_id: profile)
    monkeypatch.setattr(targets, "readonly_inspection", lambda config: (reader, "fingerprint"))
    result = targets.command_document_status(reference_binding(profile), "BD_MATERIAL", "1", "material_group", {"GroupFieldKey": "FOriginalGrouping"})
    assert result["kingdee_document_exists"] is False
    assert calls == [("BD_MATERIAL", "FOriginalGrouping")]
    with pytest.raises(ValueError):
        targets.command_document_status(reference_binding(profile), "BD_MATERIAL", "1", "material_group", {})
    assert len(calls) == 1



def test_group_reconciliation_accepts_custom_response_fields_without_whitelist(config):
    from jev_workspace.core.integrations.reconciliation_projection import ReconciliationSelection, target_projection_spec
    from jev_workspace.core.integrations.task_reconciliation import scan_target_projection
    value = deepcopy(config)
    value.update(target_type="material_group", target_actions=["Save"], mappings=[
        {"target": "GroupFieldKey", "expression": {"kind": "constant", "value": "FCustomGrouping"}},
        {"target": "FNumber", "expression": {"kind": "constant", "value": "G1"}},
        {"target": "FExtraAttribute", "expression": {"kind": "constant", "value": "extra"}}])
    instance = IntegrationConfig.from_dict(value)
    selection = ReconciliationSelection(("FNumber", "FExtraAttribute"), ("FNumber",))
    spec = target_projection_spec(instance, selection, {})
    calls = []
    reader = SimpleNamespace(group_records=lambda form, field: calls.append((form, field)) or [
        {"FID": 1, "FNUMBER": "G1", "FEXTRAATTRIBUTE": "extra"}])
    result = scan_target_projection(reader, "material_group", spec)
    assert result["rows"] == [{"FNumber": "G1", "FExtraAttribute": "extra", "_target_identity": "1"}]
    assert calls == [("BD_MATERIAL", "FCustomGrouping")]
    reader.group_records = lambda form, field: [{"FID": 1, "FNUMBER": "G1"}]
    with pytest.raises(ValueError, match="未返回选定字段"):
        scan_target_projection(reader, "material_group", spec)


@pytest.mark.parametrize("metadata,payload,message", [
    ({"Id":"Other","PkFieldName":"CustomId","Entrys":[]},{"Model":{}},"对象不一致"),
    ({"Id":"Form","PkFieldName":None,"Entrys":[]},{"Model":{}},"标识符"),
    ({"Id":"Form","PkFieldName":"CustomId","Entrys":[]},{"Model":{"CustomId":0,"customid":0}},"大小写重复"),
    ({"Id":"Form","PkFieldName":"CustomId","Entrys":[]},{"Model":{"CustomId":False}},"已有目标内码"),
])
def test_target_identity_evidence_rejects_ambiguous_or_invalid_values(metadata,payload,message):
    from jev_workspace.core.integrations.kingdee.create_only import validate_new_identity
    with pytest.raises(ValueError, match=message):
        validate_new_identity(payload, metadata, "Form")


def test_target_master_identity_also_obeys_create_only_policy():
    from jev_workspace.core.integrations.kingdee.create_only import validate_new_identity
    metadata = {"Id":"Form","PkFieldName":"CustomId","MasterPKFieldName":"CustomMasterId","Entrys":[]}
    with pytest.raises(ValueError, match="已有目标内码"):
        validate_new_identity({"Model":{"CustomMasterId":12}}, metadata, "Form")


def test_task_nonempty_flag_cannot_disable_confirmed_target_operation_requirement(config):
    value = bound(config, fields=[{"target":"Model.FExtensionText","required":False,"expression":{"kind":"constant","value":None}}])
    targets, _ = target_reader()
    resolved, catalog = prepare_target_configuration(targets, value)
    field = next(f for f in catalog["fields"] if f["path"] == "Model.FExtensionText")
    field["required"] = True
    field["requirement"] = {"level":"interface_required","hard_required":True,"source":"isolated target operation definition"}
    plan = ReadPlan("", ("s.RecordID",), {"s.RecordID":"s.RecordID"}, 50)
    result = preview_rows(resolved, plan, [{"s.RecordID":1}], field_catalog=catalog)
    assert result["errors"] and not result["documents"]
    field["required"] = False
    field["requirement"] = {"level":"recommended","hard_required":False}
    assert not preview_rows(resolved, plan, [{"s.RecordID":1}], field_catalog=catalog)["errors"]


def test_source_assembly_loads_live_organization_for_external_trigger(config):
    from jev_workspace.core.kingdee.sources import SourceMappings
    cfg = bound(config, fields=[{"target": "Model.FExtensionText", "expression": {
        "kind": "target_parameter", "value": "target.organization:number:100"}}])
    targets, _ = target_reader()
    resolved, catalog = prepare_target_configuration(targets, cfg)
    calls = []
    targets.organizations = lambda profile_id: calls.append(profile_id) or [{"number": "100"}]
    reader = SimpleNamespace(integration_sample=lambda source, plan: [{"s.RecordID": 1}])
    mappings = SourceMappings(SimpleNamespace(store=None, targets=targets), reader=reader)
    mappings._integration_read_plan = lambda *args, **kwargs: ({}, ReadPlan("", ("s.RecordID",), {"s.RecordID": "s.RecordID"}, 50))
    result = mappings.integration_preview(resolved, field_catalog=catalog, record_key="1", canonical_record_key=True)
    assert calls == ["bound-target"]
    assert result["documents"][0]["data"]["Model"]["FExtensionText"] == "100"
