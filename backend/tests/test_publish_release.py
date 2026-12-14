"""Test orchestration with isolated packages and a stub Git/GitHub transport."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RID = "release-20261212-140119"
COMMIT = "1" * 40


@pytest.fixture
def workspace(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy(ROOT / "scripts/Publish-JevRelease.ps1", scripts)
    dist = tmp_path / "backend/dist"
    candidate = dist / "candidates" / RID
    prepared = candidate / ".installation/prepared.json"
    prepared.parent.mkdir(parents=True)
    prepared.write_text(json.dumps({"format": "jev-prepared-install-v1", "scope": "candidate", "release_id": RID}))
    identity = candidate / f"app/{RID}/payload/BUILD-IDENTITY.json"
    identity.parent.mkdir(parents=True)
    identity.write_text(json.dumps({"release_id": RID, "product_version": "0.3.99", "source": {"dirty": False, "git_head": COMMIT}}))
    (candidate / "Jev.Launcher.exe").write_bytes(b"bootstrap")
    (tmp_path / "notes.md").write_text("release notes")
    (scripts / "New-JevPortableRelease.ps1").write_text("""
param($Bundle,$OutputZip,$Version,$BootstrapExe)
Set-Content -LiteralPath $OutputZip -Value zip
""")
    (scripts / "New-JevOnlineRelease.ps1").write_text("""
param($PortableZip,$BootstrapExe,$OutputDirectory,$ReleaseId,$Version)
New-Item -ItemType Directory -Path $OutputDirectory | Out-Null
$names = @('Jev.Launcher.exe','jev-release-manifest.json','jev-release-manifest.json.sha256',"$ReleaseId-portable.zip","$ReleaseId-portable.zip.sha256")
$names += @('core','frontend','gui','runtime-core','runtime-database','runtime-vision') | ForEach-Object {"$ReleaseId-component-$_.zip"}
foreach ($name in $names) {Set-Content -LiteralPath (Join-Path $OutputDirectory $name) -Value asset}
""")
    return dist, scripts, identity


@pytest.mark.parametrize("case", ["whatif", "dirty", "mismatch", "upload-fails", "publish"])
def test_publish_only_retains_online_after_success(workspace, case):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if not shell:
        pytest.skip("PowerShell not available")
    dist, scripts, identity = workspace
    root = scripts.parent
    if case == "dirty":
        build = json.loads(identity.read_text())
        build["source"]["dirty"] = True
        identity.write_text(json.dumps(build))
    remote = "2" * 40 if case == "mismatch" else COMMIT
    whatif = "-WhatIf" if case == "whatif" else ""
    upload_code = 1 if case == "upload-fails" else 0
    runner = root / "run.ps1"
    runner.write_text(f"""
$ErrorActionPreference = 'Stop'
function git {{
    $global:LASTEXITCODE = 0
    if ($args -contains 'ls-remote') {{
        "{'3' * 40}`trefs/tags/v0.3.99"
        "{remote}`trefs/tags/v0.3.99^{{}}"
    }} else {{ '{COMMIT}' }}
}}
function gh {{
    if ($args.Count -ne 21 -or $args[0] -ne 'release' -or $args[1] -ne 'create' -or $args[2] -ne 'v0.3.99' -or $args -notcontains '--verify-tag' -or $args -notcontains 'JEV 0.3.99') {{ throw 'unexpected publication command' }}
    if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'backend/dist/{RID}-remote')) {{ throw 'published directory appeared before successful upload' }}
    Set-Content -LiteralPath (Join-Path $PSScriptRoot 'uploaded') -Value $args[2]
    $global:LASTEXITCODE = {upload_code}
}}
& (Join-Path $PSScriptRoot 'scripts/Publish-JevRelease.ps1') -ReleaseId {RID} -Version 0.3.99 -NotesFile (Join-Path $PSScriptRoot 'notes.md') {whatif}
""")
    result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", runner], capture_output=True, text=True, errors="replace", timeout=45)
    assert (result.returncode == 0) == (case in {"whatif", "publish"}), result.stdout + result.stderr
    assert (root / "uploaded").exists() == (case in {"publish", "upload-fails"}), result.stdout + result.stderr
    output = dist / f"{RID}-remote"
    assert output.exists() == (case == "publish")
    if case == "publish":
        assert len(list(output.iterdir())) == 11
    assert not list((dist / "staging").glob("*"))
    assert not list(dist.glob("*.zip"))
