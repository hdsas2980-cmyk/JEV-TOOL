from pathlib import Path


def test_ui_only_release_can_preserve_all_task_configuration():
    script = (Path(__file__).parents[1] / "build-windows.ps1").read_text(encoding="utf-8-sig")
    assert "[switch]$PreserveTaskConfiguration" in script
    assert "if ($PreserveTaskConfiguration -and $ActivateVerifiedYPTasks)" in script
    guarded = script.split("if (-not $PreserveTaskConfiguration) {", 1)[1].split('if ((Get-Content -LiteralPath $Config', 1)[0]
    for migration in ("backfill_nx_record_ids.py", "backfill_unit_conversion_contract.py", "backfill_material_category_contract.py", "backfill_single_unit_contract.py", "activate_new_data_testing.py"):
        assert migration in guarded
        assert script.count(migration) == 1
    assert "task_configuration_preserved=[bool]$PreserveTaskConfiguration" in script


def test_release_builder_removes_runtime_only_artifacts():
    script = (Path(__file__).parents[1] / "build-windows.ps1").read_text(encoding="utf-8-sig")
    for marker in (
        ".logs",
        ".jev-service.json",
        ".jev-service.lock",
        ".jev-control.lock",
        "jev.env.lock",
        "sqlite.db-wal",
        "sqlite.db-shm",
        "attendance.sqlite3-wal",
        "attendance.sqlite3-shm",
    ):
        assert f'"{marker}"' in script
    assert "候选包仍含启动态文件" in script


def test_release_builder_excludes_docs_and_extra_markdown():
    script = (Path(__file__).parents[1] / "build-windows.ps1").read_text(encoding="utf-8-sig")
    spec = (Path(__file__).parents[1] / "packaging" / "jev-workspace.spec").read_text(encoding="utf-8-sig")

    assert '$_.Name -ieq "docs"' in script
    assert "候选包不应包含docs目录" in script
    assert '$AllowedReadme = Join-Path $Bundle "README.md"' in script
    assert '-Filter "*.md"' in script
    assert "IsThirdPartyLicense" in script
    assert "候选包仅允许根目录README.md和第三方许可Markdown" in script
    assert '$Docs = Join-Path $Bundle "docs"' not in script
    assert 'Join-Path $Project "docs\\' not in script
    assert 'data/*.md' not in spec
    assert 'models/*.md' not in spec
