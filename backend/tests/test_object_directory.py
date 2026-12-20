import json
from datetime import datetime, timedelta, timezone
from jev_workspace.management import catalog
from jev_workspace.object_directory import directory, scope_id


def test_directory_does_not_turn_observation_into_authority(tmp_path):
    profile = dict(
        id="test",
        system="kingdee",
        base_url="https://test.invalid",
        account_id="A",
        username="x",
    )

    def read(bound=profile):
        return directory(tmp_path, bound, catalog()["types"])

    first = read()
    assert len([i for i in first["items"] if i.get("code")]) == 19
    assert {
        i["operation"] for i in first["items"] if i["form_id"] == "BD_MATERIAL"
    } == {"Save", "GroupSave"}
    assert all(
        i["license"] == "unknown" and i["permission"] == "unknown"
        for i in first["items"]
    )
    assert all(i["reason"] for i in first["items"] if not i.get("code"))
    now = datetime.now(timezone.utc)
    record = dict(
        schema=1,
        scope=first["scope"],
        source="administrator",
        checked_at=(now - timedelta(hours=1)).isoformat(),
        valid_until=(now + timedelta(hours=1)).isoformat(),
        modules=[
            dict(name="采购管理", license="denied"),
            dict(name="自定义", license="granted"),
        ],
        objects=[
            dict(
                module="自定义",
                label="定制单",
                form_id="TEST_Object",
                operation="Save",
                permission="granted",
                enabled="yes",
            ),
            dict(
                module="自定义",
                label="物料组",
                form_id="BD_MATERIAL",
                operation="GroupSave",
                permission="denied",
                enabled="yes",
            ),
        ],
    )
    folder = tmp_path / "kingdee-directory"
    folder.mkdir()
    p = folder / (scope_id(profile) + ".json")
    p.write_text(json.dumps(record))
    data = read()
    # Historical manual ACL files can neither grant nor deny access.
    assert data == first
    for key in ("id", "username", "base_url", "account_id"):
        other = read(dict(profile, **{key: "different"}))
        assert other["scope"] != first["scope"] and not other["licenses"]
    p.write_text("broken")
    assert read() == first
