"""Source-specific confirmation with isolated resources; no production network."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from jev_workspace.collection import source_confirmation as module
from jev_workspace.collection.contracts import DingTalkSource, DatabaseSource
from jev_workspace.collection.repository import CollectionConflict


class Resources:
    def __init__(self):
        self.state = {"revision": 3, "applications": {"app": {"revision": 1}},
                      "databases": {"db": {"revision": 1}}}
        self.calls = []
    def read(self):
        return deepcopy(self.state)
    def database_reader(self, ref, *, state):
        self.calls.append(ref)
        return SimpleNamespace(validate=lambda source: {"fingerprint": "a" * 64})


def ding():
    return DingTalkSource(application_ref="app")




def test_fixed_protocol_does_not_claim_authorization_or_persist():
    resources = Resources()
    service = module.SourceConfirmations()
    before = resources.read()
    result = service.confirm(resources, ding(), 3, acknowledged=True)
    assert result["basis"] == "fixed_protocol" and not result["network_used"]
    assert "尚未验证" in result["message"]
    assert resources.read() == before and not resources.calls
    service.verify(result["source_confirmation"], resources.read(), ding())


@pytest.mark.parametrize("changed", ["source", "revision", "resource", "credential", "expired", "restart", "forged"])
def test_confirmation_invalidation(changed):
    resources = Resources()
    clock = [0]
    service = module.SourceConfirmations(clock=lambda: clock[0])
    result = service.confirm(resources, ding(), 3, acknowledged=True)
    source = ding()
    token = result["source_confirmation"]
    if changed == "source": source = DingTalkSource(application_ref="app", window="lookback")
    if changed == "revision": resources.state["revision"] += 1
    if changed == "resource": resources.state["applications"]["app"]["revision"] += 1
    if changed == "credential": resources.state["applications"]["app"]["credential_revision"] = 2
    if changed == "expired": clock[0] = 600
    if changed == "restart": service = module.SourceConfirmations()
    if changed == "forged": token = "forged"
    with pytest.raises(CollectionConflict, match="失效"):
        service.verify(token, resources.read(), source)






def test_database_checks_actual_metadata_without_reading_rows():
    resources = Resources()
    source = DatabaseSource(connection_ref="db", table="Records", columns=["id"], key_fields=["id"], schema_fingerprint="a"*64)
    result = module.SourceConfirmations().confirm(resources, source, 3, acknowledged=True)
    assert result["basis"] == "database_metadata" and result["field_count"] == 1
    assert resources.calls == ["db"] and "record_count" not in result




def test_explicit_consent_revision_and_capacity():
    resources = Resources()
    clock = [0]
    service = module.SourceConfirmations(clock=lambda: clock[0])
    with pytest.raises(ValueError, match="确认"): service.confirm(resources, ding(), 3, acknowledged=False)
    with pytest.raises(CollectionConflict): service.confirm(resources, ding(), 2, acknowledged=True)
    for _ in range(256): service.confirm(resources, ding(), 3, acknowledged=True)
    with pytest.raises(CollectionConflict, match="上限"): service.confirm(resources, ding(), 3, acknowledged=True)
    clock[0] = 601
    service.confirm(resources, ding(), 3, acknowledged=True)
    assert len(service._receipts) == 1


def test_api_confirmed_save_and_expired_receipt_cannot_downgrade(admin):
    source = {"kind": "dingtalk.attendance", "application_ref": "app"}
    assert admin.put("/v1/collection/applications/item?identifier=app", json={"expected_revision": 0,
        "definition": {"name": "app", "app_key": "key", "app_secret": "synthetic"}}).status_code == 200
    response = admin.post("/v1/collection/source-contract", json={"expected_revision": 1, "source": source, "confirm": True})
    assert response.status_code == 200, response.text
    token = response.json()["source_confirmation"]
    definition = {"name": "draft", "source": source, "sink": {"connection_ref": "target", "table": "DingDingAttendanceRecordTable"}}
    body = {"expected_revision": 1, "definition": definition, "source_confirmation": token}
    invalid = admin.post("/v1/collection/tasks", json=body | {"source_confirmation": "forged"})
    assert invalid.status_code == 409
    assert admin.get("/v1/collection/tasks").json()["items"] == []
    saved = admin.post("/v1/collection/tasks", json=body)
    assert saved.status_code == 201, saved.text
    assert token not in saved.text
    stale = admin.post("/v1/collection/tasks", json=body | {"expected_revision": 2})
    assert stale.status_code == 409


def test_late_database_result_discarded_on_resource_change():
    resources = Resources()
    def reader(*args, **kwargs):
        def validate(source):
            resources.state["revision"] += 1
            return {"fingerprint": "a" * 64}
        return SimpleNamespace(validate=validate)
    resources.database_reader = reader
    service = module.SourceConfirmations()
    source = DatabaseSource(connection_ref="db", table="Records", columns=["id"], key_fields=["id"])
    with pytest.raises(CollectionConflict, match="丢弃"):
        service.confirm(resources, source, 3, acknowledged=True)
    assert not service._receipts
