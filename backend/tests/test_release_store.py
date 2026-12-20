"""Release isolation tests never discover or touch an actual JEV service/port."""
import json
import os
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest

from jev_workspace.releases.store import ReleaseError, ReleaseStore, atomic_json, digest, immutable, safe_relative
from jev_workspace.releases.controller import ReleaseController, clean_environment


def bundle(tmp_path, name="r1", *, managed=True, frontend="<h1>one</h1>", legacy=False):
    root = tmp_path / name / "jev-workspace"
    root.mkdir(parents=True)
    runtime_files = ({"jev-workspace.exe": b"fake-exe", "_internal/library.dll": b"shared-runtime"} if legacy else
                     {"Runtime/jev-runtime.exe": b"fake-exe", "Runtime/_internal/library.dll": b"shared-runtime"})
    for rel, content in {**runtime_files, "frontend/index.html": frontend.encode(),
                         "jev.env": b"secret_config"}.items():
        p = root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(content)
    with sqlite3.connect(root / "sqlite.db") as db:
        db.execute("PRAGMA user_version=1")
    if managed:
        atomic_json(root / "BUILD-IDENTITY.json", {"managed_protocol": 1, "data_contract": 1,
            "source": {"status": "test_fixture", "source_hash": "a"*64}, "verification": "synthetic_not_runtime"})
    atomic_json(root / "SHA256SUMS.json", [{"path": p.relative_to(root).as_posix(), "bytes": p.stat().st_size, "sha256": digest(p)}
        for p in root.rglob("*") if p.is_file()])
    return root


@pytest.fixture
def catalog(tmp_path):
    store = ReleaseStore(tmp_path / "store")
    b1 = bundle(tmp_path)
    store.register(b1, "r1")
    return store, b1


@pytest.mark.parametrize("path", ["../outside", "/absolute", "C:/outside", "frontend/../../outside", "frontend\\file.js", "frontend/ads:secret", "frontend/./a", "frontend/a.", "frontend/a "])
def test_reject_path_traversal_and_windows_ambiguity(path):
    with pytest.raises(ReleaseError):
        safe_relative(path)


@pytest.mark.parametrize("path", ["jev.env", "sqlite.db", "attendance.sqlite3", "gateway/gateway.sqlite3", "frontend/test.db", "_internal/test.env", ".jev-service.json"])
def test_mutable_state_is_never_shareable(path):
    assert not immutable(path)


def test_register_hardlinks_identical_content_but_never_data(catalog, tmp_path):
    store, b1 = catalog
    b2 = bundle(tmp_path, "r2", frontend="<h1>two</h1>")
    store.register(b2, "r2")
    assert os.path.samefile(store.payload("r1") / "Runtime/_internal/library.dll", store.payload("r2") / "Runtime/_internal/library.dll")
    assert not os.path.samefile(store.payload("r1") / "frontend/index.html", store.payload("r2") / "frontend/index.html")
    assert not (store.payload("r1") / "jev.env").exists()
    assert not (store.payload("r1") / "sqlite.db").exists()
    assert store.inventory()["storage"]["deduplicated_bytes"] > 0


def test_duplicate_release_never_overwrites(catalog):
    store, b1 = catalog
    with pytest.raises(ReleaseError, match="已存在"):
        store.register(b1, "r1")


def test_source_hash_mismatch_refuses_import(tmp_path):
    b = bundle(tmp_path)
    (b / "frontend/index.html").write_text("changed")
    with pytest.raises(ReleaseError, match="完整性"):
        ReleaseStore(tmp_path / "store").register(b, "r1")


def test_compaction_preserves_all_paths_and_writable_files(catalog):
    store, source = catalog
    before = {str(p.relative_to(source)): digest(p) for p in source.rglob("*") if p.is_file()}
    data_inode = (source / "sqlite.db").stat().st_ino
    preview = store.compact("r1", live_images=set())
    assert preview["files_to_link"] == 3 and preview["linked_files"] == 0
    result = store.compact("r1", apply=True, live_images=set())
    assert result["linked_files"] == 3
    assert before == {str(p.relative_to(source)): digest(p) for p in source.rglob("*") if p.is_file()}
    assert (source / "sqlite.db").stat().st_ino == data_inode
    assert os.path.samefile(source / "Runtime/jev-runtime.exe", store.payload("r1") / "Runtime/jev-runtime.exe")
    assert store.compact("r1", apply=True, live_images=set())["linked_files"] == 0


def test_running_source_cannot_be_compacted(catalog):
    store, source = catalog
    with pytest.raises(ReleaseError, match="运行"):
        store.compact("r1", apply=True, live_images={str((source / "Runtime/jev-runtime.exe").resolve()).casefold()})


def test_legacy_runtime_layout_remains_verifiable(tmp_path):
    store = ReleaseStore(tmp_path / "store")
    source = bundle(tmp_path, "legacy", legacy=True)
    store.register(source, "legacy")
    manifest = store.verify("legacy")
    assert manifest["release_id"] == "legacy"
    assert (store.payload("legacy") / "jev-workspace.exe").is_file()


def test_manifest_and_extra_file_drift_are_detected(catalog):
    store, _ = catalog
    (store.payload("r1") / "unexpected.dll").write_text("drift")
    with pytest.raises(ReleaseError, match="集合漂移"):
        store.verify("r1")


def test_changed_shared_object_invalidates_release(catalog):
    store, _ = catalog
    path = store.payload("r1") / "frontend/index.html"
    path.chmod(0o600); path.write_text("changed")
    with pytest.raises(ReleaseError, match="hash漂移"):
        store.verify("r1")


def test_catalog_lock_rejects_concurrent_mutation(catalog):
    store, _ = catalog
    with store.lock():
        with pytest.raises(ReleaseError, match="另一版本操作"):
            with store.lock():
                pass


def test_invalid_profile_id_cannot_escape(catalog):
    controller = ReleaseController(catalog[0].root)
    with pytest.raises(ReleaseError):
        controller.profile_dir("../production")


def test_create_profile_is_separate_safe_and_no_overwrite(catalog):
    controller = ReleaseController(catalog[0].root)
    p = controller.create_profile("candidate", "r1", 18884)
    controller.validate_config(p)
    assert p["test_only"] is False
    assert controller.data(p) != catalog[1]
    assert "secret_config" not in (controller.data(p) / "jev.env").read_text(encoding="utf-8")
    with pytest.raises(ReleaseError):
        controller.create_profile("candidate", "r1", 18885)
    production = controller.create_profile("production", "r1", 8766)
    assert production["test_only"] is False and production["port"] == 8766
    with pytest.raises(ReleaseError):
        controller.create_profile("duplicate-port", "r1", 18884)


def test_first_managed_profile_adopts_adjacent_databases_without_changing_sources(catalog):
    import sqlite3
    controller = ReleaseController(catalog[0].root)
    core = catalog[0].root.parent / "sqlite.db"
    cache = catalog[0].root.parent / "cache.db"
    with sqlite3.connect(core) as db:
        db.execute("create table preserved_connection(id text primary key)")
        db.execute("insert into preserved_connection values('source-1')")
    with sqlite3.connect(cache) as db:
        db.execute("create table preserved_cache(id text primary key)")
        db.execute("insert into preserved_cache values('record-1')")
    before = {path.name: digest(path) for path in (core, cache)}
    profile = controller.create_profile("production", "r1", 8766, adopt_adjacent_databases=True)
    with sqlite3.connect(controller.data(profile) / "sqlite.db") as db:
        assert db.execute("select id from preserved_connection").fetchone()[0] == "source-1"
    with sqlite3.connect(controller.data(profile) / "cache.db") as db:
        assert db.execute("select id from preserved_cache").fetchone()[0] == "record-1"
    assert before == {path.name: digest(path) for path in (core, cache)}


def test_legacy_archived_not_falsely_switchable(tmp_path):
    c = ReleaseController(tmp_path / "store")
    c.store.register(bundle(tmp_path, managed=False), "old")
    with pytest.raises(ReleaseError, match="历史版本"):
        c.create_profile("candidate", "old", 18884)


def test_env_drift_and_wrong_revisions_fail_closed(catalog):
    c = ReleaseController(catalog[0].root)
    p = c.create_profile("candidate", "r1", 18884)
    with pytest.raises(ReleaseError, match="过期"):
        c.start("candidate", 0)
    (c.data(p) / "jev.env").write_text("JEV_PORT=8766\n")
    with pytest.raises(ReleaseError, match="hash漂移"):
        c.start("candidate", 1)
    with pytest.raises(ReleaseError, match="安装合同"):
        c.validate_config(p, hash_check=False)


def test_identity_drift_refuses_other_root_or_frontend(catalog):
    c = ReleaseController(catalog[0].root)
    p = c.create_profile("candidate", "r1", 18884)
    state = {"host": "127.0.0.1", "port": 18884, "release_id": "r1", "release_content_hash": p["content_hash"],
             "frontend": "C:/wrong/frontend"}
    with pytest.raises(ReleaseError, match="不一致"):
        c.require_match(p, state)


def test_switch_snapshots_sqlite_and_keeps_data(catalog, tmp_path, monkeypatch):
    import sqlite3
    c = ReleaseController(catalog[0].root)
    c.store.register(bundle(tmp_path, "r2", frontend="second"), "r2")
    p = c.create_profile("candidate", "r1", 18884)
    monkeypatch.setattr(c, "require_stopped", lambda p: None)
    with sqlite3.connect(c.data(p) / "sqlite.db") as db:
        db.execute("create table sample(value text)")
        db.execute("insert into sample values('preserve')")
    original = digest(c.data(p) / "sqlite.db")
    selected = c.select("candidate", "r2", 1)
    assert selected["profile"]["revision"] == 2
    assert selected["profile"]["previous_release_id"] == "r1"
    assert digest(c.data(p) / "sqlite.db") == original
    with sqlite3.connect(Path(selected["backup"]) / "sqlite.db") as db:
        assert db.execute("select value from sample").fetchone()[0] == "preserve"
    back = c.select("candidate", "r1", 2)
    assert back["profile"]["release_id"] == "r1"
    assert digest(c.data(p) / "sqlite.db") == original


def test_switch_incompatible_contract_preserves_selection(catalog, tmp_path, monkeypatch):
    c = ReleaseController(catalog[0].root)
    c.store.register(bundle(tmp_path, "r2"), "r2")
    p = c.create_profile("candidate", "r1", 18884)
    monkeypatch.setattr(c, "require_stopped", lambda p: None)
    file = c.store.root / "releases/r2/manifest.json"
    value = json.loads(file.read_text(encoding="utf-8")); value["data_contract"] = 2
    from jev_workspace.releases.store import identity
    value["metadata_hash"] = identity({k:v for k,v in value.items() if k != "metadata_hash"}); atomic_json(file, value)
    with pytest.raises(ReleaseError, match="数据合同"):
        c.select("candidate", "r2", 1)
    assert c.profile("candidate")["release_id"] == "r1"


def test_clean_environment_never_inherits_business_or_python_settings(monkeypatch):
    for key in ["JEV_API_KEY", "JEV_FRONTEND_DIR", "NX_TOKEN", "DINGTALK_SECRET", "PYTHONPATH"]:
        monkeypatch.setenv(key, "sensitive")
    result = clean_environment()
    assert not any(key in result for key in ["JEV_API_KEY", "JEV_FRONTEND_DIR", "NX_TOKEN", "DINGTALK_SECRET", "PYTHONPATH"])
    assert result["PYTHONUTF8"] == "1"


def test_port_conflict_never_spawns_or_kills(catalog, monkeypatch):
    import socket
    c = ReleaseController(catalog[0].root)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0)); listener.listen()
        port = listener.getsockname()[1]
        c.create_profile("candidate", "r1", port)
        monkeypatch.setattr(c, "state", lambda p: None)
        monkeypatch.setattr(c, "require_stopped", lambda p: None)
        guard = Mock(); monkeypatch.setattr(c, "_port_guard", lambda p: guard)
        popen = Mock(); monkeypatch.setattr("jev_workspace.releases.controller.subprocess.Popen", popen)
        with pytest.raises(ReleaseError, match="端口已被占用"):
            c.start("candidate", 1)
        popen.assert_not_called()
        guard.release.assert_called_once()


@pytest.mark.parametrize("parameter,encoding,capability", [("date","json","date_parameters"),("string","form","form_requests")])
def test_semantic_data_guard_blocks_old_code_even_with_same_contract(catalog,tmp_path,monkeypatch,parameter,encoding,capability):
    import sqlite3
    from jev_workspace.gateway.storage import GatewayStore
    from jev_workspace.releases.store import identity
    c=ReleaseController(catalog[0].root)
    b=bundle(tmp_path,"g5")
    meta=json.loads((b/"BUILD-IDENTITY.json").read_text())
    meta["capabilities"]=["date_parameters","form_requests","http_audit_rankings"]
    atomic_json(b/"BUILD-IDENTITY.json",meta)
    atomic_json(b/"SHA256SUMS.json",[{"path":p.relative_to(b).as_posix(),"bytes":p.stat().st_size,"sha256":digest(p)} for p in b.rglob("*") if p.is_file() and p.name!="SHA256SUMS.json"])
    c.store.register(b,"g5")
    p=c.create_profile("qa","g5",18884)
    store=GatewayStore(c.data(p)/"gateway/gateway.sqlite3")
    store.save("endpoints",{"path":"test","request_format":encoding,"parameters":[{"name":"x","type":parameter}]})
    monkeypatch.setattr(c,"require_stopped",lambda p:None)
    before=(c.profile_dir("qa")/"profile.json").read_bytes()
    with pytest.raises(ReleaseError,match=capability):
        c.select("qa","r1",1)
    assert before==(c.profile_dir("qa")/"profile.json").read_bytes()
    c.validate_data_compatibility(p,c.store.manifest("g5"))
    # Tampering the code selection cannot bypass validation at start.
    p.update(release_id="r1",content_hash=c.store.manifest("r1")["content_hash"]);c.save(p)
    with pytest.raises(ReleaseError,match=capability):
        c.start("qa",1)


def test_capability_metadata_tampering_is_rejected(catalog):
    store,_=catalog
    path=store.root/"releases/r1/manifest.json"
    value=json.loads(path.read_text());value["capabilities"]=["date_parameters"]
    atomic_json(path,value)
    with pytest.raises(ReleaseError,match="元数据hash漂移"):
        store.manifest("r1")


def test_isolated_candidate_can_use_standard_8766_port_on_loopback(catalog):
    c=ReleaseController(catalog[0].root)
    p=c.create_profile("qa","r1",8766,test_only=True)
    assert c.profile("qa")["port"] == 8766
    p["host"]="0.0.0.0";c.save(p)
    with pytest.raises(ReleaseError,match="回环地址"):
        c.profile("qa")


def test_prune_retains_current_and_previous_and_collects_objects(tmp_path):
    store=ReleaseStore(tmp_path/"store")
    for name,text in (("r1","one"),("r2","two"),("r3","three")):
        store.register(bundle(tmp_path,name,frontend=text),name)
    controller=ReleaseController(store.root)
    profile=controller.create_profile("production","r2",8766)
    profile["previous_release_id"]="r1";controller.save(profile)
    result=store.prune(["r2"])
    assert result["removed"]==["r3"]
    assert (store.root/"releases/r1").is_dir() and (store.root/"releases/r2").is_dir()
    assert not (store.root/"releases/r3").exists()
    store.verify("r1");store.verify("r2")


def test_register_dispatch_returns_compact_verified_manifest(tmp_path):
    c=ReleaseController(tmp_path/'store')
    result=c.dispatch({'action':'register','bundle':str(bundle(tmp_path)),'release_id':'r1'})
    assert result['release_id']=='r1' and result['managed_protocol']==1
    assert result['capabilities']==[] and result['content_hash']==c.store.verify('r1')['content_hash']
    assert 'files' not in result and 'manifest' not in result


def test_empty_markers_never_consume_shared_hardlink_budget(tmp_path, monkeypatch):
    store = ReleaseStore(tmp_path / "store")
    source = bundle(tmp_path, "empty-markers")
    for number in range(8):
        (source / "Runtime/_internal" / f"empty{number}.typed").write_bytes(b"")
    atomic_json(source / "SHA256SUMS.json", [{"path": p.relative_to(source).as_posix(), "bytes": p.stat().st_size, "sha256": digest(p)}
        for p in source.rglob("*") if p.is_file() and p.name != "SHA256SUMS.json"])
    real_link = os.link
    def guarded_link(src, dst, *args, **kwargs):
        if Path(src).stat().st_size == 0:
            raise OSError("simulated exhausted empty-object hardlink budget")
        return real_link(src, dst, *args, **kwargs)
    monkeypatch.setattr(os, "link", guarded_link)
    store.register(source, "empty-markers")
    store.compact("empty-markers", apply=True, live_images=set())
    assert store.compact("empty-markers", live_images=set())["files_to_link"] == 0
    assert store.verify("empty-markers")["verified"]
    for number in range(8):
        original = source / "Runtime/_internal" / f"empty{number}.typed"
        saved = store.payload("empty-markers") / "Runtime/_internal" / f"empty{number}.typed"
        assert original.read_bytes() == saved.read_bytes() == b""
        assert original.stat().st_nlink == saved.stat().st_nlink == 1
        assert not os.path.samefile(original, saved)
    assert os.path.samefile(source / "Runtime/jev-runtime.exe", store.payload("empty-markers") / "Runtime/jev-runtime.exe")
    with pytest.raises(ReleaseError, match="已存在"):
        store.register(source, "empty-markers")


def electron_bundle(tmp_path):
    root = bundle(tmp_path)
    files = ["JEV-DESKTOP.json", "Jev.Launcher.exe", "resources/app.asar", "resources.pak", "icudtl.dat", "locales/en-US.pak", "ffmpeg.dll", "LICENSE"]
    for name in files:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic-desktop", encoding="utf-8")
    atomic_json(root / "JEV-DESKTOP.json", {"format":"jev-desktop-v1", "ui":"electron", "host_protocol":1,
                "runtime_lifecycle":"owned-runtime", "minimum_bootstrap_version":"0.3.0", "files":files})
    desktop_sums(root)
    return root


def desktop_sums(root):
    atomic_json(root / "SHA256SUMS.json", [{"path":p.relative_to(root).as_posix(), "bytes":p.stat().st_size, "sha256":digest(p)}
                for p in root.rglob("*") if p.is_file() and p.name != "SHA256SUMS.json"])


def test_electron_registration_retains_full_desktop_and_lifecycle(tmp_path):
    root = electron_bundle(tmp_path)
    store = ReleaseStore(tmp_path / "store")
    store.register(root, "electron")
    declared = json.loads((root / "JEV-DESKTOP.json").read_text())["files"]
    for name in declared:
        assert digest(root / name) == digest(store.payload("electron") / name)
    assert not (store.payload("electron") / "jev.env").exists()
    assert not (store.payload("electron") / "sqlite.db").exists()
    store.verify("electron")


@pytest.mark.parametrize("problem", ["missing_declaration", "missing_asar", "mutable", "undeclared", "duplicate", "unknown_protocol"])
def test_electron_registration_refuses_incomplete_or_mutable_desktop(tmp_path, problem):
    root = electron_bundle(tmp_path)
    declaration = root / "JEV-DESKTOP.json"
    value = json.loads(declaration.read_text())
    if problem == "missing_declaration":
        declaration.unlink()
    elif problem == "missing_asar":
        (root / "resources/app.asar").unlink()
    elif problem == "undeclared":
        (root / "dxcompiler.dll").write_bytes(b"not-declared")
    else:
        if problem == "mutable":
            value["files"].append("sqlite.db")
        elif problem == "duplicate":
            value["files"].append("Jev.Launcher.exe")
        else:
            value["host_protocol"] = 2
        atomic_json(declaration, value)
    desktop_sums(root)
    with pytest.raises(ReleaseError, match="Electron"):
        ReleaseStore(tmp_path / "store").register(root, "electron")
    assert not (tmp_path / "store/releases/electron").exists()


def test_installed_service_recovery_requires_all_tags_absent(catalog, tmp_path):
    from jev_workspace.process_control import ControlError, _require_unmanaged_root
    c = ReleaseController(catalog[0].root)
    p = c.create_profile('candidate', 'r1', 18884)
    state = dict(host=p['host'], port=p['port'])
    assert not c.unbound_local(p, state)
    c.store.installed = True
    assert c.unbound_local(p, state)
    for change in [dict(host='other'), dict(port=8888), dict(release_id='r2'),
                   dict(frontend=''), dict(release_content_hash='different')]:
        assert not c.unbound_local(p, dict(state, **change))
    with pytest.raises(ReleaseError):
        c.require_match(p, state)
    _require_unmanaged_root(tmp_path / 'data')
    (tmp_path / '.installation').mkdir()
    (tmp_path / '.installation' / 'installation.json').touch()
    with pytest.raises(ControlError, match='启动器'):
        _require_unmanaged_root(tmp_path / 'data')


def test_nx_writeback_installation_files_survive_release_registration(tmp_path):
    from jev_workspace.releases.store import NX_WRITEBACK_FILES
    source = bundle(tmp_path)
    for rel in NX_WRITEBACK_FILES:
        path = source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("audited installer fixture", encoding="utf-8")
    assert not immutable("maintenance/unknown.sql")
    assert not immutable("maintenance/nx-writeback/secrets.env")
    atomic_json(source / "SHA256SUMS.json", [
        {"path": p.relative_to(source).as_posix(), "bytes": p.stat().st_size, "sha256": digest(p)}
        for p in source.rglob("*") if p.is_file() and p.name != "SHA256SUMS.json"
    ])
    store = ReleaseStore(tmp_path / "registry")
    store.register(source, "nx-installers")
    for rel in NX_WRITEBACK_FILES:
        assert (store.payload("nx-installers") / rel).read_bytes() == (source / rel).read_bytes()
    store.verify("nx-installers")


def test_retired_nx_attachment_only_verifies_original_manifest_not_new_bundles(tmp_path):
    from jev_workspace.releases.store import identity

    store = ReleaseStore(tmp_path / "store")
    original = "1ff5987e13c5fc74cb414ecbafa9ddacba13df37f53d3913a3ade66e6f0634cd"
    path = "maintenance/nx-writeback/nx_master_update_name.sql"
    assert not immutable(path)
    root = store.release_root / "rollback"
    root.mkdir()
    for checksum in (original, "0" * 64):
        rows = [{"path": path, "bytes": 4067, "sha256": checksum}]
        atomic_json(root / "manifest.json", {
            "release_id": "rollback", "format": "jev-release-v1",
            "files": rows, "content_hash": identity(rows),
        })
        if checksum == original:
            assert store.manifest("rollback")["files"] == rows
        else:
            with pytest.raises(ReleaseError, match="白名单"):
                store.manifest("rollback")
