"""Single-target master comparison and delivery. CLI is Save-only; the workbench pins the published chain."""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from copy import copy
from dataclasses import astuple
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple
from uuid import uuid4

from jev_workspace import target_catalog
from jev_workspace.core.integrations import nx_writeback, org_storage
from jev_workspace.core.integrations import org_routing as routing
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.entry_receipts import positive
from jev_workspace.core.integrations.kingdee import target_query
from jev_workspace.core.integrations.kingdee.client import KingdeeClientError
from jev_workspace.core.integrations.kingdee.group_binding import task_group_field
from jev_workspace.core.integrations.kingdee.inspection import OBJECTS
from jev_workspace.core.kingdee.mapping import fingerprint
from jev_workspace.core.persistence import utc_now

from .master_comparison import (
    compare_saved_group,
    compare_saved_model,
    display_differences,
)

WORKFLOWS = {
    ("Save",): ("save", "saved"),
    ("Save", "Submit"): ("submit", "submitted"),
    ("Save", "Submit", "Audit"): ("audit", "audited"),
}


class Stop(ValueError):
    """Only fixed, non-business reason codes leave the runner."""


def require(ok, reason):
    if not ok:
        raise Stop(reason)


def scope_pin(config, route):
    return fingerprint([config.source_id, config.source_database, route])


def _stages(service, manifest, published_chain):
    require(
        set(manifest) == {"org_code", "scope_pin", "stages"}
        and isinstance(manifest["stages"], list)
        and manifest["stages"],
        "manifest",
    )
    seen, kinds, result = set(), set(), []
    for stage in manifest["stages"]:
        require(
            set(stage) == {"task_id", "version", "kind", "rows"}
            and isinstance(stage["rows"], list)
            and stage["rows"],
            "stage",
        )
        kind = stage["kind"]
        require(kind in routing.MASTER_TYPES, "not_master")
        require(
            not (
                kind in {"unit_group", "unit", "material_group"} and "material" in kinds
            )
            and not (kind == "unit_group" and "unit" in kinds),
            "dependency_order",
        )
        kinds.add(kind)
        saved = service.configurations.get(stage["task_id"])
        require(
            saved
            and type(stage["version"]) is int
            and saved["version"] == stage["version"]
            and saved["target_type"] == kind
            and saved["target_system"] == "kingdee",
            "published_task",
        )
        config, route = routing.resolve_route(
            IntegrationConfig.from_dict(saved), manifest["org_code"], service.targets
        )
        require(
            route and scope_pin(config, route) == manifest["scope_pin"],
            "route",
        )
        form = OBJECTS[kind][0]
        opts = config.target_options
        require(
            config.source_entities[0].key.casefold() == "recordid"
            and opts.get("trigger_selector") == "record_id"
            and ((opts.get("route_review") or {}).get("form_id") or form) == form
            and config.execution_mode == "manual"
            and not opts.get("push"),
            "contract",
        )
        require(
            config.target_actions == ["Save"]
            or (
                published_chain
                and tuple(config.target_actions) in WORKFLOWS
                and kind != "material_group"
                and all(r.get("expect") == "absent" for r in stage["rows"])
            ),
            "save_only_required",
        )
        rows = []
        for row in stage["rows"]:
            require(
                set(row)
                == (
                    {"record_id", "number", "expect", "parent"}
                    if kind == "material_group"
                    else {"record_id", "number", "expect"}
                )
                and all(
                    isinstance(v, str) and v and v.strip() == v for v in row.values()
                ),
                "row",
            )
            key, number, expect = row["record_id"], row["number"], row["expect"]
            require(re.fullmatch(r"-?[1-9][0-9]*", key), "record_id")
            scope = routing.source_scope(config, route, form, key, {})
            ident = routing.master_key(scope)
            unique = {ident, (kind, "number", number.casefold())}
            if expect != "absent":
                unique.add((kind, "fid", positive(expect)))
            if not published_chain:
                require(not seen.intersection(unique), "duplicate")
            seen.update(unique)
            rows.append((row, scope, ident))
        result.append((config, route, rows))
    return result


def _document(result, key):
    require(
        result.get("status") == "sample_validated"
        and not result.get("errors")
        and not result.get("has_more")
        and not result.get("truncated")
        and len(result.get("documents", [])) == 1,
        "assembly",
    )
    doc = result["documents"][0]
    require(
        str(doc["source_key"]) == key == str(doc["identity"]["record_id"]), "identity"
    )
    return doc


def _match(target, number, fid):
    require(
        target
        and target.get("kingdee_document_exists") is True
        and target.get("kingdee_query_status")
        in {"verified", "found", "status_unavailable"}
        and target.get("kingdee_bill_no") == number
        and target.get("kingdee_fid") == fid
        and target.get("kingdee_forbid_status") in (None, "", "A"),
        "target_mismatch",
    )


def _bound(
    service,
    binding,
    scope,
    row,
    prior,
    request_id,
    data,
    item,
    actions,
    observed,
    *,
    compare_current=False,
):
    fid, command = positive(prior["fid"]), prior["command"]
    key = row["record_id"]
    require(
        prior["record_id"] == key
        and prior["number"] == row["number"]
        and row["expect"] in ("absent", fid),
        "binding_mismatch",
    )
    reverse = service.store.setting(
        "org-target:" + fingerprint([scope["target_scope"], fid])
    )
    require(reverse == {"name": routing.master_key(scope)}, "reverse_owner")
    if command.startswith("seed-"):
        require(
            (row["expect"] == fid or compare_current)
            and (
                (compare_current and prior.get("target_hash"))
                or prior["version"] == fingerprint(data)
            )
            and request_id in (None, "seed"),
            "seed_mismatch",
        )
        return
    require(re.fullmatch("kdx-[0-9a-f]{32}", command), "command_id")
    workflow, completed = WORKFLOWS[tuple(actions)]
    require(
        item
        and item["command_id"] == command
        and item["source_record_id"] == key
        and item["response"]["mutation"]["org_scope"] == scope
        and service.store.setting("integration-command-target:" + command) == binding
        and (not request_id or item["request_id"] == request_id)
        and item["kingdee_save_status"] == "success"
        and item["source_version"] == prior["version"]
        and item["form_id"] == scope["form_id"]
        and item["workflow_target"] == workflow
        and item["status"] == completed
        and ("Submit" not in actions or item.get("kingdee_submit_status") == "success")
        and ("Audit" not in actions or item.get("kingdee_audit_status") == "success")
        and (
            workflow == "save"
            or observed.get("kingdee_document_status")
            == {"submit": "B", "audit": "C"}[workflow]
        ),
        "partial_or_unknown",
    )
    _match(item, row["number"], fid)
    if not compare_current:
        require(fingerprint(item["data"]) == fingerprint(data), "source_changed")


class BindingEvidence(NamedTuple):
    proof: str
    fid: str
    target_hash: str | None
    source_hash: str | None
    status: str | None
    label: str | None
    query: str
    source_name: str | None


def _baseline(comparison):
    # Only hashes, not a copy of NX or Kingdee data. Preserve field paths to
    # distinguish changed mappings from changed values on a later inspection.
    actual = {
        c.get("path") or c.get("field"): c["actual"] for c in comparison["checks"]
    }
    return fingerprint(actual)


def _binding_candidate(
    service, scope, model, observed, current, line, prepared, doc, marker
):
    fid = positive(observed["kingdee_fid"])
    require(
        service.store.setting("org-target:" + fingerprint([scope["target_scope"], fid]))
        is None,
        "reverse_owner",
    )
    checks = {
        c.get("path") or c.get("field"): c.get("passed", c.get("matches"))
        for c in current["checks"]
    }
    prefix = "" if prepared.target_type == "material_group" else "Model."
    # A code-only hit is not identity evidence. Do not adopt someone else's
    # master, a different group parent, or a conflicting business identifier.
    require(
        isinstance(model.get("FName"), str)
        and model["FName"].strip()
        and checks.get(prefix + "FName")
        and checks.get(prefix + "FNumber"),
        "unbound_number",
    )
    if not prefix:
        require(checks.get("FParentId"), "group_parent_or_field")
    require(not current["unsupported"], "fields_unverified")
    identity_fields = {
        "model.fsocialcreditcode",
        "model.funifiedsocialcreditcode",
        "model.ftaxregistercode",
        "model.fuscc",
        "model.ffinanceinfo",
    }
    require(
        identity_fields.isdisjoint(field.casefold() for field in line["fields"]),
        "identity_conflict",
    )
    require(
        observed["kingdee_query_status"] != "status_unavailable"
        or not nx_writeback.validate(prepared),
        "status_unverified",
    )
    line["target_fid"] = fid
    return (
        "bind",
        BindingEvidence(
            fingerprint([prepared.to_dict(), doc]),
            fid,
            _baseline(current),
            fingerprint(doc["data"]),
            observed.get("kingdee_document_status"),
            observed.get("kingdee_document_status_name"),
            observed["kingdee_query_status"],
            model.get("FName"),
        ),
        marker,
    )


def _bind(service, config, entry, action, digest, line):
    row, scope, ident = entry
    option = nx_writeback.validate(config)
    require(isinstance(digest, BindingEvidence), "binding_mismatch")
    fid = digest.fid
    if action == "bind":
        require(digest.query != "status_unavailable" or not option, "status_unverified")
        record = {
            "scope": scope,
            "command": "seed-" + fingerprint([scope, row["number"], fid]),
            "state": "bound",
            "number": row["number"],
            "fid": fid,
            "record_id": row["record_id"],
            "version": digest.source_hash,
            "target_hash": digest.target_hash,
            "recorded_at": utc_now(),
            "rows": [],
        }
        if not line.get("fields") and digest.target_hash:
            # Only an equal comparison can serve as the no-change auto-delivery hash.
            record["business_hash"] = digest.source_hash
        if option:
            record["binding_writeback_pending"] = True
        require(
            org_storage.import_verified_master(
                service.store, record, replace_rejected=True
            ),
            "owner_changed",
        )
    else:
        record = service.store.setting(ident)
        require(
            record
            and record.get("state") == "bound"
            and record.get("fid") == fid
            and record["scope"] == scope
            and fingerprint(record) == digest.proof,
            "owner_changed",
        )
    if option:
        result = {
            "kingdee_fid": fid,
            "kingdee_document_exists": True,
            "kingdee_status_verified": bool(digest.status),
            "kingdee_document_status_name": digest.label,
            "kingdee_query_status": digest.query,
            "response": {
                "mutation": {
                    "org_scope": scope,
                    "nx_writeback": option,
                    "operation": "auto",
                }
            },
        }
        nx_writeback.apply(
            service,
            config,
            result,
            verified=True,
            data={"FNumber": row["number"], "FName": digest.source_name},
        )
        if error := nx_writeback.batch_error(result):
            line["writeback_error"] = error
            raise Stop("binding_writeback_failed")


def _inspect(
    service,
    config,
    route,
    entry,
    directory,
    parents,
    line,
    *,
    workbench=False,
    source_window=None,
    inspection=None,
    source_doc=None,
):
    line.pop("target_fid", None)
    row, scope, ident = entry
    key, number, expect = row["record_id"], row["number"], row["expect"]
    marker = directory / (ident.split(":")[1] + ".intent")
    request_id = marker.read_text("ascii") if marker.exists() else None
    if request_id is not None:
        require(
            re.fullmatch(r"seed|initial-[0-9a-f]{32}", request_id), "invalid_intent"
        )
    prior = service.store.setting(ident)
    if (
        workbench
        and prior
        and prior.get("state") == "rejected"
        and prior.get("scope") == scope
    ):
        # A definite rejection left no target binding. Recheck the target before a new explicit insert.
        prior = None
    item = None
    if prior is not None:
        require(prior.get("scope") == scope, "scope_changed")
        if re.fullmatch("kdx-[0-9a-f]{32}", prior.get("command", "")):
            line["command_id"] = prior["command"]
            # The original insert marker is not a lock on subsequent, verified edits.
            if workbench and prior.get("state") == "bound":
                request_id = None
            item = service.query_command(prior["command"])
        if prior.get("state") != "bound":
            raise Stop("unresolved_or_retired")
    elif request_id is not None:
        # A process can stop after outbox creation but before master reservation.
        # Recover only the exact request, never the newest row or a similar number.
        if request_id != "seed":
            history = service.store.source_history(
                "nx-task:" + config.id, config.target_type, key
            )
            matches = [
                h["outbox_id"]
                for h in history
                if h["request_id"] == request_id
                and h["response"].get("mutation", {}).get("org_scope") == scope
            ]
            if len(matches) == 1 and re.fullmatch("kdx-[0-9a-f]{32}", matches[0]):
                line["command_id"] = matches[0]
                service.query_command(matches[0])
        raise Stop("intent_without_binding")
    if inspection is None:
        prepared, catalog = target_catalog.prepare_target_configuration(
            service.targets, config, allow_unbound=False
        )
    else:
        prepared, catalog, _ = inspection
    if source_doc is not None:
        # Complete, single-table RecordID groups from this request only. Writes
        # and post-write verification always resolve and reassemble afresh.
        require(
            str(source_doc["source_key"])
            == key
            == str(source_doc["identity"]["record_id"]),
            "identity",
        )
        doc = source_doc
    else:
        require(
            str(service.sources.resolve_integration_record(prepared, record_id=key))
            == key,
            "selector",
        )
        result = service.sources.integration_preview(
            prepared,
            record_key=key,
            **({"source_window": source_window} if source_window else {}),
            canonical_record_key=True,
            field_catalog=catalog,
            document_limit=1,
            operation="update"
            if workbench and prior
            else ("insert" if expect == "absent" else "save"),
        )
        doc = _document(result, key)
    data, kind, form = doc["data"], config.target_type, scope["form_id"]
    require(prepared.target_actions == config.target_actions, "workflow_changed")
    require(
        not any(
            k.casefold() in {"isautosubmitandaudit", "isautosubmit", "isautoaudit"}
            and v not in (False, None, "false", "False", "", 0, "0")
            for k, v in data.items()
        ),
        "save_only_required",
    )
    group = kind == "material_group"
    model = data if group else data["Model"]
    require(model.get("FNumber") == number, "number")
    if group:
        parent = (
            "0" if row["parent"] == "root" else parents.get((config.id, row["parent"]))
        )
        if parent is None and row["parent"].startswith("bound:"):
            # Non-root groups must reference a verified parent from this same source and center.
            parent_id = positive(row["parent"][6:])
            owner = service.store.setting(
                "org-target:" + fingerprint([scope["target_scope"], parent_id])
            )
            prior_parent = service.store.setting(owner["name"]) if owner else None
            if (
                prior_parent
                and prior_parent.get("state") == "bound"
                and str(prior_parent.get("fid")) == parent_id
                and prior_parent.get("scope")
                == {**scope, "source_key": prior_parent["scope"]["source_key"]}
                and owner["name"] == routing.master_key(prior_parent["scope"])
                and owner["name"] != ident
            ):
                parent = parent_id
        require(
            parent
            and str(model.get("FParentId")) == parent
            and task_group_field(prepared)
            and "GroupPkId" not in model
            and model.get("GroupFieldKey") == task_group_field(prepared),
            "group_parent_or_field",
        )
    reader = (
        inspection[2]
        if inspection
        else service.targets.readonly_inspection(prepared)[0]
    )
    metadata = None if group else reader.business_info(form)
    pk = "fid" if group else metadata["PkFieldName"].casefold()
    require(
        not any(
            k.casefold() in {pk, "id", "fid", "grouppkid"}
            and v not in (None, "", 0, "0")
            for k, v in model.items()
        ),
        "mapped_primary_key",
    )
    observed = target_query.read_target_document(
        reader,
        form,
        kind,
        target_number=number,
        group_field_key=task_group_field(prepared) if group else None,
        metadata=metadata,
    )
    candidate = (
        workbench and not prior and observed.get("kingdee_document_exists") is True
    )
    if prior or expect != "absent" or candidate:
        fid = (
            positive(observed["kingdee_fid"])
            if candidate
            else (prior["fid"] if prior else expect)
        )
        _match(observed, number, fid)
        if metadata:
            declared = {
                f["Key"].casefold()
                for head in metadata["Entrys"]
                if head.get("EntityType") == "HeadEntity"
                for f in head["Fields"]
            }
            require(
                (
                    "fforbidstatus" not in declared
                    or observed.get("kingdee_forbid_status") == "A"
                )
                and (
                    "fdocumentstatus" not in declared
                    or observed.get("kingdee_status_verified") is True
                ),
                "status_unverified",
            )
        actual = json.loads(observed["target_data_json"], parse_float=Decimal)

        def compare(payload):
            if group:
                return compare_saved_group(
                    payload, actual, queried_group_field=task_group_field(prepared)
                )
            return compare_saved_model(
                metadata,
                payload,
                actual,
                locale=getattr(getattr(reader, "client", None), "lcid", None),
            )

        sent = item["data"] if item else data
        if workbench:
            current = compare(data)
            line["differences"] = display_differences(current, config, catalog)
            line["fields"] = [
                c.get("path") or c.get("field")
                for c in current["checks"]
                if not c.get("passed", c.get("matches"))
            ]
            line["fields"].extend(
                x["path"]
                for x in current["unsupported"]
                if isinstance(x, dict) and x.get("path")
            )
            if candidate:
                return _binding_candidate(
                    service,
                    scope,
                    model,
                    observed,
                    current,
                    line,
                    prepared,
                    doc,
                    marker,
                )
        if workbench and prior:
            _bound(
                service,
                route["binding"],
                scope,
                row,
                prior,
                request_id,
                data,
                item,
                config.target_actions,
                observed,
                compare_current=True,
            )
            # Save injects the target PK after the source was mapped. It is an
            # identity check, not a business field to compare on the next run.
            if item and item["response"]["mutation"].get("fid"):
                header = sent if group else sent["Model"]
                pk_key = "GroupPkId" if group else metadata["PkFieldName"]
                require(str(header.get(pk_key)) == prior["fid"], "binding_mismatch")
                mapped = {k: v for k, v in header.items() if k != pk_key}
                sent = mapped if group else {**sent, "Model": mapped}
            # A completed target operation may have failed only at the local procedure.
            # Use the same explicit, no-Save repair as a first binding.
            failed_receipt = item and nx_writeback.message(item)
            option = nx_writeback.validate(config)
            if failed_receipt:
                require(
                    option
                    and item["response"]["mutation"].get("nx_writeback") == option
                    and item.get("source_system") == "nx-task:" + config.id,
                    "writeback_failed",
                )
            if option and (prior.get("binding_writeback_pending") or failed_receipt):
                require(
                    observed["kingdee_query_status"] != "status_unavailable",
                    "status_unverified",
                )
                return (
                    "repair",
                    BindingEvidence(
                        fingerprint(prior),
                        fid,
                        None,
                        None,
                        observed.get("kingdee_document_status"),
                        observed.get("kingdee_document_status_name"),
                        observed["kingdee_query_status"],
                        model.get("FName"),
                    ),
                    marker,
                )
            require(not current["unsupported"], "fields_unverified")
            seeded = not item and prior.get("target_hash")
            if current["status"] == "verified":
                if (
                    seeded
                    and len(config.target_actions) > 1
                    and observed.get("kingdee_document_status")
                    not in ({"C"} if "Audit" in config.target_actions else {"B", "C"})
                ):
                    require(
                        observed.get("kingdee_document_status") in {"A", "B", "D"},
                        "status_unverified",
                    )
                    return (
                        "resume",
                        (
                            fingerprint([prepared.to_dict(), doc]),
                            fingerprint(prior),
                            observed["kingdee_document_status"],
                        ),
                        marker,
                    )
                return "verified", fingerprint(prior), marker
            # Only overwrite a known previous value, not a concurrent target edit.
            require(
                current["status"] == "mismatch" and line["fields"], "fields_unverified"
            )
            if prior.get("target_hash"):
                unchanged = _baseline(current) == prior["target_hash"]
            else:
                unchanged = (
                    compare(sent)["status"] == "verified"
                    and prior.get("business_hash")
                    and prior["business_hash"] != fingerprint(data)
                )
            if not seeded:
                require(
                    set(sent if group else sent["Model"]) == set(model),
                    "mapping_changed",
                )
            require(
                not group or "FParentId" not in line["fields"], "group_parent_or_field"
            )
            require(unchanged, "target_changed")
            return (
                "update",
                (
                    fingerprint([prepared.to_dict(), doc]),
                    fingerprint(prior),
                    fingerprint(
                        [observed.get("kingdee_document_status"), current["checks"]]
                    ),
                ),
                marker,
            )
        require(compare(sent)["status"] == "verified", "fields_unverified")
    if prior:
        _bound(
            service,
            route["binding"],
            scope,
            row,
            prior,
            request_id,
            data,
            item,
            config.target_actions,
            observed,
        )
        return "verified", fingerprint(prior), marker
    if expect == "absent":
        require(config.enabled and config.status == "enabled", "enable_required")
        require(
            observed.get("kingdee_query_status") == "not_found"
            and observed.get("kingdee_document_exists") is False,
            "not_proven_empty",
        )
        require(
            not routing.master_identity(service.store, scope, doc["identity"])["fid"],
            "bound",
        )
        action = "deliver"
    else:
        require(not config.enabled, "disable_required")
        require(
            service.store.setting(
                "org-target:" + fingerprint([scope["target_scope"], expect])
            )
            is None,
            "reverse_owner",
        )
        if not group:
            org_storage.seed_from_verified_source(
                service, config.id, route["org_code"], key, expect, apply=False
            )
        action = "seed"
    return action, (fingerprint([prepared.to_dict(), doc]), fingerprint(data)), marker


def _apply(
    service,
    config,
    route,
    entry,
    action,
    digest,
    marker,
    line,
    *,
    workbench=False,
    source_window=None,
):
    row, scope, ident = entry
    key = row["record_id"]

    # Check the *actual* second assembly inside the existing maintenance/trigger
    # path without replacing the live service's reader or changing task data.
    def checked_preview(prepared, **kwargs):
        require(prepared.target_actions == config.target_actions, "workflow_changed")
        if source_window:
            kwargs["source_window"] = source_window
        result = service.sources.integration_preview(prepared, **kwargs)
        require(
            fingerprint([prepared.to_dict(), _document(result, key)]) == digest[0],
            "assembly_changed",
        )
        owner = service.store.setting(ident)
        require(
            (
                fingerprint(owner) == digest[1]
                if action in {"update", "resume"}
                else (
                    owner is None
                    or (
                        workbench
                        and owner.get("state") == "rejected"
                        and owner.get("scope") == scope
                    )
                )
            )
            and service.targets.command_binding(prepared) == route["binding"],
            "owner_changed",
        )
        return result

    isolated = copy(service)
    # Preserve source access for NX procedure writeback and the read scope.
    isolated.sources = copy(service.sources)
    isolated.sources.integration_preview = checked_preview
    request_id = "seed" if action == "seed" else "initial-" + uuid4().hex
    # The live trigger already persists the outbox and per-organization reservation.
    # Only the offline, first-import CLI has its own crash marker.
    if not workbench:
        marker.parent.mkdir(parents=True, exist_ok=True)
        with marker.open("x", encoding="ascii") as stream:
            stream.write(request_id)
            stream.flush()
            os.fsync(stream.fileno())
    if action == "seed" and config.target_type == "material_group":
        # The standard helper requires Model.FNumber. GroupSave has no Model.
        # The verified directory row, explicit group field and parent were checked
        # immediately above. Use the same transactional owner/reverse import.
        saved = IntegrationConfig.from_dict(service.configurations.get(config.id))
        require(
            routing.resolve_route(saved, scope["org_code"], service.targets)
            == (config, route),
            "drift",
        )
        org_storage.import_verified_master(
            service.store,
            {
                "command": "seed-" + fingerprint([scope, row["number"], row["expect"]]),
                "scope": scope,
                "state": "bound",
                "fid": row["expect"],
                "record_id": key,
                "number": row["number"],
                "version": digest[1],
                "recorded_at": utc_now(),
                "rows": [],
            },
        )
    elif action == "seed":
        org_storage.seed_from_verified_source(
            isolated, config.id, scope["org_code"], key, row["expect"], apply=True
        )
    else:
        result = isolated.trigger_task(
            config.id,
            selector={"record_id": key},
            operation={"update": "update", "resume": "auto"}.get(action, "insert"),
            org_code=scope["org_code"],
            request_id=request_id,
            expected_task_version=config.version,
        )
        if re.fullmatch("kdx-[0-9a-f]{32}", result.get("command_id") or ""):
            line["command_id"] = result["command_id"]
        if workbench:
            if error := nx_writeback.batch_error(result):
                line["writeback_error"] = error
                raise Stop("writeback_failed")
            require(
                result.get("status") == WORKFLOWS[tuple(config.target_actions)][1],
                "partial_or_unknown",
            )


def run(
    service,
    manifest,
    checkpoint,
    *,
    mode="preflight",
    confirm=None,
    limit=1,
    published_chain=False,
    selected_ids=None,
    source_window=None,
    inspection=None,
    page_docs=None,
):
    """Writes require a current plan digest. Binding never invokes a target mutation."""
    report = {"rows": [], "attempted": 0}
    try:
        require(
            mode in {"preflight", "reconcile", "seed", "deliver", "bind"}
            and type(limit) is int
            and 1 <= limit <= 100,
            "arguments",
        )
        directory = Path(checkpoint)
        org_storage.require_projection(service.store)
        stages = _stages(service, manifest, published_chain)
        if published_chain:
            require(len(stages) == 1 and mode != "seed", "arguments")
        else:
            require(
                mode != "bind"
                and selected_ids is None
                and source_window is None
                and inspection is None,
                "arguments",
            )
        if inspection is not None:
            prepared, catalog = inspection
            require(
                prepared.target_profile_id == stages[0][0].target_profile_id
                and prepared.target_account == stages[0][0].target_account,
                "scope_changed",
            )
            inspection = (
                prepared,
                catalog,
                service.targets.readonly_inspection(prepared)[0],
            )
        parents = {}
        pending, evidence, failed = [], [], False
        for index, (config, route, entries) in enumerate(stages, 1):
            waiting = bool(pending or failed) and mode != "reconcile"
            verified_groups = {}
            keys = Counter(r["record_id"] for r, _, _ in entries)
            numbers = Counter(r["number"].casefold() for r, _, _ in entries)
            for pos, entry in enumerate(entries, 1):
                line = {"stage": index, "row": pos, "state": "waiting"}
                report["rows"].append(line)
                if waiting:
                    continue
                if published_chain and (
                    keys[entry[0]["record_id"]] > 1
                    or numbers[entry[0]["number"].casefold()] > 1
                ):
                    line["state"] = "duplicate"
                    failed = True
                    continue
                try:
                    state, digest, marker = _inspect(
                        service,
                        config,
                        route,
                        entry,
                        directory,
                        parents,
                        line,
                        workbench=published_chain,
                        source_window=source_window,
                        inspection=inspection,
                        source_doc=page_docs[pos - 1]
                        if page_docs is not None
                        and published_chain
                        and mode == "preflight"
                        else None,
                    )
                    line["state"] = state
                    evidence.append([state, digest])
                    if state == "verified" and config.target_type == "material_group":
                        verified_groups[config.id, entry[0]["record_id"]] = (
                            service.store.setting(entry[2])["fid"]
                        )
                    if state != "verified":
                        pending.append(
                            (config, route, entry, state, digest, marker, line)
                        )
                except KingdeeClientError as exc:
                    failed = True
                    line["state"] = (
                        "target_duplicate"
                        if exc.code == "target_identity_ambiguous"
                        else "inspection_failed"
                    )
                except Exception as exc:  # noqa: BLE001 - never expose driver or target details
                    failed = True
                    line["state"] = (
                        str(exc) if isinstance(exc, Stop) else "inspection_failed"
                    )
            parents.update(verified_groups)
        if published_chain and mode in {"bind", "deliver"} and not pending:
            raise Stop("confirmation_required")
        if failed and (not published_chain or not pending):
            raise Stop("blocked")
        if not pending:
            report["status"] = "verified"
        elif mode == "reconcile":
            report["status"] = "incomplete"
        else:
            selected = pending[:limit]
            action = selected[0][3]
            if published_chain:
                allowed = {
                    "bind": {"bind", "repair"},
                    "deliver": {"deliver", "update", "resume"},
                }
                actions = {
                    key
                    for key, states in allowed.items()
                    if any(p[3] in states for p in pending)
                }
                action = next(iter(actions)) if len(actions) == 1 else "mixed"
                if mode in allowed:
                    require(selected_ids, "confirmation_required")
                    selected = [
                        p
                        for p in selected
                        if p[2][0]["record_id"] in selected_ids
                        and p[3] in allowed[mode]
                    ]
                    require(
                        selected and len(selected) == len(selected_ids),
                        "confirmation_required",
                    )
            else:
                require(all(p[3] == action for p in pending), "mixed_actions")
            token = fingerprint(
                [
                    manifest,
                    evidence,
                    limit,
                    action,
                    str(directory.resolve()),
                    *(
                        [
                            report["rows"],
                            astuple(source_window) if source_window else None,
                        ]
                        if published_chain
                        else []
                    ),
                ]
            )
            if mode == "preflight":
                report.update(
                    status="ready",
                    action=action,
                    count=len(selected),
                    confirm=token,
                    workflow=selected[0][0].target_actions
                    if action == "deliver"
                    else [],
                )
            else:
                require(
                    (mode == action or (published_chain and action == "mixed"))
                    and confirm == token,
                    "confirmation_required",
                )
                for config, route, entry, state, digest, marker, line in selected:
                    current, current_route = routing.resolve_route(
                        IntegrationConfig.from_dict(
                            service.configurations.get(config.id)
                        ),
                        route["org_code"],
                        service.targets,
                    )
                    require(
                        current == config
                        and current_route == route
                        and _inspect(
                            service,
                            current,
                            route,
                            entry,
                            directory,
                            parents,
                            line,
                            workbench=published_chain,
                            source_window=source_window,
                        )
                        == (state, digest, marker),
                        "drift",
                    )
                    report["attempted"] += 1
                    line["state"] = "check_original"
                    if mode == "bind":
                        with service._record_locks.hold(
                            (config.id, entry[0]["record_id"], None)
                        ):
                            require(
                                service.targets.command_binding(config)
                                == route["binding"]
                                and IntegrationConfig.from_dict(
                                    service.configurations.get(config.id)
                                ).version
                                == config.version,
                                "drift",
                            )
                            _bind(service, config, entry, state, digest, line)
                    else:
                        _apply(
                            service,
                            config,
                            route,
                            entry,
                            state,
                            digest,
                            marker,
                            line,
                            workbench=published_chain,
                            source_window=source_window,
                        )
                    after = _inspect(
                        service,
                        config,
                        route,
                        entry,
                        directory,
                        parents,
                        line,
                        workbench=published_chain,
                        source_window=source_window,
                    )[0]
                    require(
                        after == "verified"
                        or (mode == "bind" and after in {"update", "resume"}),
                        "check_original",
                    )
                    line["state"] = after
                report["status"] = "reconcile_required"
    except Exception as exc:  # noqa: BLE001 - never expose driver or target details
        if (
            published_chain
            and isinstance(exc, Stop)
            and report["attempted"]
            and line["state"] == "check_original"
        ):
            line["state"] = str(exc)
        report["status"] = str(exc) if isinstance(exc, Stop) else "stopped"
    report["counts"] = dict(Counter(r["state"] for r in report["rows"]))
    return report
