import pytest

from jev_workspace.target_catalog import (
    merge_target_metadata,
    refresh_target_catalog,
    target_constraint_errors,
)


def meta():
    return {
        "Id": "PUR_PurchaseOrder",
        "Entrys": [
            {
                "Key": "FBillHead",
                "EntityType": "HeadEntity",
                "Fields": [
                    {"Key": "FBillNo", "MustInput": 0},
                    {"Key": "FDate", "MustInput": 1},
                    {
                        "Key": "FBillTypeID",
                        "MustInput": 1,
                        "LookUpObjectFormId": "BOS_BillType",
                    },
                ],
            }
        ],
    }


def test_live_metadata_not_local_required_or_missing_fields():
    result = merge_target_metadata("purchase_order", meta())
    field = next(x for x in result["fields"] if x["path"] == "Model.FBillTypeID.FNumber")
    assert field["required"] is False
    assert field["requirement"]["level"] == "business_required"
    assert not any(x["path"] == "Model.FSupplierId.FNumber" for x in result["fields"])
    assert target_constraint_errors({"mappings": [{"target":"Model.FSupplierId.FNumber"}]}, result)
    assert not target_constraint_errors({"mappings": []}, result)




def test_material_reference_scalar_alias_is_not_a_duplicate_required_field():
    metadata = {
        "Entrys": [{
            "Key": "FBillHead", "EntityType": "HeadEntity", "Fields": [
                {"Key": "FMaterialGroup", "MustInput": 1, "LookUpObjectFormId": "BOS_FORMGROUP"}
            ]
        }]
    }
    result = merge_target_metadata("material", metadata)
    assert not any(x["path"] == "Model.FMaterialGroup" for x in result["fields"])
    canonical = next(x for x in result["fields"] if x["path"] == "Model.FMaterialGroup.FNumber")
    assert canonical["required"] is False and canonical["available"] is True
    assert canonical["metadata_required"] is True
    errors = target_constraint_errors({"mappings": [{"target": "Model.FMaterialGroup"}]}, result)
    assert any("旧标量路径" in error and "Model.FMaterialGroup.FNumber" in error for error in errors)
    assert not target_constraint_errors({"mappings":[{"target":canonical["path"],"target_type":"text","scope":"header"}]},result)


def test_unknown_required_is_not_silently_discarded():
    value = meta()
    value["Entrys"][0]["Fields"].append(
        {
            "Key": "FCustomRequired",
            "MustInput": 1,
            "Name": [{"Key": 2052, "Value": "自定义必填"}],
        }
    )
    result = merge_target_metadata("purchase_order", value)
    custom = next(x for x in result["fields"] if x["key"] == "FCustomRequired")
    assert custom["metadata_required"] is True and custom["required"] is False
    assert custom["path"] == "Model.FCustomRequired"
    assert not result["additional_required"]
    assert not target_constraint_errors({"mappings":[{"target":custom["path"]}]},result)


def test_refresh_uses_bound_account_and_real_enumeration():
    observed = []

    class Reader:
        def business_info(self, form):
            observed.append(form)
            return meta()

        def _request(self, method, data):
            observed.append(method)
            assert data["FilterString"] == "FBillFormID = 'PUR_PurchaseOrder'"
            return [
                ["id", "CGDD01_SYS", "标准采购订单", "C", "A"],
                ["bad", "OLD", "已禁用", "C", "B"],
            ]

    class Targets:
        def readonly_inspection(self, config):
            assert (
                config.target_profile_id == "bound" and config.target_account == "local"
            )
            return Reader(), "fingerprint"

    result = refresh_target_catalog(
        Targets(),
        {
            "target_type": "purchase_order",
            "target_profile_id": "bound",
            "target_account": "local",
        },
    )
    assert observed == ["PUR_PurchaseOrder", "ExecuteBillQuery"]
    assert result["bill_types"] == [
        {"id": "id", "value": "CGDD01_SYS", "label": "标准采购订单"}
    ]
    assert (
        result["source"] == "Kingdee.QueryBusinessInfo"
        and result["target_written"] is False
    )


def test_material_refresh_exposes_account_bound_category_reference_directory():
    observed = []

    class Reader:
        def business_info(self, form):
            observed.append(("business_info", form))
            return {
                "Id": "BD_MATERIAL",
                "Entrys": [
                    {
                        "Key": "SubHeadEntity",
                        "EntityType": "SubHeadEntity",
                        "Fields": [
                            {
                                "Key": "FCategoryID",
                                "MustInput": 1,
                                "IsNewVisible": True,
                                "IsNewLock": False,
                                "LookUpObjectFormId": "BD_MATERIALCATEGORY",
                            }
                        ],
                    }
                ],
            }

        def _request(self, method, data):
            observed.append((method, data["FormId"]))
            assert data["FieldKeys"].startswith("FCategoryID,FNumber,FName")
            return [
                [237, "CHLB01_SYS", "原材料", "C", "A"],
                [239, "CHLB03_SYS", "自制半成品", "C", "A"],
            ]

    class Targets:
        def readonly_inspection(self, config):
            assert config.target_profile_id == "bound"
            assert config.target_account == "local"
            return Reader(), "fingerprint"

    result = refresh_target_catalog(
        Targets(),
        {
            "target_type": "material",
            "target_profile_id": "bound",
            "target_account": "local",
        },
    )
    assert observed == [
        ("business_info", "BD_MATERIAL"),
        ("ExecuteBillQuery", "BD_MATERIALCATEGORY"),
    ]
    assert result["reference_parameters"] == [
        {
            "path": "Model.SubHeadEntity.FCategoryID.FNumber",
            "label": "存货类别",
            "reference_form": "BD_MATERIALCATEGORY",
            "values": [
                {"id": "237", "value": "CHLB01_SYS", "label": "原材料"},
                {"id": "239", "value": "CHLB03_SYS", "label": "自制半成品"},
            ],
            "source": "Kingdee.ExecuteBillQuery",
            "description": "当前账套已审核、未禁用的存货类别编码；映射时传 FNumber。",
        }
    ]


def test_refresh_api_failures_do_not_fall_back(admin, app, monkeypatch):
    def fail(*args):
        raise RuntimeError("private-driver-secret")

    monkeypatch.setattr(app.state.kingdee_service.targets, "readonly_inspection", fail)
    response = admin.post(
        "/v1/integration/tasks/target-fields",
        json={
            "target_type": "supplier",
            "target_profile_id": "bound",
            "target_account": "local",
        },
    )
    assert response.status_code == 502
    assert "冒充成功" in response.json()["detail"]
    assert "private-driver-secret" not in response.text


def test_wrong_form_prevents_cross_object_query():
    with pytest.raises(ValueError, match="表单标识不一致"):
        refresh_target_catalog(
            None,
            {
                "target_type": "purchase_order",
                "target_profile_id": "bound",
                "target_account": "local",
                "target_options": {"route_review": {"form_id": "SAL_SaleOrder"}},
            },
        )


@pytest.mark.parametrize("kind,form", [("warehouse", "BD_STOCK"), ("unit_group", "BD_UNITGROUP"), ("unit", "BD_UNIT")])
def test_confirmed_master_forms_refresh_account_fields(kind, form):
    from jev_workspace.core.integrations.business_parameters import _FORM_DEFAULTS
    from jev_workspace.core.integrations.kingdee.catalog import target_fields
    from jev_workspace.core.services.kingdee import KingdeeService

    fields = target_fields("kingdee", kind)
    assert fields
    assert _FORM_DEFAULTS[kind] == form
    assert KingdeeService._TASK_DOCUMENT_FORMS[kind] == form
    assert kind not in KingdeeService._DOCUMENT_FORMS  # Never open legacy raw writes.
    observed = []
    entities = {
        "FBillHead": {"Key": "FBillHead", "EntityType": "HeadEntity", "Fields": []}
    }
    for field in fields:
        parts = field.path.removeprefix("Model.").split(".")
        entity_key = parts.pop(0) if parts[0].startswith("SubHeadEntity") else "FBillHead"
        remote_key = parts[0] if entity_key != "FBillHead" else parts.pop(0)
        entity = entities.setdefault(
            entity_key,
            {"Key": entity_key, "EntityType": "SubHeadEntity", "Fields": []},
        )
        entity["Fields"].append({
            "Key": remote_key,
            "MustInput": int(field.required),
            "DefValue": "",
            "Name": field.label,
            "IsNewVisible": True,
            "IsNewLock": False,
        })
    entities["FBillHead"]["Fields"].append(
        {"Key": "FAccountCustom", "MustInput": 1, "Name": "账套自定义"}
    )

    class Reader:
        def business_info(self, value):
            observed.append(value)
            return {"Id": form, "Entrys": list(entities.values())}

    class Targets:
        def readonly_inspection(self, config):
            assert config.target_profile_id == "bound" and config.target_account == "account"
            return Reader(), "fingerprint"

    result = refresh_target_catalog(Targets(), {
        "target_type": kind, "target_profile_id": "bound", "target_account": "account",
        "target_options": {"route_review": {"form_id": form}},
    })
    assert observed == [form]
    assert result["form_id"] == form and result["target_written"] is False
    assert result["fields"] and not result["unavailable_fields"]
    custom = next(f for f in result["fields"] if f.get("key") == "FAccountCustom")
    assert custom["metadata_required"] is True and not custom["required"]
    assert not result["additional_required"]
    assert ("Save", "Submit", "Audit") in result["action_chains"]


def test_unit_conversion_locked_fields_remain_narrow_adapter_contract():
    conversion = [
        {
            "Key": "FConvertType", "MustInput": 0, "DefValue": "0",
            "IsNewVisible": True, "IsNewLock": True,
            "Extends": [
                {"Value": "0", "Caption": "固定", "Invalid": False},
                {"Value": "1", "Caption": "浮动", "Invalid": False},
            ],
        },
        {
            "Key": "FDestUnitId", "MustInput": 0, "DefValue": "",
            "IsNewVisible": False, "IsNewLock": True,
            "LookUpObjectFormId": "BD_UNIT",
        },
        {
            "Key": "FCurrentUnitId", "MustInput": 0, "DefValue": "",
            "IsNewVisible": False, "IsNewLock": True,
            "LookUpObjectFormId": "BD_UNIT",
        },
        {
            "Key": "FConvertDenominator", "MustInput": 0, "DefValue": "1",
            "IsNewVisible": True, "IsNewLock": False,
        },
        {
            "Key": "FConvertNumerator", "MustInput": 0, "DefValue": "1",
            "IsNewVisible": True, "IsNewLock": False,
        },
    ]
    metadata = {
        "Entrys": [
            {
                "Key": "FBillHead", "EntityType": "HeadEntity",
                "Fields": [{
                    "Key": "FRoundType", "MustInput": 1,
                    "IsNewVisible": True, "IsNewLock": True,
                }],
            },
            {"Key": "SubHeadEntity", "EntityType": "SubHeadEntity", "Fields": conversion},
        ]
    }
    result = merge_target_metadata("unit", metadata)
    expected = {
        "Model.SubHeadEntity.FConvertType",
        "Model.SubHeadEntity.FDestUnitId.FNumber",
        "Model.SubHeadEntity.FCurrentUnitId.FNumber",
        "Model.SubHeadEntity.FConvertDenominator",
        "Model.SubHeadEntity.FConvertNumerator",
    }
    observed = {field["path"]: field for field in result["fields"]}
    assert expected <= set(observed)
    assert all(not observed[path]["required"] and observed[path]["available"] for path in expected)
    assert observed["Model.SubHeadEntity.FDestUnitId.FNumber"]["ui"]["new_locked"] is True
    assert observed["Model.SubHeadEntity.FDestUnitId.FNumber"]["ui"]["new_visible"] is False
    assert "Model.FRoundType" in observed
    assert not any(field.get("adapter_business_contract") for field in result["fields"])


def test_unsupported_route_cannot_report_successful_refresh():
    with pytest.raises(ValueError, match="支持目录"):
        refresh_target_catalog(None,{"target_type":"unsupported"})
    # Pure metadata projection must NOT require a local business-field catalogue.
    assert merge_target_metadata("new-protocol-form", meta())["fields"]


@pytest.mark.parametrize("kind", ["warehouse", "unit_group", "unit"])
def test_master_objects_catalog_has_fields_and_real_refresh_status(admin, kind):
    response = admin.get("/v1/integration/catalog")
    assert response.status_code == 200
    entry = next(x for x in response.json()["types"] if x["code"] == kind)
    assert entry["fields"] == [] and ["Save", "Submit", "Audit"] in entry["action_chains"]
    assert entry["field_authority"] == "unbound"
    assert entry["metadata_status"] == "account_metadata_required"


@pytest.mark.parametrize("kind", ["warehouse", "unit_group", "unit"])
def test_master_metadata_error_remains_failure(admin, app, monkeypatch, kind):
    def fail(*args):
        raise RuntimeError("secret-password")
    monkeypatch.setattr(app.state.kingdee_service.targets, "readonly_inspection", fail)
    response = admin.post("/v1/integration/tasks/target-fields", json={
        "target_type": kind, "target_profile_id": "bound", "target_account": "account",
    })
    assert response.status_code == 502 and "secret-password" not in response.text


def test_missing_mapping_explanation_is_specific_without_driver_leaks():
    from jev_workspace.public_errors import public_error
    message = public_error(ValueError("缺少目标必填字段：Model.FStockProperty、Model.FUnitGroupId.FNumber"))
    assert "仓库属性" in message and "所属组别" in message
    leaked = public_error(ValueError("缺少目标必填字段：Model.FNumber、private-password"))
    assert "private-password" not in leaked and "必填项" in leaked


def test_live_enum_values_are_exposed_and_literal_must_use_value():
    value = {
        "Entrys": [{
            "Key": "SubHeadEntity", "EntityType": "SubHeadEntity", "Fields": [
                {
                    "Key": "FErpClsID", "MustInput": 0,
                    "Extends": [
                        {"Value": "1", "Caption": "外购", "Invalid": False},
                        {"Value": "2", "Caption": "自制", "Invalid": False},
                        {"Value": "9", "Caption": "已禁用", "Invalid": True},
                    ],
                }
            ],
        }]
    }
    result = merge_target_metadata("material", value)
    field = next(x for x in result["fields"] if x["path"] == "Model.SubHeadEntity.FErpClsID")
    assert field["enum_values"] == [{"value": "1", "label": "外购"}, {"value": "2", "label": "自制"}]
    valid_errors = target_constraint_errors({"mappings": [{"target": field["path"], "expression": {"kind": "constant", "value": "2"}}]}, result)
    assert not any("有效枚举" in error for error in valid_errors)
    errors = target_constraint_errors({"mappings": [{"target": field["path"], "expression": {"kind": "constant", "value": "外购"}}]}, result)
    assert any("有效枚举" in error and "Value" in error for error in errors)


def test_multi_value_enum_accepts_comma_separated_live_values():
    metadata = {
        "Entrys": [{
            "Key": "HeadEntity", "EntityType": "HeadEntity", "Fields": [
                {
                    "Key": "FStockStatusType", "MustInput": 1,
                    "Extends": [
                        {"Value": "0", "Caption": "可用", "Invalid": False},
                        {"Value": "1", "Caption": "冻结", "Invalid": False},
                    ],
                }
            ],
        }]
    }
    result = merge_target_metadata("warehouse", metadata)
    field = next(x for x in result["fields"] if x["path"] == "Model.FStockStatusType")
    errors = target_constraint_errors(
        {"mappings": [{"target": field["path"], "expression": {"kind": "constant", "value": "0,1"}}]},
        result,
    )
    assert not any("有效枚举" in error for error in errors)


def test_required_detail_field_does_not_force_an_empty_target_collection():
    catalog = {
        "fields": [{
            "path": "Model.FBarCodeEntity_CMK[].FCodeType_CMK",
            "label": "条码类型",
            "required": True,
            "scope": "detail",
            "available": True,
            "enum_values": [],
        }],
        "additional_required": [],
    }
    assert target_constraint_errors({"mappings": []}, catalog) == []
    errors = target_constraint_errors({"mappings": [{
        "target": "Model.FBarCodeEntity_CMK[].FCodeType_CMK",
        "scope": "detail",
        "expression": {"kind": "constant", "value": "0"},
    }]}, catalog)
    assert not any("必填字段未映射" in error for error in errors)


def test_catalog_advertises_grouped_controlled_parameters(admin):
    response = admin.get("/v1/integration/catalog")
    assert response.status_code == 200
    groups = response.json()["global_parameter_groups"]
    assert groups and groups[0]["key"] == "account_defaults"
    assert {item["value"] for item in groups[0]["items"]} >= {"KCZT01_SYS", "PRE001", "1"}
    assert any(item["key"] == "kingdee.round_type_code" for item in groups[0]["items"])



def test_enum_directory_discovers_all_values_and_keeps_locked_fields_out_of_mappings():
    metadata = {
        "Entrys": [{
            "Key": "SubHeadEntity1", "EntityType": "SubHeadEntity", "Fields": [
                {
                    "Key": "FSNGenerateTime", "Name": [{"Key": 2052, "Value": "序列号生成时机"}],
                    "MustInput": 0, "DefValue": "1", "IsNewVisible": True, "IsNewLock": False,
                    "Extends": [
                        {"Value": "1", "Caption": "自动生成", "Invalid": False},
                        {"Value": "2", "Caption": "预先生成", "Invalid": False},
                    ],
                },
                {
                    "Key": "FSNManageType", "Name": [{"Key": 2052, "Value": "序列号管理范围"}],
                    "MustInput": 0, "DefValue": "1", "IsNewVisible": False, "IsNewLock": True,
                    "Extends": [
                        {"Value": "1", "Caption": "管理每个事务的序列号", "Invalid": False},
                        {"Value": "2", "Caption": "仅管理发货序列号", "Invalid": False},
                    ],
                },
            ],
        }]
    }
    result = merge_target_metadata("material", metadata)
    params = {item["key"]: item for item in result["enum_parameters"]}
    assert params["FSNGenerateTime"]["values"] == [
        {"value": "1", "label": "自动生成"},
        {"value": "2", "label": "预先生成"},
    ]
    assert params["FSNManageType"]["label"] == "序列号管理范围"
    assert params["FSNManageType"]["values"][0]["label"] == "管理每个事务的序列号"
    assert params["FSNManageType"]["editable"] is True
    assert params["FSNManageType"]["locked"] is True
    assert any(field["path"].endswith("FSNGenerateTime") for field in result["fields"])
    assert any(field["path"].endswith("FSNManageType") for field in result["fields"])


def test_hidden_locked_required_field_is_not_reported_as_uncovered_blocker():
    metadata = {
        "Entrys": [{
            "Key": "SubHeadEntity1", "EntityType": "SubHeadEntity", "Fields": [
                {
                    "Key": "FUnitConvertDir", "MustInput": 0,
                    "IsNewVisible": True, "IsNewLock": False,
                    "Extends": [{"Value": "1", "Caption": "正向", "Invalid": False}],
                },
                {
                    "Key": "FSNManageType", "MustInput": 1,
                    "IsNewVisible": False, "IsNewLock": True,
                    "Extends": [{"Value": "1", "Caption": "管理每个事务", "Invalid": False}],
                },
                {
                    "Key": "FVisibleRequired", "MustInput": 1,
                    "IsNewVisible": True, "IsNewLock": False,
                },
            ],
        }]
    }
    result = merge_target_metadata("material", metadata)
    fields = {item["key"]:item for item in result["fields"]}
    assert fields["FSNManageType"]["metadata_required"] is True
    assert fields["FVisibleRequired"]["metadata_required"] is True
    assert not result["additional_required"]
    assert not target_constraint_errors({"mappings":[]},result)


@pytest.mark.parametrize("kind", ["supplier", "warehouse"])
def test_organization_requirements_are_account_specific_not_static(kind, config):
    from jev_workspace.core.integrations.configuration import IntegrationConfig
    from jev_workspace.core.integrations.kingdee.catalog import target_fields
    from jev_workspace.core.integrations.preview import validate_target

    fields = target_fields("kingdee", kind)
    organizations = {"Model.FCreateOrgId.FNumber", "Model.FUseOrgId.FNumber"}
    assert {field.path for field in fields if field.path in organizations} == organizations
    assert all(not field.required for field in fields if field.path in organizations)
    config["target_type"] = kind
    config["target_actions"] = ["Save"]
    config["mappings"] = [
        {"target": field.path, "scope": field.scope, "target_type": field.value_type,
         "expression": {"kind": "constant", "value": "test"}}
        for field in fields if field.required
    ]
    validate_target(IntegrationConfig.from_dict(config))


@pytest.mark.parametrize("kind", ["supplier", "warehouse"])
def test_visible_required_organization_is_still_enforced_by_live_account(kind):
    metadata = {"Entrys": [{"Key": "FBillHead", "EntityType": "HeadEntity", "Fields": [
        {"Key": "FNumber", "MustInput": 1},
        {"Key": "FCreateOrgId", "MustInput": 1, "IsNewVisible": True,
         "IsNewLock": False, "LookUpObjectFormId": "ORG_Organizations"},
        {"Key": "FUseOrgId", "MustInput": 1, "IsNewVisible": False,
         "IsNewLock": True, "LookUpObjectFormId": "ORG_Organizations"},
    ]}]}
    result = merge_target_metadata(kind, metadata)
    create = next(field for field in result["fields"] if field["path"] == "Model.FCreateOrgId.FNumber")
    assert create["required"] is False and create["metadata_required"] is True
    assert create["requirement"]["level"] == "business_required"
    assert any(field["path"] == "Model.FUseOrgId.FNumber" for field in result["fields"])
    assert not target_constraint_errors({"mappings": []}, result)


def test_refresh_returns_all_target_observations_separate_from_legacy_projection():
    class Reader:
        def business_info(self, form):
            assert form == 'BD_STOCK'
            return {'Id': form, 'Entrys': [{'Key':'CustomHeader','EntityType':'HeadEntity','Fields':[
                {'Key':'FUnlistedOptional','MustInput':'false','FieldType':231},
                {'Key':'FHidden','MustInput':1,'IsNewVisible':'false','IsNewLock':'true'},
                {'Key':'FRef','LookUpObjectFormId':'CUSTOM_FORM'}]}]}
    class Targets:
        def readonly_inspection(self, config):
            assert config.target_account == 'account'
            assert config.target_profile_id == 'profile'
            return Reader(), 'binding-hash'
    value=refresh_target_catalog(Targets(),{'target_type':'warehouse','target_profile_id':'profile','target_account':'account','include_observation':True})
    observed=value['target_observation']
    assert observed['coverage']['observed_field_count'] == 3
    assert observed['coverage']['raw_field_count'] == 3
    assert observed['account_id'] == value['account_id'] == 'account'
    assert observed['profile_id'] == value['profile_id'] == 'profile'
    assert observed['binding_fingerprint'] == value['binding_fingerprint'] == 'binding-hash'
    assert observed['operation_schema_status'] == 'not_provided_by_QueryBusinessInfo'
    assert [row['path'] for row in observed['fields']] == ['Model.FUnlistedOptional','Model.FHidden','Model.FRef']
    assert all('raw' not in row for row in observed['fields'])
    assert value['target_written'] is False
    compact=refresh_target_catalog(Targets(),{'target_type':'warehouse','target_profile_id':'profile','target_account':'account'})['target_observation']
    assert compact['fields_included'] is False and 'fields' not in compact
    assert compact['coverage']==observed['coverage']
    assert compact['metadata_digest']==observed['metadata_digest']

@pytest.mark.parametrize('kind,form,label,bill_key', [
    ('production_in_stock', 'SP_InStock', '简单生产入库', 'FBillType'),
    ('sales_out_stock', 'SAL_OUTSTOCK', '销售出库', 'FBillTypeID'),
])
def test_inventory_directory_follows_the_bound_form(kind, form, label, bill_key):
    from jev_workspace.management import catalog
    from jev_workspace.core.integrations.business_parameters import _FORM_DEFAULTS
    from jev_workspace.core.integrations.kingdee.catalog import target_field_paths
    from jev_workspace.core.integrations.kingdee.inspection import OBJECTS
    from jev_workspace.core.services.kingdee import KingdeeService, KingdeeRequestError
    from jev_workspace.target_catalog import FORM_IDS, target_catalog_identity

    item = next(x for x in catalog()['types'] if x['code'] == kind)
    assert item['fields'] == [] and item['field_authority'] == 'unbound'
    assert (item['form_id'], item['label']) == OBJECTS[kind] == (form, label)
    assert FORM_IDS[kind] == _FORM_DEFAULTS[kind] == form
    assert ('Save', 'Submit', 'Audit') in item['action_chains']
    request = dict(request_id='probe', source_system='nx', document_type=kind, form_id=form,
                   source_document_id='1', data={'Model': {bill_key: {'FNumber': 'TYPE'}}})
    assert KingdeeService._validate_request(request, allow_task=True)['form_id'] == form
    if kind == 'production_in_stock':
        with pytest.raises(KingdeeRequestError):
            KingdeeService._validate_request(request)
        with pytest.raises(KingdeeRequestError, match='不匹配'):
            KingdeeService._validate_request(dict(request, form_id='PRD_INSTOCK'), allow_task=True)
        with pytest.raises(ValueError, match='表单标识不一致'):
            target_catalog_identity(dict(target_type=kind, target_profile_id='p', target_account='a',
                                         target_options={'route_review': {'form_id': 'PRD_INSTOCK'}}))
    hints = target_field_paths('kingdee', kind)
    assert 'Model.' + bill_key + '.FNumber' in hints
    assert not any('FMoBillNo' in path for path in hints)
    metadata = {'Id': form, 'Entrys': [
        {'Key': 'FBillHead', 'EntityType': 'HeadEntity', 'Fields': [
            {'Key': bill_key, 'LookUpObjectFormId': 'BOS_BillType', 'MustInput': 1}]},
        {'Key': 'FEntity', 'EntityType': 'EntryEntity', 'Fields': [{'Key': 'FRealQty'}]},
    ]}
    if kind == 'production_in_stock':
        metadata['Entrys'][1]['Fields'].append({'Key': 'FWorkShopId1', 'LookUpObjectFormId': 'BD_Department', 'MustInput': 1})
    else:
        metadata['Entrys'].extend([
            {'Key': 'SubHeadEntity', 'EntityType': 'SubHeadEntity', 'Fields': [
                {'Key': 'FSettleCurrID', 'LookUpObjectFormId': 'BD_Currency'}]},
            {'Key': 'FOutStockTrace', 'EntityType': 'EntryEntity', 'Fields': [{'Key': 'FCarryBillNo', 'MustInput': 1}]},
        ])
    fields = {x['path']: x for x in merge_target_metadata(kind, metadata)['fields']}
    assert fields[f'Model.{bill_key}.FNumber']['reference_form'] == 'BOS_BillType'
    assert fields['Model.FEntity[].FRealQty']['requirement']['level'] == 'recommended'
    assert not any(x['required'] for x in fields.values())
    assert 'Model.FEntity[].FPrice' not in fields  # Missing at target: never injected from offline hints.
    if kind == 'production_in_stock':
        assert fields['Model.FEntity[].FWorkShopId1.FNumber']['scope'] == 'detail'
    else:
        assert fields['Model.SubHeadEntity.FSettleCurrID.FNumber']['scope'] == 'header'
        assert fields['Model.FOutStockTrace[].FCarryBillNo']['requirement']['level'] == 'conditional_required'
        assert 'Model.FEntity[].FTaxPrice' in hints and 'Model.FEntity[].FEntryTaxRate' in hints


@pytest.mark.parametrize("code,attempts,reason", [("kingdee_network_error", 2, "重试一次"), ("kingdee_auth_failed", 1, "鉴权")])
def test_refresh_limits_read_retry_and_redacts(admin, app, monkeypatch, code, attempts, reason):
    from jev_workspace.core.integrations.kingdee.client import KingdeeClientError
    from unittest.mock import Mock
    fail = Mock(side_effect=KingdeeClientError(code, "do-not-expose"))
    monkeypatch.setattr(app.state.kingdee_service.targets, "readonly_inspection", fail)
    response = admin.post("/v1/integration/tasks/target-fields", json={
        "target_type": "supplier", "target_profile_id": "bound", "target_account": "local"})
    assert response.status_code == 502 and reason in response.text and "do-not-expose" not in response.text
    assert fail.call_count == attempts
