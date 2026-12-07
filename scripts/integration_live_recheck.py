"""Recheck recorded commands without any new dispatch. Guard all target calls read-only."""

import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from integration_live_diagnostics import compare_saved_model, recorded_diagnostics
from integration_live_execute import READS
from integration_live_payable import inspect_return_payable_prices
from integration_live_regression import binding_allowed, write_json
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.kingdee.client import KingdeeClient
from jev_workspace.core.integrations.targets import reference_binding
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.services.kingdee import KingdeeService


@contextmanager
def readonly_transport(host, account):
    original = KingdeeClient._post

    def readonly(client, path, payload, *a, **kw):
        method = path.split(".common.kdsvc")[0].rsplit(".", 1)[-1]
        if (
            method not in READS
            or urlsplit(client.base_url).hostname != host
            or client.account_id != account
        ):
            raise ValueError("Read-only target guard refused request")
        kw["no_redirects"] = True
        return original(client, path, payload, *a, **kw)

    KingdeeClient._post = readonly
    try:
        yield
    finally:
        KingdeeClient._post = original


def recheck(args):
    root = args.evidence.resolve()
    output = (root / args.output).resolve()
    run = (root / args.execution).resolve()
    if (
        not output.is_relative_to(root)
        or not run.is_relative_to(root)
        or output.exists()
    ):
        raise ValueError("Use a new output and existing execution inside evidence")
    baseline = json.loads((root / "baseline.json").read_text(encoding="utf-8"))
    if (args.host, args.account) != (
        baseline["allowed_host"],
        baseline["allowed_account"],
    ):
        raise ValueError("Target differs from baseline")
    execution = json.loads(run.read_text(encoding="utf-8"))
    if (args.host, args.account) != (
        execution["allowed_host"],
        execution["allowed_account"],
    ):
        raise ValueError("Execution target differs from baseline")
    expectations = {}
    if getattr(args, "expectations", None):
        plan = (root / args.expectations).resolve()
        if not plan.is_relative_to(root):
            raise ValueError("Expectations must stay inside evidence")
        expectations = json.loads(plan.read_text(encoding="utf-8"))
        if not isinstance(expectations, dict):
            raise ValueError("Expectations must map task ids to expected models")
    report = {"target_writes": False, "results": []}
    service = None
    with readonly_transport(args.host, args.account):
        try:
            service = KingdeeService(KingdeeStore(root / "data/sqlite.db"))
            for row in execution["results"]:
                command = row.get("response", {}).get("command_id")
                if not command:
                    continue
                item = {"id": row["id"], "command_id": command}
                report["results"].append(item)
                try:
                    stored = service.store.get(command)
                    if not stored or stored["source_system"] != "nx-task:" + row["id"]:
                        raise ValueError(
                            "Command belongs to a different task; do not reinterpret"
                        )
                    raw = service.configurations.get(row["id"])
                    cfg = IntegrationConfig.from_dict(raw)
                    profile = service.store.setting(
                        "integration-target:" + raw["target_profile_id"]
                    )
                    if not binding_allowed(profile, args.host, args.account):
                        raise ValueError("Task target changed")
                    original_binding = service.store.setting(
                        "integration-command-target:" + command
                    )
                    if (
                        not original_binding
                        or reference_binding(profile) != original_binding
                    ):
                        raise ValueError(
                            "Original command target binding changed or unavailable"
                        )
                    item["target_diagnostics"] = recorded_diagnostics(stored)
                    item["target_warnings"] = [
                        e
                        for op in item["target_diagnostics"]
                        for e in op["errors"]
                        if e["severity"] == "warning"
                    ]
                    sent = stored["data"]
                    model = sent.get("Model", {})
                    number = (
                        model.get("FBillNo")
                        or model.get("FNumber")
                        or sent.get("FNumber")
                    )
                    if stored.get("kingdee_fid"):
                        observed = service.query_target(
                            row["id"], target_id=str(stored["kingdee_fid"])
                        )
                    elif number:
                        observed = service.query_target(
                            row["id"], target_number=str(number)
                        )
                    else:
                        raise ValueError("No target identity")
                    if (
                        str(observed.get("target_form_id", "")).casefold()
                        != stored["form_id"].casefold()
                    ):
                        raise ValueError(
                            "Current task object differs from original command"
                        )
                    item["target_readback"] = observed
                    if observed.get("kingdee_document_exists") and observed.get(
                        "target_data_json"
                    ):
                        inspector, _ = service.targets.readonly_inspection(cfg)
                        metadata = inspector.business_info(stored["form_id"])
                        item["metadata"] = metadata
                        item["sent"] = sent
                        item["field_verification"] = compare_saved_model(
                            metadata,
                            sent,
                            json.loads(observed["target_data_json"]),
                            locale=inspector.client.lcid,
                        )
                        if (
                            getattr(args, "verify_return_payables", False)
                            and stored["form_id"].casefold() == "pur_mrb"
                        ):
                            try:
                                item["payable_price_verification"] = (
                                    inspect_return_payable_prices(
                                        inspector,
                                        metadata,
                                        sent,
                                        json.loads(observed["target_data_json"]),
                                    )
                                )
                            except Exception as error:  # noqa: BLE001 - record read failure; never retry a write
                                item["payable_price_verification"] = {
                                    "status": "unverified",
                                    "error_type": type(error).__name__,
                                }
                        if row["id"] in expectations:
                            expected = expectations[row["id"]]
                            item["expected_default_model"] = expected
                            item["default_verification"] = compare_saved_model(
                                metadata,
                                expected,
                                json.loads(observed["target_data_json"]),
                                locale=inspector.client.lcid,
                            )
                    else:
                        item["field_verification"] = {
                            "status": "not_written"
                            if observed.get("kingdee_query_status") == "not_found"
                            else "unverified"
                        }
                except Exception as error:  # noqa: BLE001 - record failed verification without retrying writes
                    item["field_verification"] = {
                        "status": "unverified",
                        "error_type": type(error).__name__,
                    }
                write_json(output, report)
                price_status = item.get("payable_price_verification", {}).get("status")
                print(
                    item["id"],
                    item["field_verification"]["status"],
                    "payable_prices=" + price_status if price_status else "",
                    flush=True,
                )
        finally:
            if service is not None:
                service.close()
    write_json(output, report)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--evidence", required=True, type=Path)
    p.add_argument("--host", required=True)
    p.add_argument("--account", required=True)
    p.add_argument("--execution", required=True)
    p.add_argument("--output", required=True)
    p.add_argument(
        "--expectations",
        help="Reviewed task-to-Model assertions, including omitted defaults; read-only",
    )
    p.add_argument(
        "--verify-return-payables",
        action="store_true",
        help="Read exact linked payables and compare submitted return prices; never write",
    )
    recheck(p.parse_args())
