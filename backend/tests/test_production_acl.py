from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows ACL")


def test_production_acl_removes_inherited_authenticated_user_write(tmp_path):
    backend = Path(__file__).parents[1]
    script = backend / "packaging" / "control" / "Set-JevProductionAcl.ps1"
    (tmp_path / "Runtime").mkdir()
    (tmp_path / "Runtime" / "jev-runtime.exe").write_bytes(b"test")
    (tmp_path / "jev.env").write_text("JEV_DEPLOYMENT_PROFILE=production\n", encoding="utf-8")
    (tmp_path / "sqlite.db").write_bytes(b"")
    account = os.environ.get("USERDOMAIN", ".") + "\\" + os.environ["USERNAME"]
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
         "-Root", str(tmp_path), "-ServiceAccount", account, "-Force"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    audit = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
         "-Root", str(tmp_path), "-ServiceAccount", account, "-AuditOnly"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    assert audit.returncode == 0, audit.stdout + audit.stderr
    assert "ACL audit passed" in audit.stdout
