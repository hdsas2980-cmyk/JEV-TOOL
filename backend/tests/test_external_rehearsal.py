"""Release gates for the read-only rehearsal and the public Apifox snapshot."""

import json
import sys
from pathlib import Path

import pytest

from jev_workspace.gateway.actions import CATALOG

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from verify_save_projection import rehearse, verify


def field(path, kind="text", allowed=True):
    return {"path": path, "value_type": kind, "mapping_supported": allowed}


def test_projection_roundtrips_typed_header_and_one_detail_without_values():
    items = [
        field("Model.FNumber"),
        field("Model.FDate", "datetime"),
        field("Model.FEntity[].FQty", "decimal"),
        field("Model.FEntity[].FUnit.FNumber"),
        field("Model.FEntity[].FEnabled", "boolean"),
    ]
    report = rehearse(items, {x["path"].casefold() for x in items})
    assert report["shape_complete"] and report["serialized_paths"] == 5
    assert not report["write_verified"] and "FIXTURE" not in json.dumps(report)


def test_projection_distinguishes_missing_ambiguous_unknown_and_special_fields():
    fields = [
        field("Model.FId"),
        field("Model.FID"),
        field("Model.FTime", None),
        field("Model.FEntity[].FSerial[].FCode"),
        field("Model.FAux", allowed=False),
    ]
    report = rehearse(fields, {f["path"].lower() for f in fields} | {"model.missing"})
    assert report["issues"] == {
        "model.fid": "ambiguous",
        "model.ftime": "conversion_required",
        "model.faux": "special_codec",
        "model.missing": "unmatched",
    }
    assert report["serialized_paths"] == 1 and not report["shape_complete"]


def test_projection_roundtrips_multiple_collections_in_one_document():
    paths = {"model.products[].number", "model.traces[].number"}
    report = rehearse(
        [field("Model.Products[].Number"), field("Model.Traces[].Number")], paths
    )
    assert report["serialized_paths"] == 2 and report["shape_complete"]
    assert report["detail_sets"] == ["Model.Products", "Model.Traces"]
    with pytest.raises(ValueError, match="Save"):
        verify({"Id": "other"}, {})


def test_external_apifox_snapshot_covers_module_catalog_and_preserves_nx_contract():
    def load(name):
        return json.loads((ROOT / "docs" / name).read_text("utf8"))

    spec = load("jev-external-apifox.openapi.json")
    nx = load("integration-nx-apifox.openapi.json")
    assert spec["components"] == nx["components"]
    execution = nx["paths"]["/g/modules/integration/executions"]["post"]
    examples = execution["requestBody"]["content"]["application/json"]["examples"]
    assert all(item["value"].get("operation") for item in examples.values())
    assert examples["master_batch"]["value"]["operation"] == "auto"
    assert all(spec["paths"][p] == op for p, op in nx["paths"].items())
    expected = {(v["path"], v["method"].lower()) for v in CATALOG} | {
        ("/v1/auth/login", "post"),
        ("/v1/auth/logout", "post"),
        ("/v1/auth/token-clock", "get"),
        ("/g/wmmg", "get"),
    }
    assert {(p, m) for p, methods in spec["paths"].items() for m in methods} == expected
    for p, m in expected:
        action = spec["paths"][p][m]
        assert action["security"] == (
            [] if p == "/v1/auth/login" else [{"JEVBearer": []}]
        )
        if m == "post" and p != "/v1/auth/logout":
            assert action["requestBody"]["content"]
        if "/ocr/" in p and m == "post":
            assert set(action["requestBody"]["content"]) == {
                "application/x-www-form-urlencoded",
                "multipart/form-data",
            }

    def check_refs(value):
        if isinstance(value, dict):
            if "$ref" in value:
                assert value["$ref"].startswith("#/")
                target = spec
                for part in value["$ref"][2:].split("/"):
                    target = target[part]
            for child in value.values():
                check_refs(child)
        elif isinstance(value, list):
            for child in value:
                check_refs(child)

    check_refs(spec)


def test_dingtalk_examples_match_gateway_and_inline_schemas():
    from jev_workspace.collection.ding_admin_contracts import REQUESTS

    api = json.loads((ROOT / 'docs/jev-external-apifox.openapi.json').read_text('utf8'))
    for item in CATALOG:
        if item['module'] != 'dingtalk':
            continue
        path = item['path']
        slug = path.removeprefix('/g/modules/dingtalk/')
        body = api['paths'][path]['post']['requestBody']['content']['application/json']
        schema = body['schema']
        assert '$ref' not in str(schema) and '$defs' not in str(schema)
        assert set(schema['properties']) == set(REQUESTS[slug].model_fields)
        if slug == 'batch/confirm':
            assert 'example' not in body and schema['properties']['confirm']['enum'] == [True]
        else:
            assert body['example'] == item['example']['json']
            REQUESTS[slug].model_validate(body['example'])
        if slug in {'batch/preview', 'batch/confirm'}:
            rows = schema['properties']['rows']['items']['oneOf']
            variants = {r['properties']['action']['enum'][0]: r for r in rows}
            for example in item['example']['json']['rows']:
                row = variants[example['action']]['properties']
                assert set(example['changes']) <= set(row['changes']['properties'])
