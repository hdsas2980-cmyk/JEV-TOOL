import os

from jev_workspace.management import _apply_ocr_template_rules


def test_ocr_template_lifecycle_and_split_logs(admin):
    listed = admin.get("/v1/ocr/templates")
    assert listed.status_code == 200
    assert {item["kind"] for item in listed.json()["items"]} == {"identity", "card"}
    item = next(row for row in listed.json()["items"] if row["kind"] == "identity")
    assert item["initial_parameters"]["confidence_threshold"] >= 0.90
    assert item["parameter_notes"]["purpose"]
    # Rule editing is intentionally not exposed: templates evolve through
    # explicit sample batches, while the initial recognition contract remains
    # locked and resettable.
    rejected_manual_update = admin.put("/v1/ocr/templates", json={"template_id": item["id"], "name": item["name"], "kind": item["kind"], "sample_count": max(1, item["sample_count"]), "rules": {"fields": {"id_number": {"pattern": "^[0-9Xx]{18}$", "confidence_threshold": 0.9}}}, "model": item["model"]})
    assert rejected_manual_update.status_code == 404
    assert "items" in admin.get("/v1/ocr/template-logs").json()


def test_ocr_templates_are_not_created_from_samples_and_existing_template_can_be_calibrated(admin):
    examples = admin.get("/v1/ocr/templates?include_examples=true")
    assert examples.status_code == 200
    item = next(row for row in examples.json()["items"] if row["kind"] == "card")
    rejected = admin.post("/v1/ocr/templates/auto-create", data={"name": "卡片样本", "kind": "card"}, files=[("samples", ("C-01.jpg", b"fake-image", "image/jpeg"))])
    assert rejected.status_code == 404
    assert admin.post(f"/v1/ocr/templates/{item['id']}/samples/test", files=[("samples", ("C-01.jpg", b"fake-image", "image/jpeg"))]).status_code == 404
    calibrated = admin.post("/v1/ocr/template-samples/test", data={"template_id": item["id"]}, files=[("samples", ("C-01.jpg", b"fake-image", "image/jpeg"))])
    assert calibrated.status_code == 200
    body = calibrated.json()
    assert body["sample_summary"]["processed"] == 1
    assert body["parameters"]["confidence_threshold"] >= 0.90
    assert body["parameters"]["position_capture"] in {"baseline", "sample-assisted"}
    assert body["parameters"]["confidence_threshold"] == 0.90
    assert body["parameters"]["calibration_mode"] == "sample_profile_only"
    assert body["parameters"]["model_training"] is False
    assert body["last_sample_summary"]["processed"] == 1
    reset = admin.post("/v1/ocr/template-parameters/reset", json={"template_id": item["id"]})
    assert reset.status_code == 200
    assert reset.json()["parameters"]["confidence_threshold"] >= 0.90


def test_attendance_collection_status_exposes_modes_and_stats(admin):
    response = admin.get("/v1/attendance/collection-status")
    assert response.status_code == 200
    body = response.json()
    assert body["collection_modes"] == {"manual": True, "scheduled": True, "realtime_polling": False}
    assert "stats" in body


def test_printing_is_owned_by_an_external_program(client, admin):
    status = client.get("/v1/workspace/status").json()
    assert status["printing_available"] is False
    assert status["printing_embedded"] is False
    assert status["printing_mode"] == "external_program"
    assert admin.get("/v1/print/templates").status_code == 404
    assert admin.post("/v1/print/templates", json={}).status_code == 404
    assert admin.get("/v1/print/service").status_code == 404


def test_ocr_runtime_flow_uses_short_token_and_template_id(client):
    token = client.post("/v1/auth/login", json={"username":"admin","password":"IsolatedWorkspacePassword!"}).json()["access_token"]
    headers = {"Authorization": "Bearer "+token}
    status = client.get("/v1/ocr/status", headers=headers)
    assert status.status_code == 200
    assert status.json()["call_flow"][2].endswith("template_id")
    templates = client.get("/v1/ocr/templates", headers=headers)
    assert templates.status_code == 200
    template_id = next(item["id"] for item in templates.json()["items"] if item["kind"] == "identity")
    bad = client.post("/v1/ocr/recognitions", headers=headers, data={"template_id": template_id}, files={"image": ("bad.txt", b"no", "text/plain")})
    assert bad.status_code == 415 and bad.json()["error"] == "unsupported_image"



def test_card_template_extracts_number_embedded_in_label_without_changing_gui_shape():
    response = {
        "fields": {},
        "raw_ocr_lines": [
            {"text": "中国银行6217858000183478", "confidence": 0.89},
            {"text": "DEBIT", "confidence": 0.99},
        ],
    }
    result = _apply_ocr_template_rules(response, {"id": "ocr-card", "kind": "card", "version": 1, "rules": {"fields": {}}})
    assert result["fields"]["card_number"] == {
        "value": "6217858000183478", "confidence": 0.89, "valid": False, "warnings": ["卡号长度或校验位未通过，禁止自动补位"]
    }
    assert result["processing"]["template_kind"] == "card"


def test_card_candidate_prefers_complete_high_confidence_number_from_preprocessed_rows():
    response = {
        "fields": {},
        "raw_ocr_lines": [
            {"text": "6217858000183478", "confidence": 0.81},
            {"text": "62178580001834789", "confidence": 0.92},
            {"text": "6217858000183478459", "confidence": 0.946},
        ],
    }
    result = _apply_ocr_template_rules(response, {"id": "ocr-card", "kind": "card", "version": 1, "rules": {"fields": {}}})
    assert result["fields"]["card_number"]["value"] == "6217858000183478459"
    assert result["fields"]["card_number"]["confidence"] == 0.946
