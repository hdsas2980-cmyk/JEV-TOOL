"""Build-time Python dependency evidence; rejects legacy desktop GUI payloads."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PyInstaller.loader.pyimod01_archive import ZlibArchiveReader

GUI_PACKAGES = (
    "tkinter",
    "_tkinter",
    "customtkinter",
    "pystray",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
)

def is_forbidden_module(module: str) -> bool:
    if module.startswith(("jev_workspace.printing_", "pdfme")):
        return True
    if module == "jev_idcard" or module.startswith("jev_idcard."):
        return True
    if module == "jev_workspace.core.app" or module.startswith("jev_workspace.core.app."):
        return True
    return any(module == package or module.startswith(package + ".") for package in GUI_PACKAGES)


def forbidden_modules(modules) -> list[str]:
    return sorted(module for module in modules if is_forbidden_module(module))


def audit(bundle: Path, pyz: Path):
    # A removed service must not silently return through an old staging copy.
    print_files = [str(p.relative_to(bundle)) for p in bundle.rglob("*")
                   if p.is_file() and (p.name.lower() == "node.exe"
                   or "webprint.agent" in p.name.lower()
                   or ("system.windows.forms" in p.name.lower() and p.relative_to(bundle).parts[0] != "GUI"))]
    if (bundle / "printing-runtime").exists() or print_files:
        raise RuntimeError("发布包仍包含已撤回的打印引擎或Agent，停止交付。")
    frontend_files = [p for p in (bundle / "frontend").rglob("*") if p.is_file()]
    frontend_printing_markers = []
    for path in frontend_files:
        if path.suffix.lower() not in {".js", ".css", ".html", ".json"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        if any(marker in text for marker in ("@pdfme/", "clawpdf", "openprinttemplateeditor", "/v1/print/templates")):
            frontend_printing_markers.append(str(path.relative_to(bundle)))
    if frontend_printing_markers:
        raise RuntimeError("发布前端仍包含JEV内置打印模板或pdfme代码，停止交付。")
    runtime_root = bundle / "Runtime"
    internal = runtime_root / "_internal"
    if not (runtime_root / "jev-runtime.exe").is_file() or not internal.is_dir():
        raise RuntimeError("发布包缺少内部Python运行时；根目录不得保留第二个用户可执行入口。")
    files = [p for p in internal.rglob("*") if p.is_file()]
    components = {}
    for path in files:
        name = path.relative_to(internal).parts[0]
        components[name] = components.get(name, 0) + path.stat().st_size
    modules = ZlibArchiveReader(str(pyz)).toc
    if any(name == "jev_workspace.core.services.attendance" or name.startswith("jev_workspace.core.services.attendance.") for name in modules):
        raise RuntimeError("发布包仍包含已退役考勤执行器，停止交付。")
    required = {"jev_workspace.gateway." + name for name in ("api", "host", "models", "service", "storage", "sql", "database")}
    collection_required = {"jev_workspace.collection." + name for name in ("api", "service", "ownership", "legacy", "database_reader", "database_job", "mqtt_retirement", "record_store", "checkpoints", "credentials")}
    retired = {"jev_workspace.collection.mqtt", "jev_workspace.collection.mqtt_preview", "jev_workspace.collection.broker"}
    if retired & set(modules) or any(name == "paho" or name.startswith("paho.") for name in modules):
        raise RuntimeError("发布包仍包含已退役MQTT执行器或驱动，停止交付。")
    collection_missing = sorted(collection_required - set(modules))
    if collection_missing:
        raise RuntimeError(f"采集打包覆盖失败：缺失模块={collection_missing}")
    missing = sorted(required - set(modules))
    drivers = [str(p.relative_to(bundle)) for p in files if p.suffix.lower() == ".pyd" and "pymssql" in str(p).lower()]
    chunks = {name: [str(p.relative_to(bundle)) for p in frontend_files if p.match(name + "-*.js")]
              for name in ("workspace", "sql-editor", "sql-format")}
    if missing or not drivers or any(not values for values in chunks.values()):
        raise RuntimeError(f"网关打包覆盖失败：缺失模块={missing}，驱动数={len(drivers)}，资源={chunks}")
    matches = forbidden_modules(modules)
    file_matches = [str(p.relative_to(bundle)) for p in files
                    if any(key in str(p.relative_to(bundle)).lower() for key in ("tkinter", "tcl8", "tk8", "pyside", "pyqt", "customtkinter", "pystray"))]
    if matches or file_matches:
        raise RuntimeError("发布包仍包含旧GUI依赖，停止交付。")
    report = {"purpose": "后端Python/OCR/数据库运行依赖，不是旧GUI或打印程序", "files": len(files),
              "scope": ["Runtime/_internal", "Python PYZ modules", "frontend printing markers"],
              "not_audited": ["frontend transitive browser capabilities beyond explicit printing markers"],
              "collection": {"modules": sorted(collection_required), "missing": collection_missing},
              "gateway": {"modules": sorted(required), "sqlserver_driver": drivers, "lazy_chunks": chunks},
              "printing_payload_present": False,
              "frontend_printing_markers": frontend_printing_markers,
              "printing_modules": [m for m in modules if m.startswith("jev_workspace.printing_")],
              "total_bytes": sum(components.values()), "gui_modules": matches, "gui_files": file_matches,
              "components": [{"name": name, "bytes": size} for name, size in sorted(components.items(), key=lambda row: -row[1])]}
    (bundle / "RUNTIME-CONTENTS.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Python依赖审计通过：未发现旧GUI模块；已确认无打印引擎/Agent。OpenCV自身的UI能力不在此审计范围。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--pyz", type=Path, required=True)
    args = parser.parse_args()
    audit(args.bundle, args.pyz)
