"""Dual external token transport must not grant management access."""
import os

import pytest


@pytest.mark.parametrize("transport", ["query", "bearer", "both_same"])
def test_only_bearer_jwt_is_valid_and_admin_can_access_modules(client, transport):
    token=client.post("/v1/auth/login",json={"username":"admin","password":"IsolatedWorkspacePassword!"}).json()["access_token"]
    client.cookies.clear()
    kwargs={}
    if transport in {"query","both_same"}:kwargs["params"]={"access_token":token}
    if transport in {"bearer","both_same"}:kwargs["headers"]={"Authorization":"Bearer "+token}
    for url in ("/v1/workspace/ocr/status","/v1/workspace/ocr/templates","/v1/auth/token-clock","/v1/integration/sources","/v1/integration/tasks","/v1/workspace/settings"):
        assert client.get(url,**kwargs).status_code==((410 if url=="/v1/workspace/settings" else 200) if transport=="bearer" else 401)


def test_all_document_catalogs_offer_audit_but_group_directory_is_explicit_exception(admin):
    response = admin.get("/v1/integration/catalog")
    assert response.status_code == 200
    for target in response.json()["types"]:
        if target["code"] == "material_group":
            assert target["action_chains"] == [["Save"]]
        else:
            assert ["Save", "Submit", "Audit"] in target["action_chains"]
            assert ["Save"] in target["action_chains"]
