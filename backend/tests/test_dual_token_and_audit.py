"""Dual external token transport must not grant management access."""
import os

import pytest


@pytest.mark.parametrize("transport", ["query", "bearer", "both_same"])
def test_ocr_runtime_both_token_transports_keep_management_boundary(client, transport):
    token_response = client.post("/v1/auth/tokens", headers={"JEV-API-KEY": os.environ["JEV_API_KEY"]})
    assert token_response.status_code == 200
    token = token_response.json()["access_token"]
    kwargs = {}
    if transport in {"query", "both_same"}: kwargs["params"] = {"access_token": token}
    if transport in {"bearer", "both_same"}: kwargs["headers"] = {"Authorization": "Bearer " + token}
    assert not client.cookies
    for url in ("/v1/ocr/status", "/v1/ocr/templates", "/v1/auth/token-clock"):
        assert client.get(url, **kwargs).status_code == 200
    for url in ("/v1/integration/sources", "/v1/integration/tasks", "/v1/workspace/settings"):
        assert client.get(url, **kwargs).status_code == 401
    assert client.post("/v1/ocr/template-samples/test", **kwargs).status_code == 401
    assert not client.cookies


def test_all_document_catalogs_offer_audit_but_group_directory_is_explicit_exception(admin):
    response = admin.get("/v1/integration/catalog")
    assert response.status_code == 200
    for target in response.json()["types"]:
        if target["code"] == "material_group":
            assert target["action_chains"] == [["Save"]]
        else:
            assert ["Save", "Submit", "Audit"] in target["action_chains"]
            assert ["Save"] in target["action_chains"]
