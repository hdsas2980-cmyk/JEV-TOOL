from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
AUDIT_PATH = BACKEND / "packaging" / "audit_runtime.py"
SPEC_PATH = BACKEND / "packaging" / "jev-workspace.spec"


def load_audit_module():
    spec = importlib.util.spec_from_file_location("jev_workspace_runtime_audit", AUDIT_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_web_runtime_rejects_legacy_and_desktop_modules():
    audit = load_audit_module()
    candidates = {
        "jev_workspace.core.app",
        "jev_workspace.core.deployment.environment",
        "jev_workspace.core.deployment.instance_guard",
        "jev_workspace.core.app.desktop",
        "jev_workspace.core.app.integration_workspace",
        "jev_workspace.core.app.future_desktop_surface",
        "tkinter.ttk",
        "customtkinter.windows",
        "pystray._win32",
        "jev_idcard.services.recognition",
    }
    assert audit.forbidden_modules(candidates) == [
        "customtkinter.windows",
        "jev_idcard.services.recognition",
        "jev_workspace.core.app",
        "jev_workspace.core.app.desktop",
        "jev_workspace.core.app.future_desktop_surface",
        "jev_workspace.core.app.integration_workspace",
        "pystray._win32",
        "tkinter.ttk",
    ]


def test_pyinstaller_spec_has_no_sibling_legacy_source_path():
    text = SPEC_PATH.read_text(encoding="utf-8")
    assert "root.parent.parent" not in text
    assert "jev-idcard" not in text
    assert 'pathex=[str(root / "src")]' in text


def test_web_source_has_no_legacy_package_imports():
    offenders = []
    for path in (BACKEND / "src").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "jev_idcard" in text or "jev-idcard" in text:
            offenders.append(str(path.relative_to(BACKEND)))
    assert offenders == []


def test_importing_web_app_does_not_load_desktop_modules():
    import jev_workspace.app  # noqa: F401

    audit = load_audit_module()
    assert audit.forbidden_modules(sys.modules) == []


def test_dependency_report_explicitly_limits_gui_audit_scope(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    audit = load_audit_module()
    (tmp_path / "Runtime" / "_internal" / "pymssql").mkdir(parents=True)
    (tmp_path / "Runtime" / "jev-runtime.exe").touch()
    (tmp_path / "Runtime" / "_internal" / "pymssql" / "_mssql.pyd").touch()
    (tmp_path / "frontend").mkdir()
    for name in ("workspace", "sql-editor", "sql-format"):
        (tmp_path / "frontend" / (name + "-hash.js")).touch()
    modules = {"jev_workspace.gateway." + name for name in ("api", "host", "models", "service", "storage", "sql", "database")}
    modules.update({"jev_workspace.collection." + name for name in ("api", "service", "ownership", "legacy", "database_reader", "database_job", "mqtt_retirement", "record_store", "checkpoints", "credentials")})
    monkeypatch.setattr(audit, "ZlibArchiveReader", lambda path: SimpleNamespace(toc=modules))
    audit.audit(tmp_path, tmp_path / "unused.pyz")
    modules.add("jev_workspace.core.services.attendance")
    with pytest.raises(RuntimeError, match="已退役考勤执行器"):
        audit.audit(tmp_path, tmp_path / "unused.pyz")
    modules.remove("jev_workspace.core.services.attendance")
    modules.add("paho.mqtt.client")
    with pytest.raises(RuntimeError, match="已退役MQTT"):
        audit.audit(tmp_path, tmp_path / "unused.pyz")
    modules.remove("paho.mqtt.client")
    modules.remove("jev_workspace.collection.mqtt_retirement")
    with pytest.raises(RuntimeError, match="采集打包覆盖失败"):
        audit.audit(tmp_path, tmp_path / "unused.pyz")
    report = json.loads((tmp_path / "RUNTIME-CONTENTS.json").read_text(encoding="utf-8"))
    assert report["scope"] == ["Runtime/_internal", "Python PYZ modules", "frontend printing markers"]
    assert report["not_audited"] == ["frontend transitive browser capabilities beyond explicit printing markers"]
    assert report["printing_payload_present"] is False
    assert report["frontend_printing_markers"] == []
    assert report["printing_modules"] == []


@pytest.mark.parametrize("marker", ["@pdfme/ui", "clawpdf", "openPrintTemplateEditor", "/v1/print/templates"])
def test_runtime_audit_rejects_embedded_frontend_printing_code(tmp_path, monkeypatch, marker):
    from types import SimpleNamespace

    audit = load_audit_module()
    (tmp_path / "Runtime" / "_internal").mkdir(parents=True)
    (tmp_path / "Runtime" / "jev-runtime.exe").touch()
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "index.js").write_text(marker, encoding="utf-8")
    monkeypatch.setattr(audit, "ZlibArchiveReader", lambda path: SimpleNamespace(toc={}))
    with pytest.raises(RuntimeError, match="内置打印模板"):
        audit.audit(tmp_path, tmp_path / "unused.pyz")


@pytest.mark.parametrize("payload", ["printing-runtime/RUNTIME.json", "node.exe",
                                    "agent/WebPrint.Agent.Api.exe", "agent/System.Windows.Forms.dll"])
def test_runtime_audit_rejects_printing_payloads(tmp_path, payload):
    target = tmp_path / payload
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"removed printing payload")
    with pytest.raises(RuntimeError, match="已撤回"):
        load_audit_module().audit(tmp_path, tmp_path / "unused.pyz")


def test_runtime_audit_rejects_printing_python_modules():
    audit = load_audit_module()
    assert audit.forbidden_modules(["jev_workspace.app", "jev_workspace.printing_runtime",
                                    "jev_workspace.printing_api", "jev_workspace.printing_windows"]) == [
        "jev_workspace.printing_api", "jev_workspace.printing_runtime", "jev_workspace.printing_windows"]
