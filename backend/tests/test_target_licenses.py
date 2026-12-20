from datetime import UTC, datetime, timedelta

import pytest

from jev_workspace.directory_access import PREFIX

URL = "/v1/integration/target-licenses"
DIRECTORY = "/v1/integration/target-directory"
TARGET = "/v1/integration/targets/demo"


@pytest.fixture
def bound(admin, monkeypatch):
    service = admin.app.state.kingdee_service
    profile = {
        "id": "demo",
        "name": "Test",
        "account_id": "demo",
        "username": "writer",
        "base_url": "https://test.invalid",
    }
    revision = admin.put(
        TARGET, json={"config": profile, "password": "business"}
    ).json()["connection_revision"]
    binding = {"profile_id": "demo", "expected_revision": revision}
    seen = []

    class Client:
        def __init__(self, *, connection):
            self.connection = connection

        def login(self):
            seen.append(self.connection.username)
            if self.connection.password != "business":
                raise ValueError("server detail must stay private")

    monkeypatch.setattr(service.targets, "_client", Client)
    return service, profile, binding, seen


def snapshot(admin):
    return admin.get(
        DIRECTORY,
        params={"profile_id": "demo", "account_id": "demo", "purpose": "inspect"},
    ).json()


def test_target_licenses_private(client):
    assert client.post(URL, json={}).status_code == 401


def test_single_credential_and_retired_routes(admin, bound):
    service, profile, binding, seen = bound
    assert admin.get("/v1/integration/directory-admin").status_code in (404, 405)
    assert admin.post("/v1/integration/directory-admin", json={}).status_code in (
        404,
        405,
    )
    for extra in [
        dict(action="save"),
        dict(action="clear"),
        dict(action="licenses", username="reader", password="bad"),
        dict(action="import", report={"source": "administrator"}),
    ]:
        assert admin.post(URL, json={**binding, **extra}).status_code == 422
    assert (
        admin.post(
            URL, json={**binding, "expected_revision": "a" * 64, "action": "licenses"}
        ).status_code
        == 409
    )
    assert not seen
    service.store.put_setting(
        PREFIX + "demo",
        {
            "scope": snapshot(admin)["scope"],
            "username": "old",
            "password_encrypted": "bad",
        },
    )
    assert (
        admin.put(
            TARGET,
            json={
                "config": profile,
                "expected_revision": binding["expected_revision"],
                "password": "business",
            },
        ).status_code
        == 200
    )
    assert not service.store.setting(PREFIX + "demo")


def test_online_license_uses_connection_only(admin, bound, monkeypatch):
    service, _, binding, seen = bound
    state = snapshot(admin)
    service.store.put_setting(
        PREFIX + "demo",
        {
            "scope": state["scope"],
            "username": "reader",
            "password_encrypted": "unreadable",
        },
    )
    body = dict(**binding, action="licenses")
    row = {
        "Id": "20",
        "ParentId": "",
        "Name": "采购管理",
        "Type": "SubSystem",
        "Isbought": True,
        "Quantity": 10,
    }
    rows = [
        row,
        dict(row, ParentId="2"),
        dict(row, Type="Group", Name="销售管理"),
        dict(row, Id="21", Type="Feature", Name="库存管理", Isbought=False),
    ]
    client = service.targets._client

    def login(self):
        name = self.connection.username
        seen.append(name)
        assert (
            self.connection.password
            == {"writer": "business", "reader": "directory-only"}[name]
        )
        return "ok"

    def post(self, path, data, session, **options):
        assert (
            path.endswith(".LicService.GetLicenseItems.common.kdsvc")
            and data == {}
            and session == "ok"
        )
        assert options["no_redirects"] and options["max_response_bytes"] == 4194304
        return {"Successful": True, "ErrorCode": 0, "Result": rows}

    monkeypatch.setattr(client, "login", login)
    monkeypatch.setattr(client, "_post", post, raising=False)

    def read():
        return admin.get(
            "/v1/integration/target-directory",
            params={"profile_id": "demo", "account_id": "demo"},
        ).json()

    assert admin.post(URL, json=body).json()["identity_source"] == "connection"
    result = read()
    assert result["modules"] == {"采购管理": "granted", "共享基础资料": "shared"}
    assert seen == ["writer"]
    rows[0] = dict(row, Isbought="false")
    assert admin.post(URL, json=body).status_code == 502
    assert read()["licenses"] == result["licenses"]
    assert seen[-1] == "writer"
    monkeypatch.setattr(
        client, "login", lambda self: (_ for _ in ()).throw(ValueError())
    )
    assert admin.post(URL, json=body).status_code == 502


def test_license_expiry_scope_ambiguous_and_offline_objects(tmp_path):
    import json

    from jev_workspace import kingdee_licenses as lic
    from jev_workspace.object_directory import directory

    profile = {
        "id": "1",
        "system": "kingdee",
        "account_id": "a",
        "username": "u",
        "base_url": "https://test.invalid",
    }
    read = lambda: directory(tmp_path, profile, [])
    scope = read()["scope"]
    folder = tmp_path / "kingdee-directory"
    row = {
        "Id": "20",
        "ParentId": "",
        "Name": "采购管理",
        "Type": "SubSystem",
        "Isbought": True,
        "Quantity": 1,
    }
    lic.save(folder, scope, [row, dict(row, Id="30", Isbought=False)])
    (folder / "objects.json").write_text(
        json.dumps([{"module": "采购管理", "form_id": "TEST", "label": "样本"}])
    )
    obj = next(x for x in read()["items"] if x["form_id"] == "TEST")
    assert "code" not in obj and obj["reason"] and obj["license"] == "unknown"
    assert not directory(tmp_path, dict(profile, account_id="b"), [])["licenses"]
    path = folder / (scope + ".licenses.json")
    data = json.loads(path.read_text("utf8"))
    data["checked_at"] = (datetime.now(UTC) - timedelta(hours=25)).isoformat()
    path.write_text(json.dumps(data))
    assert not read()["licenses"] and read()["warning"]


def test_purchase_round_trip_and_supply_chain_only(admin, bound):
    _, _, binding, _ = bound
    state = snapshot(admin)
    now = datetime.now(UTC)
    row = {
        "Id": "20",
        "ParentId": "",
        "Name": "采购管理",
        "Type": "SubSystem",
        "Isbought": True,
        "Quantity": 1,
    }
    report = {
        "schema": 1,
        "scope": state["scope"],
        "source": "kingdee.license-items",
        "checked_at": now.isoformat(),
        "items": [
            row,
            dict(row, Id="21", Name="库存管理", Isbought=False),
            dict(row, Id="23", Name="销售管理", Type="Group"),
        ],
    }

    def put(**changes):
        return admin.post(
            URL,
            json=dict(
                **binding,
                action="import",
                report={**report, **changes},
            ),
        )

    def read(purpose):
        r = admin.get(
            "/v1/integration/target-directory",
            params={"profile_id": "demo", "account_id": "demo", "purpose": purpose},
        )
        assert r.status_code == 200
        return r.json()

    assert not read("task")["items"]
    assert put().json()["count"] == 3
    assert put().status_code == 200
    for change in [
        {"scope": "x"},
        {"items": [dict(row, Isbought=1)]},
        {"items": [dict(row, extra="x")]},
        {"checked_at": (now - timedelta(hours=25)).isoformat()},
        {"checked_at": (now - timedelta(minutes=1)).isoformat()},
        {"checked_at": (now + timedelta(hours=1)).isoformat()},
        {"checked_at": "bad"},
    ]:
        assert put(**change).status_code == 422
    check = read("inspect")
    assert (
        check["licenses"] == report["items"]
        and check["license_checked_at"] == report["checked_at"]
    )
    assert {"BD_Customer", "BD_Department", "BD_Empinfo"} <= {
        x["form_id"] for x in check["items"]
    }
    task = read("task")
    assert task["modules"] == {"采购管理": "granted", "共享基础资料": "shared"}
    assert all(x["code"] and not x["reason"] for x in task["items"])
    assert {x["operation"] for x in task["items"] if x["form_id"] == "BD_MATERIAL"} == {
        "Save",
        "GroupSave",
    }
    assert not task["licenses"] and len(task["items"]) == 11
    assert {(item["form_id"], item["code"]) for item in task["items"]} >= {
        ("BD_Customer", "customer"), ("PUR_Requisition", "purchase_requisition"),
    }
    assert [x["code"] for x in task["items"] if x["form_id"] == "BD_Department"] == [
        "department"
    ]


def test_all_supply_modules_and_ambiguous_purchase(tmp_path):
    from jev_workspace import kingdee_licenses as lic
    from jev_workspace.management import catalog
    from jev_workspace.object_directory import (
        SUPPLY_CHAIN,
        directory,
        licensed_directory,
    )

    profile = {
        "id": "1",
        "system": "kingdee",
        "account_id": "x",
        "username": "writer",
        "base_url": "https://test.invalid",
    }

    def read():
        return directory(tmp_path, profile, catalog()["types"])

    rows = [
        {
            "Id": key,
            "ParentId": "",
            "Type": kind,
            "Name": name,
            "Isbought": True,
            "Quantity": 1,
        }
        for name, (key, kind) in SUPPLY_CHAIN.items()
    ]
    folder = tmp_path / "kingdee-directory"
    lic.save(folder, read()["scope"], rows)
    result = licensed_directory(read(), selectable_only=True)
    assert len(result["items"]) == 19
    modules = {x["form_id"]: x["module"] for x in result["items"]}
    assert (
        modules["BD_STOCK"]
        == modules["STK_MisDelivery"]
        == modules["STK_Miscellaneous"]
        == "库存管理"
    )
    assert modules["SP_InStock"] == "简单生产"
    lic.save(folder, read()["scope"], rows + [dict(rows[0], Id="999")])
    assert "采购管理" not in licensed_directory(read(), selectable_only=True)["modules"]


def test_indexed_inspection_respects_module_and_never_enables_delivery(
    admin, bound, monkeypatch
):
    import json

    from jev_workspace import directory_access as module
    from jev_workspace import kingdee_licenses as lic

    service, _, binding, logins = bound
    state = snapshot(admin)
    folder = admin.app.state.settings.root / "kingdee-directory"
    purchase = {
        "Id": "20",
        "Name": "采购管理",
        "Type": "SubSystem",
        "ParentId": "",
        "Isbought": True,
        "Quantity": 1,
    }
    lic.save(folder, state["scope"], [purchase])
    index = [
        {"module": "采购管理", "label": "收料通知单", "form_id": "PUR_ReceiveBill"},
        {"module": "采购管理", "label": "销售退货单", "form_id": "SAL_RETURNSTOCK"},
        {"module": "采购管理", "label": "采购计划方案", "form_id": "PUR_PlanScheme"},
        {"module": "库存管理", "label": "调拨申请单", "form_id": "STK_TRANSFERAPPLY"},
    ]
    (folder / "objects.json").write_text(json.dumps(index), "utf8")

    def inspect(form):
        return admin.get(
            DIRECTORY,
            params={
                "profile_id": "demo",
                "account_id": "demo",
                "purpose": "inspect",
                "scope": state["scope"],
                "form_id": form,
                "expected_revision": binding["expected_revision"],
            },
        )

    def forms(purpose):
        params = {"profile_id": "demo", "account_id": "demo", "purpose": purpose}
        return {
            x["form_id"]
            for x in admin.get(
                "/v1/integration/target-directory", params=params
            ).json()["items"]
        }

    assert forms("inspect") & {x["form_id"] for x in index} == {"PUR_ReceiveBill"}
    assert "PUR_ReceiveBill" not in forms("task")
    for item in index[1:]:
        assert inspect(item["form_id"]).status_code == 409
    assert not logins
    monkeypatch.setattr(service.targets._client, "login", lambda self: "ok")
    monkeypatch.setattr(
        module.KingdeeInspection,
        "business_info",
        lambda self, form: {
            "Id": form,
            "Entrys": [
                {
                    "Key": "Head",
                    "Fields": [
                        {"Key": "FNumber", "Name": "编码", "DefValue": "not-for-export"}
                    ],
                }
            ],
        },
    )
    response = inspect("PUR_ReceiveBill")
    assert response.status_code == 200 and "not-for-export" not in response.text
    data = response.json()
    assert data["write_verified"] is False and data["identity_source"] == "connection"
    assert data["raw_fields"] == 1 and data["fields"][0]["key"] == "FNumber"
    assert len(data["entities"]) == 1 and data["inspected_at"] and data["digest"]
    lic.save(folder, state["scope"], [dict(purchase, Isbought=False)])
    assert not forms("inspect") and not forms("task")
    assert inspect("PUR_ReceiveBill").status_code == 409


def test_picker_exposes_only_purchased_and_never_promotes_readonly(admin, bound):
    import json
    from jev_workspace import kingdee_licenses as lic

    _, _, _, seen = bound
    folder = admin.app.state.settings.root / "kingdee-directory"
    scope = snapshot(admin)["scope"]
    row = dict(
        Id="GL", Name="总账", Type="SubSystem", Isbought=True, Quantity=1, ParentId=""
    )
    lic.save(
        folder,
        scope,
        [
            row,
            dict(row, ParentId="other"),
            dict(row, Id="FA", Name="固定资产", Isbought=False),
            dict(row, Id="47", Name="生产管理"),
            dict(row, Id="2", Name="财务", Type="Group"),
            dict(row, Id="30", Name="冲突"),
            dict(row, Id="31", Name="冲突"),
            dict(row, Id="40", Name="重名"),
            dict(row, Id="40", Name="同号"),
        ],
    )
    (folder / "objects.json").write_text(
        json.dumps(
            [
                dict(module="总账", label="凭证", form_id="GL_VOUCHER"),
                dict(module="固定资产", label="卡片", form_id="FA_CARD"),
                dict(module="总账", label="伪订单", form_id="PUR_PurchaseOrder"),
            ]
        )
    )
    for purpose in ["picker", "task"]:
        data = admin.get(
            DIRECTORY,
            params={"profile_id": "demo", "account_id": "demo", "purpose": purpose},
        ).json()
        assert not data["licenses"]
        if purpose == "task":
            assert not data["items"] and not data["modules"]
        else:
            assert set(data["modules"]) == {"总账", "生产管理"}
            assert [x["form_id"] for x in data["items"]] == ["GL_VOUCHER"]
            assert data["items"][0]["reason"] and not data["items"][0].get("code")
    assert not seen
