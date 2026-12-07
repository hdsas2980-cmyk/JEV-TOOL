from copy import deepcopy

import pytest

from jev_workspace.core.integrations.kingdee.metadata import (
    metadata_bool,
    normalize_business_info,
)


def entity(key="Header", kind="HeadEntity", parent=None, fields=None):
    value = {"Key": key, "EntityType": kind, "Fields": fields or []}
    if parent is not None:
        value["ParentKey"] = parent
    return value


def observation(*entities):
    return normalize_business_info({"Id": "TEST_FORM", "Entrys": list(entities)})


@pytest.mark.parametrize(
    "value,expected",
    [
        (True, True),
        (False, False),
        (1, True),
        (0, False),
        ("true", True),
        ("false", False),
        ("0", False),
        (" FALSE ", False),
        ("1", True),
        (None, None),
        ("", None),
        ("unrecognized", None),
        (2, None),
        ([], None),
        ({}, None),
    ],
)
def test_boolean_is_tristate_not_python_truthiness(value, expected):
    assert metadata_bool(value) is expected


def test_no_local_whitelist_and_preserve_nonrequired_fields():
    fields = [
        {"Key": "FPlain", "MustInput": 0, "FieldType": 231},
        {"Key": "FAnyReference", "LookUpObjectFormId": "CUSTOM_FORM"},
        {"Key": "FAnyEnum", "Extends": [{"Value": "A", "Caption": "普通"}]},
        {"Key": "FNewField", "MustInput": "false"},
    ]
    result = observation(entity(fields=fields))
    assert [row["key"] for row in result["fields"]] == [f["Key"] for f in fields]
    assert result["coverage"] == {
        "raw_field_count": 4,
        "observed_field_count": 4,
        "projectable_identity_count": 4,
        "unresolved_identity_count": 0,
    }
    assert result["fields"][1]["shape"] == "reference"
    assert result["fields"][3]["requirement"]["form_required"] is False


def test_requirement_keeps_form_input_distinct_from_api_contract():
    result = observation(
        entity(
            fields=[
                {"Key": "FRequired", "MustInput": 1, "ConditionType": "2"},
                {"Key": "FOptional", "MustInput": 0},
            ]
        )
    )
    required, optional = result["fields"]
    assert required["requirement"]["level"] == "business_required"
    assert required["requirement"]["api_required"] is None
    assert required["requirement"]["conditional_rule"]["kind"] == "target_business_validation"
    assert required["requirement"]["raw_condition_type"] == "2"
    assert optional["requirement"]["level"] == "unknown"
    assert result["operation_schema_status"] == "not_provided_by_QueryBusinessInfo"


@pytest.mark.parametrize("hidden,locked", [(False, True), ("false", "true"), (0, 1)])
def test_hidden_and_locked_are_not_api_writability(hidden, locked):
    row = observation(
        entity(fields=[{"Key": "FHidden", "IsNewVisible": hidden, "IsNewLock": locked}])
    )["fields"][0]
    assert row["projectable_identity"]
    assert row["ui"]["new_visible"] is False
    assert row["ui"]["new_locked"] is True
    assert row["api_writable"] is None


def test_header_and_nested_entity_paths_use_types_and_parent_links():
    result = observation(
        entity(key="UnusualHeader", fields=[{"Key": "FNo"}]),
        entity("Detail", "EntryEntity", "UnusualHeader", [{"Key": "FQty"}]),
        entity("Plan", "SubEntryEntity", "Detail", [{"Key": "FDate"}]),
        entity("Finance", "SubHeadEntity", "UnusualHeader", [{"Key": "FCurrency"}]),
    )
    assert [f["path"] for f in result["fields"]] == [
        "Model.FNo",
        "Model.Detail[].FQty",
        "Model.Detail[].Plan[].FDate",
        "Model.Finance.FCurrency",
    ]
    assert result["fields"][2]["collection_paths"] == [
        "Model.Detail[]",
        "Model.Detail[].Plan[]",
    ]
    assert result["fields"][2]["scope"] == "detail"
    assert result["fields"][3]["scope"] == "header"


def test_malformed_entities_and_fields_remain_visible_not_silently_discarded():
    result = observation(
        entity("A", "EntryEntity", "B", [{"Key": "FNo"}]),
        entity("B", "EntryEntity", "A", [{"Key": "FNo"}]),
        entity("Missing", "SubHeadEntity", "Gone", [{"Key": "FNo"}]),
        entity("Future", "UnknownType", fields=[{"Key": "FNo"}]),
        entity(
            "Head",
            fields=[{"Key": "F..Bad"}, None, {"Key": "FNo", "EntityKey": "Other"}],
        ),
    )
    assert len(result["fields"]) == 7
    assert result["coverage"]["unresolved_identity_count"] == 7
    assert all(row["issues"] for row in result["fields"])
    assert result["fields"][-2]["raw"] is None


def test_duplicate_casefolded_field_paths_are_ambiguous():
    result = observation(entity(fields=[{"Key": "FNo"}, {"Key": "fno"}]))
    assert result["coverage"]["unresolved_identity_count"] == 2
    assert all("ambiguous_field_path" in row["issues"] for row in result["fields"])


def test_duplicate_entity_keys_never_pick_one_arbitrarily():
    result = observation(
        entity("Head", fields=[{"Key": "FNo"}]),
        entity("head", fields=[{"Key": "FNo"}]),
        entity("Line", "EntryEntity", "HEAD", [{"Key": "FQty"}]),
    )
    assert result["coverage"]["unresolved_identity_count"] == 3


def test_enum_invalid_string_false_is_not_discarded_or_rewritten():
    result = observation(
        entity(
            fields=[
                {
                    "Key": "FSNManageType",
                    "Name": [{"Key": "2052", "Value": "目标原名"}],
                    "Extends": [
                        {"Value": "1", "Caption": "目标原文", "Invalid": "false"},
                        {"Value": "2", "Invalid": "true"},
                        {"Value": 0, "Invalid": None},
                    ],
                }
            ]
        )
    )
    row = result["fields"][0]
    assert row["label"] == "目标原名"
    assert [v["invalid"] for v in row["enums"]] == [False, True, None]
    assert row["enums"][0]["label"] == "目标原文"


def test_type_hint_does_not_claim_reference_is_text_or_bool_is_char():
    rows = observation(
        entity(
            fields=[
                {
                    "Key": "FReference",
                    "FieldType": 127,
                    "ElementType": 13,
                    "LookUpObjectFormId": "BD_TEST",
                },
                {"Key": "FCheck", "FieldType": 175, "ElementType": 8},
            ]
        )
    )["fields"]
    assert rows[0]["type_evidence"]["storage_hint"] == "integer"
    assert rows[0]["type_evidence"]["api_type"] is None
    assert rows[1]["type_evidence"]["api_type"] is None


@pytest.mark.parametrize("default", [None, "", 0, False, "0", "server_formula()"])
def test_default_observation_does_not_authorize_omission(default):
    row = observation(entity(fields=[{"Key": "FDefault", "DefValue": default}]))[
        "fields"
    ][0]
    assert row["default_evidence"] == {
        "declared": True,
        "value": default,
        "api_omission_allowed": None,
    }


def test_pure_deterministic_and_detached():
    metadata = {
        "Id": "Test",
        "Entrys": [entity(fields=[{"Key": "FNo", "MustInput": 0}])],
        "Operations": [{"OperationNumber": "Save"}],
    }
    original = deepcopy(metadata)
    result = normalize_business_info(metadata)
    assert metadata == original
    assert (
        result["metadata_digest"]
        == normalize_business_info(metadata)["metadata_digest"]
    )
    result["fields"][0]["raw"]["Key"] = "changed"
    result["operations"][0]["OperationNumber"] = "changed"
    assert metadata == original
    metadata["Entrys"][0]["Fields"].append({"Key": "FMore"})
    assert (
        result["metadata_digest"]
        != normalize_business_info(metadata)["metadata_digest"]
    )


@pytest.mark.parametrize(
    "metadata", [{}, {"Entrys": None}, {"Entrys": [None]}, {"Entrys": [{"Fields": {}}]}]
)
def test_invalid_response_does_not_become_empty_catalog(metadata):
    with pytest.raises(ValueError):
        normalize_business_info(metadata)


@pytest.mark.parametrize(
    "form,rule,level,hard",
    [
        (0, {"required": True}, "interface_required", True),
        (
            1,
            {"required": True, "condition": {"field": "FUseFeature", "equals": True}},
            "conditional_required",
            False,
        ),
        (0, {"required": False}, "optional", False),
        (1, {"required": False}, "business_required", False),
        (0, {"recommended": True}, "recommended", False),
        (0, {"required": "false"}, "optional", False),
        (1, None, "business_required", False),
        (0, None, "unknown", False),
    ],
)
def test_requirement_categories_have_distinct_evidence_and_gate(
    form, rule, level, hard
):
    from jev_workspace.core.integrations.kingdee.metadata import classify_requirement

    if rule is not None:
        rule = {"source": "test-target.operation-definition", **rule}
    result = classify_requirement({"MustInput": form}, rule)
    assert result["level"] == level
    assert result["hard_required"] is hard
    assert result["form_required"] == bool(form)
    if rule and rule.get("condition"):
        assert result["conditional_rule"] == rule["condition"]


def test_operation_rule_without_source_cannot_create_a_required_gate():
    from jev_workspace.core.integrations.kingdee.metadata import classify_requirement

    with pytest.raises(ValueError, match="来源依据"):
        classify_requirement({"MustInput": 0}, {"required": True})


def test_primary_keys_and_unrecognized_target_properties_are_not_lost():
    metadata = {
        "Id": "TEST_FORM",
        "PkFieldName": "FID",
        "MasterPKFieldName": "FMASTERID",
        "PkFieldType": "Int64",
        "FutureProperty": {"flag": True},
        "Entrys": [
            {
                "Key": "Lines",
                "EntityType": "EntryEntity",
                "EntryPkFieldName": "FEntryID",
                "EntryName": "Entries",
                "SeqFieldKey": "FSEQ",
                "Fields": [{"Key": "FNo"}],
            }
        ],
    }
    result = normalize_business_info(metadata)
    assert result["form_properties"]["PkFieldName"] == "FID"
    assert result["form_properties"]["FutureProperty"] == {"flag": True}
    assert result["entities"][0]["primary_key"]["key"] == "FEntryID"
    assert result["entities"][0]["property_name"] == "Entries"
    assert result["entities"][0]["sequence_key"] == "FSEQ"


def test_decimal_metadata_preserved_exactly_and_hash_is_type_sensitive():
    from decimal import Decimal

    raw = Decimal("0.100000000000000000000000000001")
    make = lambda value: observation(
        entity(fields=[{"Key": "FNumber", "DefValue": value}])
    )
    result = make(raw)
    assert result["fields"][0]["default_evidence"]["value"] == raw
    assert result["metadata_digest"] != make(str(raw))["metadata_digest"]
    assert result["metadata_digest"] != make(float(raw))["metadata_digest"]
    assert result["metadata_digest"] == make(raw)["metadata_digest"]
