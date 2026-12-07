"""Read-only, linked payable price acceptance for an audited purchase return.

This verifies one payable detail per return detail. Split/merged conversions are
reported unverified, not inferred. It never dispatches or repairs a document.
"""

from decimal import Decimal, InvalidOperation

from integration_live_diagnostics import compare_saved_model


def _get(value, key):
    matches = [v for k, v in value.items() if k.casefold() == key.casefold()]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous target property")
    return matches[0]


def _entity(metadata, key):
    entities = [e for e in metadata["Entrys"] if e["Key"].casefold() == key.casefold()]
    if len(entities) != 1:
        raise ValueError("Target entity cannot be resolved")
    return entities[0]


def _field(row, entity, key):
    fields = [f for f in entity["Fields"] if f["Key"].casefold() == key.casefold()]
    if len(fields) != 1:
        raise ValueError("Target field cannot be resolved")
    return _get(row, fields[0]["PropertyName"])


def _number(value):
    if isinstance(value, bool) or value is None:
        raise ValueError("Not a price")
    try:
        result = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("Not a price") from error
    if not result.is_finite():
        raise ValueError("Not a finite price")
    return result


def compare_return_payable_prices(
    return_metadata, payable_metadata, sent, return_view, payables, *, locale=2052
):
    """Require submitted prices, matching return readback and exact source-entry links."""
    report = {
        "status": "unverified",
        "target_writes": False,
        "checks": [],
        "scope": "linked_payable_prices_not_payable_audit_or_invoice",
        "payables": [],
    }
    try:
        submitted = _get(_get(sent, "Model"), "FPURMRBENTRY")
        if not submitted or not isinstance(submitted, list):
            raise ValueError("Missing submitted return details")
        # Existence in target alone does not prove that this execution sent the new prices.
        for row in submitted:
            for key in ("FPrice", "FTAXPRICE"):
                if _number(_get(row, key)) <= 0:
                    raise ValueError(
                        "Submitted price must be positive for this acceptance case"
                    )
        comparison = compare_saved_model(
            return_metadata, sent, return_view, locale=locale
        )
        report["return_field_verification"] = comparison
        if comparison["status"] != "verified":
            report["reason"] = "return_fields_not_verified"
            return report
        head = _entity(return_metadata, "FBillHead")
        return_id = str(_get(return_view, "Id"))
        if _field(return_view, head, "FDocumentStatus") != "C":
            report["reason"] = "return_not_audited"
            return report
        ret = _entity(return_metadata, "FPURMRBENTRY")
        ap = _entity(payable_metadata, "FEntityDetail")
        ap_head = _entity(payable_metadata, "FBillHead")
        rows = _get(return_view, ret["EntryName"])
        expected = {str(_get(row, "Id")): row for row in rows}
        if not rows or len(expected) != len(rows):
            raise ValueError("Return entry identity missing or duplicate")
        links = [
            x
            for x in payable_metadata["LinkSet"]["LinkEntitys"]
            if x["ParentEntityKey"].casefold() == ap["Key"].casefold()
        ]
        if len(links) != 1:
            raise ValueError("Payable source-link metadata missing")
        observed = {key: [] for key in expected}
        seen_payables = set()
        for document in payables:
            fid = str(_get(document, "Id"))
            if fid in seen_payables:
                raise ValueError("Duplicate payable document")
            seen_payables.add(fid)
            report["payables"].append(
                {
                    "id": fid,
                    "number": _field(document, ap_head, "FBillNo"),
                    "status": _field(document, ap_head, "FDOCUMENTSTATUS"),
                }
            )
            for row in _get(document, ap["EntryName"]):
                sources = _get(row, links[0]["Key"])
                ours = [
                    link
                    for link in sources
                    if str(_get(link, "SBillId")) == return_id
                    and str(_get(link, "STableName")).casefold()
                    == ret["TableName"].casefold()
                ]
                if not ours:
                    continue  # Same bill number alone is not sufficient provenance.
                if len(ours) != 1 or len(sources) != 1:
                    raise ValueError("Merged payable source relationships unsupported")
                key = str(_get(ours[0], "SId"))
                if key not in expected:
                    raise ValueError("Payable references unknown return entry")
                observed[key].append((fid, row))
        if not any(observed.values()):
            report.update(
                status="not_generated", reason="no_exact_linked_payable_entries"
            )
            return report
        for key, original in expected.items():
            matches = observed[key]
            if len(matches) != 1:
                raise ValueError(
                    "Missing or split payable entry; cannot claim one-to-one price verification"
                )
            fid, row = matches[0]
            for source, target in [("FPrice", "FPrice"), ("FTAXPRICE", "FTaxPrice")]:
                want = _number(_field(original, ret, source))
                actual = _number(_field(row, ap, target))
                report["checks"].append(
                    {
                        "return_entry_id": key,
                        "payable_id": fid,
                        "field": target,
                        "expected": str(want),
                        "actual": str(actual),
                        "passed": want > 0 and actual > 0 and actual == want,
                    }
                )
        report["status"] = (
            "verified" if all(x["passed"] for x in report["checks"]) else "mismatch"
        )
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        report.update(
            status="unverified",
            reason="missing_or_unsupported_price_evidence",
            error_type=type(error).__name__,
        )
    return report


def inspect_return_payable_prices(inspection, return_metadata, sent, return_view):
    """Narrow by bill number, then verify exact IDs/entry links in View responses."""
    ap_metadata = inspection.business_info("AP_Payable")
    head = _entity(return_metadata, "FBillHead")
    number = str(_field(return_view, head, "FBillNo")).strip()
    if not number or len(number) > 128 or any(ord(c) < 32 for c in number):
        raise ValueError("Invalid return number")
    number = number.replace("'", "''")
    rows = inspection._request(
        "ExecuteBillQuery",
        {
            "FormId": "AP_Payable",
            "FieldKeys": "FID",
            "FilterString": f"FSourceBillNo = '{number}'",
            "OrderString": "FID ASC",
            "TopRowCount": 101,
            "StartRow": 0,
            "Limit": 101,
        },
    )
    if (
        not isinstance(rows, list)
        or len(rows) >= 101
        or any(not isinstance(r, list) or len(r) != 1 for r in rows)
    ):
        raise ValueError("Invalid or truncated payable candidate query")
    ids = []
    for row in rows:
        if isinstance(row[0], bool) or not str(row[0]).isdigit():
            raise ValueError("Invalid payable identity")
        if str(row[0]) not in ids:
            ids.append(str(row[0]))
    views = []
    for fid in ids:
        response = inspection._request(
            "View", {"formid": "AP_Payable", "data": {"Id": fid}}
        )
        result = response.get("Result", {})
        if result.get("ResponseStatus", {}).get("IsSuccess") is not True:
            raise ValueError("Payable View failed")
        view = result["Result"]
        if str(_get(view, "Id")) != fid:
            raise ValueError("Payable View identity mismatch")
        views.append(view)
    return {
        **compare_return_payable_prices(
            return_metadata,
            ap_metadata,
            sent,
            return_view,
            views,
            locale=inspection.client.lcid,
        ),
        "metadata": ap_metadata,
        "target_views": views,
    }
