"""Exercise online packaging against isolated legacy and managed ZIP fixtures."""

import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/New-JevOnlineRelease.ps1"
SHELLS = [name for name in ("pwsh", "powershell") if shutil.which(name)]
RELEASE = "release-20261212-120000"
OTHER_RELEASE = "release-20261211-120000"
VERSION = "0.3.13"
LEGACY = "jev-workspace/"
MANAGED = f"{LEGACY}app/{RELEASE}/payload/"
DESKTOP_FILES = ["Jev.Launcher.exe", "JEV-DESKTOP.json", "resources/app.asar", "chrome_100_percent.pak"]
COMPONENTS = {
    "core": {
        "BUILD-IDENTITY.json", "SHA256SUMS.json", "PUBLIC-DATABASE.json",
        "initial-data/sqlite.db", "initial-data/manifest.json",
    },
    "frontend": {"frontend/index.html"},
    "gui": set(DESKTOP_FILES),
    "runtime-core": {"Runtime/jev-runtime.exe"},
    "runtime-database": {"Runtime/_internal/pymysql/__init__.py"},
    "runtime-vision": {"Runtime/_internal/numpy/core.pyd"},
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return json.dumps(value).encode("utf-8")


def payload(managed):
    files = {
        "BUILD-IDENTITY.json": json_bytes({"release_id": RELEASE, "launcher_layout": "electron-owned-runtime-v1"}),
        "JEV-DESKTOP.json": json_bytes({
            "format": "jev-desktop-v1", "host_protocol": 1, "runtime_lifecycle": "owned-runtime", "files": DESKTOP_FILES,
        }),
        "Jev.Launcher.exe": b"payload desktop launcher",
        "resources/app.asar": b"payload desktop resources",
        "chrome_100_percent.pak": b"payload inventoried desktop file",
        "PUBLIC-DATABASE.json": b"{}",
        "initial-data/sqlite.db": b"sanitized seed fixture",
        "initial-data/manifest.json": b"seed metadata fixture",
        "frontend/index.html": b"<html>fixture</html>",
        "Runtime/jev-runtime.exe": b"fixture runtime",
        "Runtime/_internal/pymysql/__init__.py": b"# fixture driver",
        "Runtime/_internal/numpy/core.pyd": b"fixture vision",
    }
    if not managed:
        # Historic portable releases also checked in a sanitized root copy.
        files["sqlite.db"] = files["initial-data/sqlite.db"]
        files["jev.env"] = b"JEV_CONFIG_VERSION=1\n"
    files["SHA256SUMS.json"] = json_bytes([
        {"path": name, "bytes": len(content), "sha256": sha256(content)} for name, content in files.items()
    ])
    return files


def wrapper():
    return {
        LEGACY + "Jev.Launcher.exe": b"outer portable launcher, not the desktop",
        LEGACY + ".installation/install.json": b"installation-specific metadata",
        LEGACY + "data/sqlite.db": b"live database, never a component",
        LEGACY + "data/sqlite.db-wal": b"live database journal",
        LEGACY + "data/jev.env": b"live configuration, never a component",
        LEGACY + "JEV-DESKTOP.json": b"not a lifecycle contract",
        LEGACY + "BUILD-IDENTITY.json": json_bytes({"release_id": OTHER_RELEASE}),
        f"{LEGACY}app/{OTHER_RELEASE}/payload/old.dll": b"different release",
        MANAGED.rstrip("/") + "-backup/old.dll": b"near-match prefix, not payload",
    }


@pytest.fixture(params=SHELLS or [None])
def run_packaging(tmp_path, request):
    shell = request.param
    if not shell:
        pytest.skip("PowerShell not installed")
    output = tmp_path / f"{RELEASE}-remote"
    portable = tmp_path / "input.zip"
    bootstrap = tmp_path / "bootstrap.exe"
    bootstrap.write_bytes(b"online downloader, supplied separately")

    env = os.environ.copy()
    # PowerShell 7 can pass its module paths to a Windows PowerShell child;
    # let 5.1 load its own built-in modules instead.
    if shell == "powershell":
        env["PSModulePath"] = ""

    def run(entries):
        with zipfile.ZipFile(portable, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.comment = b"retain the entire full ZIP verbatim"
            for path, content in entries.items():
                archive.writestr(path, content)
        result = subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
             "-PortableZip", str(portable), "-BootstrapExe", str(bootstrap), "-OutputDirectory", str(output),
             "-ReleaseId", RELEASE, "-Version", VERSION],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=90, env=env,
        )
        return result, output, portable, bootstrap

    return run


@pytest.mark.parametrize("managed", [False, True], ids=["legacy", "managed"])
def test_online_keeps_full_zip_and_transports_only_payload(run_packaging, managed):
    source = payload(managed)
    prefix = MANAGED if managed else LEGACY
    entries = {"outside-workspace.txt": b"not part of either payload"}
    if managed:
        entries.update(wrapper())
    entries.update({prefix + path: content for path, content in source.items()})
    entries[prefix + "initial-data/"] = b""

    result, output, portable, bootstrap = run_packaging(entries)
    assert result.returncode == 0, result.stdout + result.stderr
    manifest_path = output / "jev-release-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    assert manifest["format"] == "jev-online-channel-v1"
    assert (manifest["release_id"], manifest["version"]) == (RELEASE, VERSION)
    assert manifest["installation_layout"] == 2
    assert manifest["minimum_bootstrap_version"] == "0.3.0"

    full_name = f"{RELEASE}-portable.zip"
    full_zip = output / full_name
    assert manifest["full_package"]["name"] == full_name
    assert full_zip.read_bytes() == portable.read_bytes()
    assert manifest["bootstrap"]["name"] == "Jev.Launcher.exe"
    assert (output / "Jev.Launcher.exe").read_bytes() == bootstrap.read_bytes()
    for path in (full_zip, manifest_path):
        assert path.with_name(path.name + ".sha256").read_text().strip() == f"{sha256(path.read_bytes())}  {path.name}"
    for asset in (manifest["bootstrap"], manifest["full_package"], *manifest["components"]):
        data = (output / asset["name"]).read_bytes()
        assert (asset["bytes"], asset["sha256"]) == (len(data), sha256(data))
        assert asset["url"].endswith(f"/v{VERSION}/{asset['name']}")

    transported = {}
    assert [asset["component"] for asset in manifest["components"]] == list(COMPONENTS)
    for asset in manifest["components"]:
        component = asset["component"]
        assert asset["required"] is True
        assert asset["name"] == f"{RELEASE}-component-{component}.zip"
        expected = COMPONENTS[component]
        if component == "core" and not managed:
            expected = expected | {"sqlite.db", "jev.env"}
        with zipfile.ZipFile(output / asset["name"]) as archive:
            assert sorted(archive.namelist()) == sorted(LEGACY + name for name in expected)
            for name in expected:
                transported[name] = archive.read(LEGACY + name)
    assert transported == source
    # The reassembled legacy tree still satisfies every original payload hash.
    for row in json.loads(transported["SHA256SUMS.json"]):
        data = transported[row["path"]]
        assert (len(data), sha256(data)) == (row["bytes"], row["sha256"])


@pytest.mark.parametrize(("problem", "error"), [
    ("wrong_identity", "release_id does not match ReleaseId"),
    ("wrong_payload_directory", "refusing legacy fallback"),
    ("missing_lifecycle", "Electron bundle missing lifecycle contract"),
    ("wrapper_desktop_file", "Desktop component inventory invalid"),
    ("escaping_payload_entry", "Invalid portable payload ZIP entry"),
    ("case_alias", "Duplicate portable payload ZIP entry"),
])
def test_managed_validation_uses_only_selected_payload(run_packaging, problem, error):
    entries = wrapper()
    # A matching wrapper identity cannot rescue a broken managed payload.
    entries[LEGACY + "BUILD-IDENTITY.json"] = json_bytes({"release_id": RELEASE})
    entries.update({MANAGED + path: content for path, content in payload(managed=True).items()})
    if problem == "wrong_identity":
        entries[MANAGED + "BUILD-IDENTITY.json"] = json_bytes({"release_id": OTHER_RELEASE})
    elif problem == "wrong_payload_directory":
        entries = {path.replace(MANAGED, MANAGED.replace(RELEASE, OTHER_RELEASE)): data for path, data in entries.items()}
    elif problem == "missing_lifecycle":
        entries[LEGACY + "JEV-DESKTOP.json"] = entries.pop(MANAGED + "JEV-DESKTOP.json")
    elif problem == "wrapper_desktop_file":
        del entries[MANAGED + "Jev.Launcher.exe"]
    elif problem == "escaping_payload_entry":
        entries[MANAGED + "../../../data/leak.db"] = b"not a payload file"
    elif problem == "case_alias":
        entries[MANAGED + "build-identity.json"] = entries[MANAGED + "BUILD-IDENTITY.json"]
    result, output, *_ = run_packaging(entries)
    assert result.returncode != 0
    assert error in result.stderr
    assert not output.exists()
