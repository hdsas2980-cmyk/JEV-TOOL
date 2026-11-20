from pathlib import Path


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
