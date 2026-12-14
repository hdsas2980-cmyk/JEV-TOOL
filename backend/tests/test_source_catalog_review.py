from copy import deepcopy

import pytest

from jev_workspace.configuration_review import (
    dependency_review,
    source_catalog_review,
    trigger_configuration_review,
)


class Directory:
    def __init__(
        self,
        *,
        tables=None,
        columns=None,
        key_candidates=None,
        fail_tables=False,
        fail_columns=False,
        fail_keys=False,
    ):
        self._tables = (
            tables
            if tables is not None
            else [
                {"schema": "dbo", "table": "Header", "kind": "table"},
                {"schema": "dbo", "table": "Detail", "kind": "view"},
            ]
        )
        self._columns = (
            columns
            if columns is not None
            else {
                "Header": [
                    {"name": name}
                    for name in (
                        "RecordID",
                        "Version",
                        "Code",
                        "HeaderRef",
                        "FilterCode",
                        "BuyerCode",
                    )
                ],
                "Detail": [{"name": name} for name in ("ID", "ItemCode")],
            }
        )
        self._key_candidates = key_candidates or {
            "Header": [
                {
                    "index_name": "PK_Header",
                    "is_primary_key": True,
                    "is_unique": True,
                    "columns": "RecordID",
                },
                {
                    "index_name": "UQ_Header_Code",
                    "is_primary_key": False,
                    "is_unique": True,
                    "columns": "Code",
                },
            ]
        }
        self.fail_tables = fail_tables
        self.fail_columns = fail_columns
        self.fail_keys = fail_keys

    def sources(self):
        return [{"id": "readonly", "database": "YP", "password_saved": True}]

    def tables(self, source_id):
        if self.fail_tables:
            raise RuntimeError("secret DSN must not be exposed")
        return self._tables

    def columns(self, source_id, schema, table):
        if self.fail_columns:
            raise RuntimeError("secret password must not be exposed")
        return self._columns.get(table, [])

    def key_candidates(self, source_id, schema, table):
        if self.fail_keys:
            raise RuntimeError("secret catalog diagnostics must not be exposed")
        return self._key_candidates.get(table, [])


def make_config():
    return {
        "source_id": "readonly",
        "source_database": "YP",
        "source_entities": [
            {
                "kind": "table",
                "schema": "dbo",
                "name": "Header",
                "alias": "h",
                "key": "RecordID",
                "version_column": "Version",
            },
            {
                "kind": "view",
                "schema": "dbo",
                "name": "Detail",
                "alias": "d",
                "key": "ID",
                "version_column": "",
            },
        ],
        "joins": [
            {
                "left_entity": "h",
                "left_field": "RecordID",
                "right_entity": "d",
                "right_field": "ID",
                "join_type": "INNER",
            }
        ],
        "mappings": [
            {
                "target": "Model.FNumber",
                "expression": {"kind": "field", "value": "h.Code"},
            }
        ],
        "filters": [
            {
                "kind": "comparison",
                "value": "eq",
                "args": [
                    {"kind": "field", "value": "h.FilterCode"},
                    {"kind": "constant", "value": "A"},
                ],
            }
        ],
        "target_options": {
            "shared_context": {
                "constants": {},
                "variables": {"shared": {"expression": "h.HeaderRef"}},
            },
            "action_parameters": {"nested": [{"field": {"kind": "field", "value": "d.ItemCode"}}]},
            "business_parameters": {"source": {"buyer_source_field": "h.BuyerCode"}},
        },
    }


def test_enable_catalog_review_checks_all_entities_and_field_dependencies():
    assert source_catalog_review(make_config(), Directory()) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda c: c["source_entities"].__setitem__(
                0, c["source_entities"][0] | {"name": "Deleted"}
            ),
            "表 dbo.Deleted",
        ),
        (
            lambda c: c["source_entities"][0].__setitem__("key", "GoneKey"),
            "记录唯一键 GoneKey",
        ),
        (
            lambda c: c["source_entities"][0].__setitem__(
                "version_column", "GoneVersion"
            ),
            "GoneVersion",
        ),
        (
            lambda c: c["mappings"][0].__setitem__(
                "expression", {"kind": "field", "value": "h.GoneCode"}
            ),
            "h.gonecode",
        ),
        (lambda c: c["joins"][0].__setitem__("right_field", "GoneJoin"), "d.GoneJoin"),
        (
            lambda c: c["target_options"]["shared_context"]["variables"][
                "shared"
            ].__setitem__("expression", "h.GoneShared"),
            "h.goneshared",
        ),
        (
            lambda c: c["target_options"]["action_parameters"]["nested"][0]["field"].__setitem__(
                "value", "d.GoneNested"
            ),
            "d.gonenested",
        ),
    ],
)
def test_enable_catalog_review_blocks_stale_source_dependencies(change, message):
    config = make_config()
    change(config)
    errors = source_catalog_review(config, Directory())
    assert any(message in error for error in errors), errors


def test_enable_catalog_review_blocks_binding_and_catalog_failures_without_leaking_secrets():
    config = make_config()
    mismatch = deepcopy(config)
    mismatch["source_database"] = "OTHER"
    assert "数据库不一致" in source_catalog_review(mismatch, Directory())[0]

    missing_password = Directory()
    missing_password.sources = lambda: [
        {"id": "readonly", "database": "YP", "password_saved": False}
    ]
    assert "只读凭据" in source_catalog_review(config, missing_password)[0]

    failed_tables = source_catalog_review(config, Directory(fail_tables=True))
    assert "无法读取来源表/视图目录" in failed_tables[0]
    assert "secret" not in str(failed_tables)

    failed_columns = source_catalog_review(config, Directory(fail_columns=True))
    assert any("无法读取来源实体" in error for error in failed_columns)
    assert "secret" not in str(failed_columns)


def test_dependency_review_exposes_recursive_source_fields_without_values_as_dependencies():
    config = make_config()
    result = dependency_review(config)
    assert result["source_fields"] == [
        ["d", "itemcode"],
        ["h", "buyercode"],
        ["h", "code"],
        ["h", "filtercode"],
        ["h", "headerref"],
    ]
    config["target_options"]["shared_context"]["variables"]["shared"]["expression"] = (
        "'h.GoneText'"
    )
    assert ["h", "gonetext"] not in dependency_review(config)["source_fields"]


def test_publish_api_blocks_live_directory_drift_and_keeps_task_disabled(
    admin, config, monkeypatch
):
    from jev_workspace import management

    saved = admin.post("/v1/integration/tasks", json=config)
    assert saved.status_code == 200, saved.text
    task = saved.json()
    task["target_options"]["trigger_selector"] = "record_id"
    updated = admin.put(f"/v1/integration/tasks/{task['id']}", json=task)
    assert updated.status_code == 200, updated.text

    service = admin.app.state.kingdee_service
    monkeypatch.setattr(management, "validate_target", lambda _config, **_options: None)
    monkeypatch.setattr(
        management, "refresh_task_target_fields", lambda _request, _value: []
    )
    monkeypatch.setattr(
        management, "target_constraint_errors", lambda _value, _remote: []
    )
    monkeypatch.setattr(service.targets, "binding", lambda _config: {"status": "bound"})
    monkeypatch.setattr(
        service.sources,
        "sources",
        lambda: [{"id": "readonly", "database": "YP", "password_saved": True}],
    )
    monkeypatch.setattr(service.sources, "tables", lambda _source_id: [])

    response = admin.post(
        f"/v1/integration/tasks/{task['id']}/publish",
        json={"expected_version": updated.json()["version"], "expected_revision": updated.json()["revision"]},
    )
    assert response.status_code == 409
    assert "来源表" in response.json()["detail"]
    assert admin.get(f"/v1/integration/tasks/{task['id']}").json()["enabled"] is False


def test_source_catalog_review_requires_key_for_every_entity():
    config = make_config()
    config["source_entities"][1]["key"] = ""
    errors = source_catalog_review(config, Directory())
    assert any("dbo.Detail" in error and "唯一键" in error for error in errors), errors


def test_trigger_configuration_review_requires_root_key_and_business_number_field():
    config = make_config()
    config["target_options"]["trigger_selector"] = "record_id"
    assert trigger_configuration_review(config) == []

    config["source_entities"][0]["key"] = ""
    assert "来源主表尚未配置记录唯一键" in trigger_configuration_review(config)[0]

    config["source_entities"][0]["key"] = "RecordID"
    config["target_options"]["trigger_selector"] = "business_no"
    assert "没有配置业务编号字段" in trigger_configuration_review(config)[0]

    config["target_options"]["business_parameters"] = {
        "source": {"business_field": "h.Code"}
    }
    assert trigger_configuration_review(config) == []


@pytest.mark.parametrize(
    ("selector", "root_key", "business_field", "expected"),
    [
        ("record_id", "", None, "来源主表尚未配置记录唯一键"),
        ("business_no", "RecordID", None, "没有配置业务编号字段"),
    ],
)
def test_publish_api_blocks_incomplete_trigger_identity(
    admin, config, monkeypatch, selector, root_key, business_field, expected
):
    from jev_workspace import management

    config["target_options"]["trigger_selector"] = selector
    config["source_entities"][0]["key"] = root_key
    if business_field:
        config["target_options"]["business_parameters"] = {
            "source": {"business_field": business_field}
        }
    created = admin.post("/v1/integration/tasks", json=config)
    assert created.status_code == 200, created.text
    task = created.json()
    monkeypatch.setattr(management, "validate_target", lambda _config, **_options: None)

    response = admin.post(
        f"/v1/integration/tasks/{task['id']}/publish",
        json={"expected_version": task["version"], "expected_revision": task["revision"]},
    )
    assert response.status_code == 409
    assert expected in response.json()["detail"]
    assert admin.get(f"/v1/integration/tasks/{task['id']}").json()["enabled"] is False


@pytest.mark.parametrize("selector", ["record_id", "business_no"])
@pytest.mark.parametrize("missing_index", [0, 1])
def test_validate_api_rejects_missing_identity_on_every_entity(admin, config, selector, missing_index):
    config["target_options"]["trigger_selector"] = selector
    config["target_options"]["business_parameters"] = {
        "source": {"business_field": "s.code"}
    }
    config["source_entities"].append({"kind": "table", "schema": "dbo", "name": "Detail", "alias": "d", "key": "ID"})
    config["source_entities"][missing_index]["key"] = " "
    response = admin.post("/v1/integration/tasks/validate", json=config)
    assert response.status_code == 200
    result = response.json()
    assert result["valid"] is False
    assert result["target_written"] is False
    assert any("唯一键" in error for error in result["errors"]), result


def test_trigger_review_requires_detail_key_too():
    value = make_config()
    value["target_options"]["trigger_selector"] = "record_id"
    value["source_entities"][1]["key"] = ""
    assert "Detail" in trigger_configuration_review(value)[0]


def test_source_catalog_accepts_non_recordid_primary_key_for_stable_identity():
    config = make_config()
    config["source_entities"][0]["key"] = "uGroupID"
    directory = Directory(
        columns={
            **Directory()._columns,
            "Header": [
                {"name": name}
                for name in (
                    "RecordID",
                    "uGroupID",
                    "Version",
                    "Code",
                    "HeaderRef",
                    "FilterCode",
                    "BuyerCode",
                )
            ],
        },
        key_candidates={
            "Header": [
                {
                    "index_name": "PK_Header",
                    "is_primary_key": True,
                    "is_unique": True,
                    "columns": "uGroupID",
                },
                {
                    "index_name": "UQ_Header_RecordID",
                    "is_primary_key": False,
                    "is_unique": True,
                    "columns": "RecordID",
                },
            ]
        },
    )
    config["target_options"]["trigger_selector"] = "record_id"
    assert source_catalog_review(config, directory) == []


def test_source_catalog_rejects_non_unique_table_field_as_stable_key():
    config = make_config()
    config["source_entities"][0]["key"] = "HeaderRef"
    errors = source_catalog_review(config, Directory())
    assert any("HeaderRef 不是单字段主键或唯一索引" in error for error in errors)


def test_source_catalog_requires_recordid_only_for_recordid_trigger():
    config = make_config()
    config["target_options"]["trigger_selector"] = "record_id"
    columns = deepcopy(Directory()._columns)
    columns["Header"] = [row for row in columns["Header"] if row["name"] != "RecordID"]
    errors = source_catalog_review(config, Directory(columns=columns))
    assert any("不存在 RecordID 字段" in error for error in errors)


def test_business_number_trigger_field_must_belong_to_root_entity():
    config = make_config()
    config["target_options"]["trigger_selector"] = "business_no"
    config["target_options"]["business_parameters"]["source"]["business_field"] = "d.ItemCode"
    trigger_errors = trigger_configuration_review(config)
    assert any("必须来自来源主表" in error for error in trigger_errors)
    catalog_errors = source_catalog_review(config, Directory())
    assert any("必须来自来源主表" in error for error in catalog_errors)


def test_legacy_confirmation_error_is_no_longer_a_public_execution_gate():
    from jev_workspace.public_errors import public_error
    message = public_error(ValueError("任务尚有NX/对账规则待业务确认，禁止预检或启用；请先完成任务备注中的确认项。"))
    assert "业务确认" not in message
    assert "任务备注" not in message
    assert "禁止预检或启用" not in message


def test_domain_preflight_reports_real_configuration_error_even_with_legacy_pending_data(config):
    from jev_workspace.core.integrations.configuration import IntegrationConfig
    from jev_workspace.core.integrations.preview import validate_target
    from jev_workspace.public_errors import public_error
    config["target_options"]["pending_confirmations"] = ["核对组织"]
    config["mappings"] = []  # a real structural error, not local required fields
    with pytest.raises(ValueError) as captured:
        validate_target(IntegrationConfig.from_dict(config))
    text = str(captured.value)
    assert "业务确认" not in text and "任务备注" not in text
    public = public_error(captured.value)
    assert "业务确认" not in public and "任务备注" not in public
    assert public

