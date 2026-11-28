import subprocess
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "build-windows.ps1"


def run_builder(*arguments):
    return subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(SCRIPT), "-SourceDatabase", "missing.db", *arguments],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        check=False,
    )


def test_required_signature_fails_before_expensive_build_without_certificate():
    result = run_builder("-RequireSignature")

    assert result.returncode != 0
    assert "未提供-CodeSigningThumbprint" in result.stdout + result.stderr
    assert "前端" not in result.stdout + result.stderr


def test_required_signature_requires_timestamp_before_expensive_build():
    result = run_builder("-RequireSignature", "-CodeSigningThumbprint", "00" * 20)

    assert result.returncode != 0
    assert "必须提供-TimestampUrl" in result.stdout + result.stderr
    assert "前端" not in result.stdout + result.stderr


def test_timestamp_without_certificate_is_rejected_before_expensive_build():
    result = run_builder("-TimestampUrl", "https://timestamp.example.invalid")

    assert result.returncode != 0
    assert "必须同时提供-CodeSigningThumbprint" in result.stdout + result.stderr
    assert "前端" not in result.stdout + result.stderr


def test_release_signing_covers_all_executable_delivery_controls():
    script = SCRIPT.read_text(encoding="utf-8-sig")

    for target in (r"Runtime\jev-runtime.exe", "Jev.Launcher.exe", "Set-JevProductionAcl.ps1"):
        assert f'"{target}"' in script
    assert '"jev-workspace.exe"' not in script
    assert '"JEV-Service.ps1"' not in script
    assert "Get-AuthenticodeSignature" in script
    assert "TimeStamperCertificate" in script
