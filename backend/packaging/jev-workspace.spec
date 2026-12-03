# Headless onedir package. Printing is supplied by a separately installed and
# maintained program; never collect its runtime into the JEV bundle.
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules, collect_data_files, copy_metadata

root = Path(SPECPATH).parent
datas, binaries, hiddenimports = collect_all("rapidocr_onnxruntime")
datas += collect_data_files("jev_workspace.core.idcard", includes=["data/*.json", "data/*.txt"])
datas += collect_data_files("jev_workspace.core.vision", includes=["models/*.onnx", "models/*.txt"])
sql_datas, sql_binaries, sql_imports = collect_all("pymssql")
datas += sql_datas
binaries += sql_binaries
hiddenimports += sql_imports + collect_submodules("uvicorn")
datas += copy_metadata("PyMySQL")  # Include distribution version and license in the delivered runtime.
hiddenimports += collect_submodules("pymysql")
# SQLGlot loads native dialect/parser/generator modules lazily.
hiddenimports += collect_submodules("sqlglot")
hiddenimports += ["onnxruntime", "python_multipart"] + collect_submodules("jev_workspace.gateway") + collect_submodules("jev_workspace.releases")
# Password/JWT libraries use optional hash backends; collect their native bindings explicitly.
for package in ("jwt", "pwdlib", "argon2", "_argon2_cffi_bindings"):
    auth_data, auth_bins, auth_imports = collect_all(package)
    datas += auth_data
    binaries += auth_bins
    hiddenimports += auth_imports
a = Analysis([str(root / "packaging/entry.py")],
    pathex=[str(root / "src")], binaries=binaries, datas=datas,
    hiddenimports=hiddenimports, hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=["jev_workspace.core.services.attendance", "pytest", "ruff", "tkinter", "_tkinter", "customtkinter", "pystray", "PyQt5", "PyQt6", "PySide2", "PySide6", "PIL.ImageTk",
              "jev_workspace.printing_api", "jev_workspace.printing_runtime", "jev_workspace.printing_windows", "jev_idcard"],
    noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="jev-runtime",
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False, console=True,
    version=str(root / "packaging/jev-version.txt"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="jev-runtime")
