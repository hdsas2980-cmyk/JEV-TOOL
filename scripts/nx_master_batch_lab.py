"""Isolated executable example. No live mode, credentials, configuration files or sockets."""

from __future__ import annotations

import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    FieldMapping,
    IntegrationConfig,
    SourceEntity,
)
from jev_workspace.core.integrations.kingdee.client import KingdeeOperationResult
from jev_workspace.core.integrations.kingdee.target_query import read_target_document
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.services.kingdee import KingdeeService
from nx_master_batch import run, scope_pin


def route(org):
    return {
        "org_code": org,
        "binding": {
            "profile_id": "lab-" + org,
            "system": "kingdee",
            "account_id": "book-" + org,
            "base_url": "https://isolated.invalid/K3Cloud",
        },
    }


class Book:
    configured = True

    def __init__(self, start):
        self.start, self.calls, self.records = start, [], {}

    def business_info(self, form):
        return {
            "PkFieldName": "FID",
            "Entrys": [
                {
                    "Key": "Head",
                    "EntityType": "HeadEntity",
                    "Fields": [
                        {"Key": key, "PropertyName": key}
                        for key in ("FNumber", "FDocumentStatus", "FForbidStatus")
                    ],
                }
            ],
        }

    def _request(self, op, body):
        if op == "ExecuteBillQuery":
            field, value = body["FilterString"].split(" = ")
            return [
                [fid, item["FNumber"]]
                for fid, item in self.records.items()
                if (fid if field == "FID" else item[field]) == value[1:-1]
            ]
        assert op == "View"
        return {"Result": {"ResponseStatus": {"IsSuccess": True}, "Result": self.records[body["data"]["Id"]]}}

    def put(self, fid, number):
        self.records[fid] = {"Id": fid, "FNumber": number, "FDocumentStatus": "C", "FForbidStatus": "A"}

    def save(self, *, form_id, data):
        self.calls.append(form_id)
        number, fid = data["Model"]["FNumber"], str(self.start + len(self.calls))
        self.put(fid, number)
        return KingdeeOperationResult("save", True, fid, number, {})


class Lab:
    def __init__(self):
        self.books = {"01": Book(100), "02": Book(200)}
        self.source = {"-7": "LAB-A", "8": "LAB-B"}
        self.legacy = {}

    def integration_preview(self, config, *, record_key, **kwargs):
        return {
            "status": "sample_validated",
            "documents": [
                {
                    "source_key": record_key,
                    "identity": {
                        "field": "h.kdCode",
                        "record_id": record_key,
                        "fid": self.legacy.get(record_key),
                    },
                    "data": {"Model": {"FNumber": self.source[record_key]}},
                }
            ],
        }

    def install(self, service, kind="supplier", *, enabled=True, actions=None):
        config = IntegrationConfig(
            id="lab-" + kind,
            name="LAB",
            target_system="kingdee",
            target_type=kind,
            source_id="fixture",
            source_database="LAB",
            source_entities=[SourceEntity("table", "dbo", "Fixture", "h", "RecordID")],
            mappings=[
                FieldMapping("Model.FNumber", ExpressionNode("field", "h.Code"), "text", True, "header")
            ],
            enabled=enabled,
            status="enabled" if enabled else "disabled",
            target_actions=actions or ["Save"],
            target_profile_id="lab-01",
            target_account="book-01",
            target_options={"trigger_selector": "record_id", "org_routes": [route("01"), route("02")]},
        )
        return IntegrationConfig.from_dict(service.configurations.save(config.to_dict()))

    def plan(self, config, org="01", *, existing=None):
        return {
            "org_code": org,
            "scope_pin": scope_pin(config, route(org)),
            "stages": [
                {
                    "task_id": config.id,
                    "version": config.version,
                    "kind": config.target_type,
                    "rows": [
                        {"record_id": k, "number": n, "expect": (existing or {}).get(k, "absent")}
                        for k, n in self.source.items()
                    ],
                }
            ],
        }

    @contextmanager
    def open(self, database):
        service = KingdeeService(KingdeeStore(database), client=SimpleNamespace(configured=False))
        service.sources = SimpleNamespace(
            resolve_integration_record=lambda config, record_id, **kw: record_id,
            integration_preview=self.integration_preview,
        )
        service.targets = SimpleNamespace(
            command_binding=lambda c: route(c.target_profile_id[-2:])["binding"],
            readonly_inspection=lambda c: (self.books[c.target_account[-2:]], None),
            dispatch_client=lambda c: self.books[c.target_account[-2:]],
            command_document_status=lambda b, form, fid, kind, data: read_target_document(
                self.books[b["account_id"][-2:]], form, kind, target_id=fid
            ),
        )
        try:
            with patch(
                "jev_workspace.target_catalog.prepare_target_configuration", lambda targets, c, **kw: (c, {})
            ):
                yield service
        finally:
            service.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--exercise", action="store_true", help="also exercise writes to disposable fixtures only"
    )
    args = parser.parse_args()
    lab = Lab()
    with TemporaryDirectory() as root:
        db, journal = Path(root) / "isolated.db", Path(root) / "checkpoint"
        with lab.open(db) as service:
            config = lab.install(service)
            first = lab.plan(config)
            second = lab.plan(config, "02", existing={"-7": "501", "8": "502"})
            lab.books["02"].put("501", "LAB-A")
            lab.books["02"].put("502", "LAB-B")
            print(json.dumps(run(service, first, journal)))
        if not args.exercise:
            return
        for plan, action in [(first, "deliver"), (first, "deliver"), (second, "seed")]:
            with lab.open(db) as service:
                if action == "seed":
                    service.configurations.set_status(
                        config.id, enabled=False, expected_version=1, expected_revision=None
                    )
                limit = 1 if action == "deliver" else 2
                preview = run(service, plan, journal, limit=limit)
                result = run(service, plan, journal, mode=action, limit=limit, confirm=preview.get("confirm"))
                print(action, json.dumps(result))
                if result["status"] != "reconcile_required":
                    return 1
        with lab.open(db) as service:
            for plan in (first, second):
                result = run(service, plan, journal, mode="reconcile")
                print("reconcile", json.dumps(result))
                if result["status"] != "verified":
                    return 1


if __name__ == "__main__":
    raise SystemExit(main())
