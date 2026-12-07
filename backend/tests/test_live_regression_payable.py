"""Payable acceptance tests use synthetic values; no real business writes."""

import importlib
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("integration_live_payable")


def field(key, prop):
    return {"Key": key, "PropertyName": prop}


@pytest.fixture
def case():
    ret = {
        "Entrys": [
            {
                "Key": "FBillHead",
                "EntityType": "HeadEntity",
                "EntryName": "Head",
                "Fields": [
                    field("FBillNo", "BillNo"),
                    field("FDocumentStatus", "State"),
                ],
            },
            {
                "Key": "FPURMRBENTRY",
                "EntityType": "EntryEntity",
                "EntryName": "ReturnRows",
                "TableName": "T_RETURN_ENTRY",
                "Fields": [field("FPrice", "Price"), field("FTAXPRICE", "TaxPrice")],
            },
        ]
    }
    ap = {
        "Entrys": [
            {
                "Key": "FBillHead",
                "Fields": [
                    field("FBillNo", "Number"),
                    field("FDOCUMENTSTATUS", "State"),
                ],
            },
            {
                "Key": "FEntityDetail",
                "EntryName": "PayableRows",
                "Fields": [field("FPrice", "Price"), field("FTaxPrice", "TaxPrice")],
            },
        ],
        "LinkSet": {
            "LinkEntitys": [{"ParentEntityKey": "FEntityDetail", "Key": "Links"}]
        },
    }
    sent = {
        "Model": {
            "FBillNo": "RET1",
            "FPURMRBENTRY": [
                {"FPrice": 2, "FTAXPRICE": 2.26},
                {"FPrice": 3, "FTAXPRICE": 3.39},
            ],
        }
    }
    view = {
        "Id": 10,
        "BillNo": "RET1",
        "State": "C",
        "ReturnRows": [
            {"Id": 101, "Price": "2.000", "TaxPrice": "2.260"},
            {"Id": 102, "Price": "3.000", "TaxPrice": "3.390"},
        ],
    }
    rows = [
        {
            "Price": r["Price"],
            "TaxPrice": r["TaxPrice"],
            "Links": [
                {"SBillId": "10", "SId": str(r["Id"]), "STableName": "T_RETURN_ENTRY"}
            ],
        }
        for r in view["ReturnRows"]
    ]
    return (
        ret,
        ap,
        sent,
        view,
        [{"Id": 20, "Number": "AP1", "State": "A", "PayableRows": rows}],
    )


def test_exact_source_entry_and_both_prices_verified(module, case):
    before = deepcopy(case)
    result = module.compare_return_payable_prices(*case)
    assert result["status"] == "verified"
    assert len(result["checks"]) == 4
    assert result["payables"][0]["status"] == "A"  # Not claimed as payable Audit.
    assert case == before


@pytest.mark.parametrize("value", ["0", "1", "-2"])
def test_missing_or_wrong_price_is_not_pass(module, case, value):
    case[4][0]["PayableRows"][0]["Price"] = value
    assert module.compare_return_payable_prices(*case)["status"] == "mismatch"


def test_tax_price_also_required(module, case):
    case[4][0]["PayableRows"][0]["TaxPrice"] = "0"
    assert module.compare_return_payable_prices(*case)["status"] == "mismatch"


def test_price_swapped_between_entries_fails(module, case):
    rows = case[4][0]["PayableRows"]
    rows[0]["Price"], rows[1]["Price"] = rows[1]["Price"], rows[0]["Price"]
    assert module.compare_return_payable_prices(*case)["status"] == "mismatch"


@pytest.mark.parametrize("mode", ["wrong_bill", "wrong_table", "none"])
def test_bill_number_only_is_not_identity(module, case, mode):
    for row in case[4][0]["PayableRows"]:
        if mode == "wrong_bill":
            row["Links"][0]["SBillId"] = "11"
        if mode == "wrong_table":
            row["Links"][0]["STableName"] = "T_OTHER_ENTRY"
        if mode == "none":
            row["Links"] = []
    assert module.compare_return_payable_prices(*case)["status"] == "not_generated"


@pytest.mark.parametrize(
    "mode",
    [
        "missing_price",
        "missing_sent_price",
        "nan",
        "duplicate",
        "split",
        "merged",
        "missing_row",
        "unknown_entry",
    ],
)
def test_incomplete_or_unsupported_never_green(module, case, mode):
    rows = case[4][0]["PayableRows"]
    if mode == "missing_price":
        del rows[0]["Price"]
    if mode == "missing_sent_price":
        del case[2]["Model"]["FPURMRBENTRY"][0]["FPrice"]
    if mode == "nan":
        rows[0]["Price"] = "NaN"
    if mode == "duplicate":
        case[4].append(deepcopy(case[4][0]))
    if mode == "split":
        rows.append(deepcopy(rows[0]))
    if mode == "merged":
        rows[0]["Links"].append(deepcopy(rows[1]["Links"][0]))
    if mode == "missing_row":
        rows.pop()
    if mode == "unknown_entry":
        rows[0]["Links"][0]["SId"] = "999"
    assert module.compare_return_payable_prices(*case)["status"] == "unverified"


def test_no_payable_not_generated(module, case):
    assert (
        module.compare_return_payable_prices(*case[:4], [])["status"] == "not_generated"
    )


def test_return_price_not_same_as_sent_cannot_pass(module, case):
    case[3]["ReturnRows"][0]["Price"] = 1
    assert module.compare_return_payable_prices(*case)["status"] == "unverified"


def test_return_not_audited_cannot_pass(module, case):
    case[3]["State"] = "A"
    assert module.compare_return_payable_prices(*case)["reason"] == "return_not_audited"


@pytest.mark.parametrize("mode", ["normal", "bad_identity", "failed_view", "truncated"])
def test_reader_only_uses_query_and_view(module, case, mode):
    calls = []

    def request(method, payload):
        calls.append((method, payload))
        if method == "ExecuteBillQuery":
            return [[20]] * (101 if mode == "truncated" else 2)
        assert method == "View"
        view = deepcopy(case[4][0])
        if mode == "bad_identity":
            view["Id"] = 21
        return {
            "Result": {
                "ResponseStatus": {"IsSuccess": mode != "failed_view"},
                "Result": view,
            }
        }

    inspector = SimpleNamespace(
        business_info=lambda form: case[1],
        _request=request,
        client=SimpleNamespace(lcid=2052),
    )
    if mode == "normal":
        result = module.inspect_return_payable_prices(
            inspector, case[0], case[2], case[3]
        )
        assert result["status"] == "verified"
        assert [c[0] for c in calls] == ["ExecuteBillQuery", "View"]
    else:
        with pytest.raises(ValueError):
            module.inspect_return_payable_prices(inspector, case[0], case[2], case[3])
    assert all(c[0] in {"ExecuteBillQuery", "View"} for c in calls)
