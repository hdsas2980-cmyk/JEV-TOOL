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
                   or "system.windows.forms" in p.name.lower())]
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
    files = [p for p in (bundle / "_internal").rglob("*") if p.is_file()]
    components = {}
    for path in files:
        name = path.relative_to(bundle / "_internal").parts[0]
        components[name] = components.get(name, 0) + path.stat().st_size
    modules = ZlibArchiveReader(str(pyz)).toc
    matches = forbidden_modules(modules)
    file_matches = [str(p.relative_to(bundle)) for p in files
                    if any(key in str(p.relative_to(bundle)).lower() for key in ("tkinter", "tcl8", "tk8", "pyside", "pyqt", "customtkinter", "pystray"))]
    if matches or file_matches:
        raise RuntimeError("发布包仍包含旧GUI依赖，停止交付。")
    report = {"purpose": "后端Python/OCR/数据库运行依赖，不是旧GUI或打印程序", "files": len(files),
              "scope": ["_internal", "Python PYZ modules", "frontend printing markers"],
              "not_audited": ["frontend transitive browser capabilities beyond explicit printing markers"],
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
