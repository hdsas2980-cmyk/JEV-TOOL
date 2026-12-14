"""Run packaging tools against tiny isolated fixtures, never the real dist/service."""
import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(os.name != "nt" or not PWSH, reason="Windows PowerShell tooling")
RELEASE = "release-20261130-092521"
OLD = "release-20261128-183410"
REMOTE = "ownership-final-online-v035"


def run(script, *args):
    return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script), *map(str, args)],
                          text=True, encoding="utf-8", errors="replace", capture_output=True, timeout=90, check=False)


def ok(result):
    assert result.returncode == 0, result.stdout + result.stderr
    return result


def write(path, content="fixture"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def snapshot(path):
    return {p.relative_to(path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in path.rglob("*") if p.is_file()}


@pytest.fixture
def layout(tmp_path):
    dist = tmp_path / "dist"
    plan = tmp_path / "audit" / "plan.json"
    write(dist / RELEASE / "jev-workspace/BUILD-IDENTITY.json", json.dumps({"release_id": RELEASE}))
    write(dist / RELEASE / "jev-workspace/sqlite.db", "current-data")
    write(dist / OLD / "jev-workspace/sqlite.db", "old-data")
    write(dist / OLD / "jev-workspace/jev.env", "keep-private-config")
    (dist / OLD / "empty").mkdir()
    write(dist / REMOTE / "jev-release-manifest.json", json.dumps({"release_id": RELEASE, "version": "0.3.5"}))
    write(dist / "run.log")
    write(dist / "audit.json", "{}")
    write(dist / "ownership-final-modern-20261130/sqlite.db", "fixture-data")
    write(dist / "online-v0.3.4-release-20261128-183410/package.zip")
    write(dist / "remote-smoke-v0.3.4-20261128/jev.env")
    args = ["-DistPath", dist, "-ReleaseId", RELEASE, "-Version", "v0.3.5", "-RemoteDirectory", REMOTE, "-PlanFile", plan]
    return dist, plan, args


def organize(args, *extra):
    return run(ROOT / "scripts/Organize-JevDist.ps1", *args, *extra)


def test_dry_run_then_apply_preserves_data_and_current_bundle(layout):
    dist, plan, args = layout
    before = snapshot(dist)
    ok(organize(args))
    assert snapshot(dist) == before
    data = json.loads(plan.read_text(encoding="utf-8-sig"))
    assert len(data["moves"]) == 7
    ok(organize(args, "-Apply"))
    expected = {}
    for name, digest in before.items():
        mapped = name
        for move in data["moves"]:
            if name == move["source"] or name.startswith(move["source"] + "/"):
                mapped = move["destination"] + name[len(move["source"]):]
                break
        expected[mapped] = digest
    assert snapshot(dist) == expected
    assert (dist / "candidates" / OLD / "empty").is_dir()
    assert not list(dist.glob("*.log"))
    assert (dist / (RELEASE + "-remote") / "jev-release-manifest.json").is_file()
    summary = json.loads(Path(str(plan) + ".applied.json").read_text(encoding="utf-8-sig"))
    assert summary["deleted"] == 0
    assert summary["content_hashes_verified"]
    assert organize(args, "-Apply").returncode != 0


@pytest.mark.parametrize("change", ["source", "frozen", "destination", "outside", "plan_identity"])
def test_apply_fails_before_any_move_if_plan_is_stale_or_unsafe(layout, tmp_path, change):
    dist, plan, args = layout
    ok(organize(args))
    if change == "source":
        write(dist / OLD / "jev-workspace/sqlite.db", "new-data")
    elif change == "frozen":
        write(dist / RELEASE / "jev-workspace/sqlite.db", "new-data")
    elif change == "destination":
        write(dist / "candidates" / OLD / "existing.txt")
    else:
        data = json.loads(plan.read_text(encoding="utf-8-sig"))
        if change == "outside":
            data["moves"][0]["destination"] = "../outside"
        else:
            data["version"] = "v9.9.9"
        plan.write_text(json.dumps(data), encoding="utf-8")
    before = snapshot(dist)
    assert organize(args, "-Apply").returncode != 0
    assert snapshot(dist) == before
    assert not Path(str(plan) + ".applied.json").exists()


@pytest.mark.parametrize("problem", ["unknown", "manifest", "frozen", "plan_inside_dist", "existing_plan"])
def test_dry_run_rejects_unsafe_or_ambiguous_layout(layout, problem):
    dist, plan, args = layout
    if problem == "unknown":
        write(dist / "unclassified/new.txt")
    elif problem == "manifest":
        write(dist / REMOTE / "jev-release-manifest.json", json.dumps({"release_id": OLD, "version": "0.3.5"}))
    elif problem == "frozen":
        write(dist / RELEASE / "jev-workspace/BUILD-IDENTITY.json", json.dumps({"release_id": OLD}))
    elif problem == "plan_inside_dist":
        args[-1] = dist / "plan.json"
    else:
        write(plan)
    before = snapshot(dist)
    assert organize(args).returncode != 0
    assert snapshot(dist) == before


def test_dry_run_rejects_junction(layout, tmp_path):
    dist, plan, args = layout
    target = tmp_path / "external"
    target.mkdir()
    junction = dist / OLD / "linked"
    command = f"New-Item -ItemType Junction -Path '{junction}' -Target '{target}' | Out-Null"
    made = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", command], capture_output=True, check=False)
    assert made.returncode == 0
    try:
        result = organize(args)
        assert result.returncode != 0
        assert "Reparse" in result.stderr
        assert not plan.exists()
    finally:
        junction.rmdir()  # remove only the temporary junction, never its target


@pytest.fixture
def online(tmp_path):
    # Keep all package outputs in the fixture, never the repository.
    script = tmp_path / "scripts/New-JevOnlineRelease.ps1"
    script.parent.mkdir()
    shutil.copyfile(ROOT / "scripts/New-JevOnlineRelease.ps1", script)
    portable = tmp_path / "input.zip"
    with zipfile.ZipFile(portable, "w") as archive:
        archive.writestr("jev-workspace/BUILD-IDENTITY.json", json.dumps({"release_id": RELEASE}))
        for path in ["Jev.Launcher.exe", "frontend/index.html", "Runtime/jev-runtime.exe", "Runtime/_internal/pymysql/__init__.py", "Runtime/_internal/numpy/core.pyd"]:
            archive.writestr("jev-workspace/" + path, "test-only")
    bootstrap = tmp_path / "bootstrap.exe"
    bootstrap.write_bytes(b"test-only")
    output = tmp_path / "backend/dist" / (RELEASE + "-remote")
    args = ["-PortableZip", portable, "-BootstrapExe", bootstrap, "-ReleaseId", RELEASE, "-Version", "0.3.5", "-OutputDirectory", output]
    return script, output, args


def test_online_rejects_full_desktop_binary_as_bootstrap(online):
    script, output, args = online
    bootstrap = Path(args[3])
    bootstrap.write_bytes(b"\0" * (15 * 1024 * 1024 + 1))
    result = run(script, *args)
    assert result.returncode != 0
    assert "15 MiB" in result.stderr
    assert not output.exists()


def test_online_requires_explicit_output(online):
    script, output, args = online
    result = run(script, *args[:-2])
    assert result.returncode != 0
    assert "OutputDirectory" in result.stderr
    assert not output.exists()

def test_online_naming_components_and_manifest(online):
    script, output, args = online
    ok(run(script, *args))
    assets = list(output.iterdir())
    assert len(assets) == 11
    manifest = json.loads((output / "jev-release-manifest.json").read_text(encoding="utf-8-sig"))
    assert manifest["full_package"]["name"] == RELEASE + "-portable.zip"
    assert manifest["release_id"] == RELEASE
    assert len(manifest["components"]) == 6
    for asset in [manifest["full_package"], manifest["bootstrap"], *manifest["components"]]:
        content = (output / asset["name"]).read_bytes()
        assert hashlib.sha256(content).hexdigest() == asset["sha256"]
        assert len(content) == asset["bytes"]
    before = snapshot(output)
    assert run(script, *args).returncode != 0
    assert snapshot(output) == before


@pytest.mark.parametrize("problem", ["tag", "output_name", "package_name", "build_identity", "missing_identity"])
def test_online_rejects_inconsistent_release_metadata_before_writing(online, tmp_path, problem):
    script, output, args = online
    extra = []
    if problem == "tag":
        extra = ["-Tag", "v0.3.4"]
    elif problem == "package_name":
        extra = ["-PackageBaseName", OLD]
    elif problem == "output_name":
        args = [*args[:-1], tmp_path / "online-wrong-name"]
    else:
        portable = Path(args[1])
        with zipfile.ZipFile(portable, "w") as archive:
            if problem == "build_identity":
                archive.writestr("jev-workspace/BUILD-IDENTITY.json", json.dumps({"release_id": OLD}))
            else:
                archive.writestr("jev-workspace/empty.txt", "test")
    assert run(script, *args, *extra).returncode != 0
    assert not output.exists()
    assert not (tmp_path / "online-wrong-name").exists()


def test_build_separates_candidates_and_build_evidence():
    script = (ROOT / "backend/build-windows.ps1").read_text(encoding="utf-8-sig")
    assert 'dist\\candidates\\release-$Stamp' in script
    assert 'dist\\evidence\\builds\\release-$Stamp' in script
    assert 'Start-Transcript' in script
    assert 'finally { Pop-Location; Stop-Transcript | Out-Null }' in script


def test_legacy_cleanup_refuses_classified_layout(tmp_path):
    script = tmp_path / "scripts/cleanup-release-workspace.ps1"
    script.parent.mkdir()
    shutil.copyfile(ROOT / "scripts/cleanup-release-workspace.ps1", script)
    protected = tmp_path / "backend/dist/candidates" / RELEASE / "jev.env"
    write(protected, "must-stay")
    result = run(script, "-Apply")
    assert result.returncode != 0
    assert "Classified dist layout" in result.stderr
    assert protected.read_text() == "must-stay"


@pytest.fixture
def registered_relocation(tmp_path):
    import importlib.util

    from jev_workspace.releases.store import ReleaseStore, atomic_json, digest
    spec = importlib.util.spec_from_file_location("repair_dist_refs", ROOT / "scripts/repair_dist_release_references.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    dist = tmp_path / "dist"
    old = dist / OLD / "jev-workspace"
    write(old / "Runtime/jev-runtime.exe", "fixture-runtime")
    write(old / "frontend/index.html", "fixture-frontend")
    write(old / "jev.env", "private")
    rows = [{"path": p.relative_to(old).as_posix(), "bytes": p.stat().st_size, "sha256": digest(p)}
            for p in old.rglob("*") if p.is_file()]
    atomic_json(old / "SHA256SUMS.json", rows)
    store = ReleaseStore(tmp_path / "release-store")
    with store.lock():
        store.register(old, OLD)
    before = (store.release_root / OLD / "manifest.json").read_bytes()
    inventory = [{"path": "jev-workspace/" + r["path"], "kind": "file", **{k: r[k] for k in ("bytes", "sha256")}} for r in rows]
    new = dist / "candidates" / OLD
    new.parent.mkdir()
    (dist / OLD).rename(new)
    plan = tmp_path / "plan.json"
    atomic_json(plan, {"format": "jev-dist-relocation-v1", "dist": str(dist), "release_id": RELEASE,
                      "moves": [{"source": OLD, "destination": "candidates/" + OLD, "inventory": inventory}]})
    atomic_json(Path(str(plan) + ".applied.json"), {"dist": str(dist), "release_id": RELEASE,
                                                  "applied": True, "content_hashes_verified": True})
    return module, store, plan, before, new / "jev-workspace"


def test_source_reference_repair_preserves_payload_and_revalidates_metadata(registered_relocation):
    module, store, plan, before, new = registered_relocation
    tree = snapshot(store.root)
    preview = module.repair(plan)
    assert preview["changed"] == 1 and not preview["applied"]
    assert snapshot(store.root) == tree
    assert module.repair(plan, apply=True)["changed"] == 1
    original = json.loads(before)
    current = store.manifest(OLD)
    assert current["source_bundle"] == str(new)
    assert current["content_hash"] == original["content_hash"]
    assert current["files"] == original["files"]
    for key in original:
        if key not in {"source_bundle", "metadata_hash"}:
            assert current[key] == original[key]
    assert (plan.parent / "source-reference-backups" / (OLD + ".json")).read_bytes() == before
    assert store.verify(OLD)["verified"]
    assert store.compact(OLD, apply=False, live_images=set())["files_to_link"] == 2
    assert (new / "jev.env").read_text() == "private"
    # Idempotent inspection: already repaired metadata needs no writes.
    assert module.repair(plan, apply=True)["changed"] == 0


@pytest.mark.parametrize("problem", ["drift", "mapping", "incomplete", "backup_exists"])
def test_source_reference_repair_refuses_unsafe_write(registered_relocation, problem):
    from jev_workspace.releases.store import ReleaseError
    module, store, plan, before, new = registered_relocation
    if problem == "drift":
        write(new / "Runtime/jev-runtime.exe", "drift")
    elif problem == "mapping":
        value = json.loads(plan.read_text())
        value["moves"][0]["destination"] = "candidates/../../outside"
        plan.write_text(json.dumps(value))
    elif problem == "incomplete":
        marker = Path(str(plan) + ".applied.json")
        value = json.loads(marker.read_text())
        value["applied"] = False
        marker.write_text(json.dumps(value))
    else:
        (plan.parent / "source-reference-backups").mkdir()
    with pytest.raises(ReleaseError):
        module.repair(plan, apply=True)
    assert (store.release_root / OLD / "manifest.json").read_bytes() == before


def test_online_electron_files_stay_in_gui_component_and_require_new_bootstrap(online):
    script, output, args = online
    portable = Path(args[1])
    extra = ["resources/app.asar", "locales/zh-CN.pak", "chrome_100_percent.pak", "libEGL.dll", "JEV-DESKTOP.json", "Jev.Launcher.exe"]
    contract = {"format":"jev-desktop-v1", "ui":"electron", "host_protocol":1,
                "runtime_lifecycle":"owned-runtime", "minimum_bootstrap_version":"0.3.0", "files":extra}
    with zipfile.ZipFile(portable, "a") as archive:
        for path in extra:
            if path == "Jev.Launcher.exe":
                continue
            archive.writestr("jev-workspace/" + path, json.dumps(contract) if path == "JEV-DESKTOP.json" else "synthetic-electron")
    ok(run(script, *args))
    manifest=json.loads((output/"jev-release-manifest.json").read_text(encoding="utf-8-sig"))
    assert manifest["minimum_bootstrap_version"] == "0.3.0"
    gui=next(asset for asset in manifest["components"] if asset["component"] == "gui")
    with zipfile.ZipFile(output/gui["name"]) as archive:
        assert all("jev-workspace/"+path in archive.namelist() for path in extra)
    core=next(asset for asset in manifest["components"] if asset["component"] == "core")
    with zipfile.ZipFile(output/core["name"]) as archive:
        assert not any("jev-workspace/"+path in archive.namelist() for path in extra)


def test_portable_template_has_no_retired_attendance_or_gui_collection_config(tmp_path):
    bundle = tmp_path / "bundle"
    for name in ("Runtime/jev-runtime.exe", "Jev.Launcher.exe", "frontend/index.html", "BUILD-IDENTITY.json"):
        write(bundle / name, json.dumps({"release_id": RELEASE, "product_version": "0.3.7", "managed_protocol": 1, "data_contract": 1, "capabilities": ["configuration_seed_v1"]}) if name.endswith(".json") else "fixture")
    write(bundle / "jev.env", "JEV_DINGTALK_APP_SECRET=do-not-distribute")
    import sqlite3
    with sqlite3.connect(bundle / "sqlite.db") as db:
        db.execute("CREATE TABLE kingdee_settings(name TEXT PRIMARY KEY,value_json TEXT)")
        db.execute("INSERT INTO kingdee_settings VALUES (?,?)", ("source:s1", json.dumps({"id": "s1", "password_encrypted": "private-history"})))
    bootstrap = tmp_path / "bootstrap.exe"
    write(bootstrap, "bootstrap fixture")
    root = "jev-workspace/"
    payload = root + f"app/{RELEASE}/payload/"
    target = tmp_path / (RELEASE + "-portable.zip")
    ok(run(ROOT / "scripts/New-JevPortableRelease.ps1", "-Bundle", bundle, "-OutputZip", target, "-Version", "0.3.7", "-BootstrapExe", bootstrap))
    with zipfile.ZipFile(target) as archive:
        assert archive.read(root + "Jev.Launcher.exe") == b"bootstrap fixture"
        assert archive.read(payload + "Jev.Launcher.exe") == b"fixture"
        assert root + ".installation/prepared.json" in archive.namelist()
        assert root + "bootstrap-state.json" not in archive.namelist()
        assert payload + "sqlite.db" not in archive.namelist()
        assert root + "data/cache.db" not in archive.namelist()
        config = archive.read(root + "data/jev.env").decode("utf-8-sig")
        assert "JEV_JWT_TTL_SECONDS=28800" in config
        assert not any(key in config for key in ("JEV_ATTENDANCE_", "JEV_DINGTALK_", "JEV_COLLECTION_", "do-not-distribute"))
        assert root + "data/sqlite.db" in archive.namelist()
        assert payload + "initial-data/sqlite.db" in archive.namelist()
        assert b"private-history" not in archive.read(root + "data/sqlite.db")
        import tempfile
        from contextlib import closing
        with tempfile.TemporaryDirectory() as extracted:
            archive.extract(root + "data/sqlite.db", extracted)
            archive.extract(payload + "initial-data/sqlite.db", extracted)
            with closing(sqlite3.connect(Path(extracted) / (root + "data/sqlite.db"))) as first, closing(sqlite3.connect(Path(extracted) / (payload + "initial-data/sqlite.db"))) as seed:
                assert list(first.iterdump()) == list(seed.iterdump())
