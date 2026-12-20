from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath


class ReleaseError(RuntimeError):
    pass


def stamp():
    return datetime.now(UTC).isoformat(timespec="seconds")


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value) or ".." in value:
        raise ReleaseError("版本/配置标识只能含字母、数字、点、横线、下划线，不能含路径。")
    return value


def no_links(path):
    """Reject junctions/reparse points too; resolve() alone would hide them."""
    path = Path(os.path.abspath(path))
    for item in (path, *path.parents):
        # A single non-following stat also detects dangling links. Never cache
        # ancestor checks across files or suppress access/IO errors.
        try:
            st = item.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ReleaseError("路径包含符号链接或重解析点，拒绝越界操作。")
    return path


def safe_relative(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise ReleaseError("发布文件路径无效。")
    path = PurePosixPath(value)
    if path.is_absolute() or str(path) != value or any(p in {".", ".."} or p.endswith((".", " ")) for p in path.parts):
        raise ReleaseError("发布文件路径不规范或越界。")
    if any(any(ord(c) < 32 for c in p) for p in path.parts):
        raise ReleaseError("发布文件路径含控制字符。")
    return path


# Fixed Electron runtime files, never all top-level files. Writable host/module
# state must remain outside the immutable payload even if a manifest names it.
ELECTRON_FILES = frozenset({
    "JEV-DESKTOP.json", "LICENSE", "LICENSES.chromium.html", "chrome_100_percent.pak",
    "chrome_200_percent.pak", "d3dcompiler_47.dll", "dxcompiler.dll", "electron_wer.dll",
    "ffmpeg.dll", "icudtl.dat", "resources.pak", "resources/app.asar", "snapshot_blob.bin",
    "v8_context_snapshot.bin", "version", "vk_swiftshader.dll", "vk_swiftshader_icd.json", "vulkan-1.dll",
})


def electron_file(relative):
    return relative in ELECTRON_FILES or bool(re.fullmatch(r"locales/[A-Za-z0-9-]+\.pak", relative))


PREPARED_METADATA = frozenset({
    "BUILD-IDENTITY.json", "SOURCE-STATE.json", "DELIVERY-STATE.json", "SIGNING-STATUS.json",
    "SBOM.cyclonedx.json", "RUNTIME-CONTENTS.json", "PUBLIC-DATABASE.json", "README.md",
    "requirements-production.lock", "gateway-editor-third-party-notices.txt", "Set-JevProductionAcl.ps1",
})


NX_WRITEBACK_FILES = frozenset({
    "maintenance/nx-writeback/nx_master_writeback.sql",
    "maintenance/nx-writeback/nx_document_writeback.sql",
    "maintenance/nx-writeback/NX-WRITEBACK.txt",
})


def immutable(relative):
    p = safe_relative(relative)
    if relative in {"initial-data/sqlite.db", "initial-data/manifest.json"}:
        return True
    # Do not ever extend this to whole bundles: env/DB/locks are writable state.
    if p.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".env", ".log", ".pid", ".lock"} or p.name.startswith(".jev-"):
        return False
    return (relative in NX_WRITEBACK_FILES or electron_file(relative) or str(p) in {"jev-workspace.exe", "Jev.Launcher.exe", "JEV.vbs", "JEV-GUI.txt"}
            or (len(p.parts) > 1 and p.parts[0] in {"_internal", "frontend", "GUI", "Runtime"}))


def validate_desktop(bundle, selected):
    desktop = {rel for rel, _ in selected if electron_file(rel)}
    path = bundle / "JEV-DESKTOP.json"
    if not desktop and not path.exists():
        return
    if not path.is_file():
        raise ReleaseError("Electron组件缺少生命周期声明；拒绝降级为旧启动方式。")
    declaration = read_json(path, 65536)
    if (not isinstance(declaration, dict) or declaration.get("format") != "jev-desktop-v1"
            or declaration.get("ui") != "electron" or type(declaration.get("host_protocol")) is not int
            or declaration["host_protocol"] != 1 or declaration.get("runtime_lifecycle") != "owned-runtime"
            or declaration.get("minimum_bootstrap_version") != "0.3.0"):
        raise ReleaseError("Electron生命周期声明无效。")
    declared = declaration.get("files")
    if not isinstance(declared, list) or not 1 <= len(declared) <= 256 or any(not isinstance(rel, str) for rel in declared):
        raise ReleaseError("Electron文件清单无效。")
    for rel in declared:
        safe_relative(rel)
        if rel != "Jev.Launcher.exe" and not electron_file(rel):
            raise ReleaseError("Electron清单包含非桌面文件或可变数据。")
    required = {"JEV-DESKTOP.json", "Jev.Launcher.exe", "resources/app.asar", "resources.pak", "icudtl.dat", "locales/en-US.pak"}
    if (len(declared) != len({rel.casefold() for rel in declared}) or not required <= set(declared)
            or set(declared) != desktop | {"Jev.Launcher.exe"}
            or not all((bundle / rel).is_file() for rel in declared)):
        raise ReleaseError("Electron组件缺失、重复或与声明不一致；未登记不完整桌面。")


def files_in(bundle):
    bundle = no_links(bundle)
    result = []
    for base, dirs, files in os.walk(bundle, followlinks=False):
        for name in dirs + files:
            no_links(Path(base) / name)
        for name in files:
            p = Path(base) / name
            rel = p.relative_to(bundle).as_posix()
            if immutable(rel):
                result.append((rel, p))
    validate_desktop(bundle, result)
    return sorted(result)


def read_json(path, maximum=8_000_000):
    path = no_links(path)
    if path.stat().st_size > maximum:
        raise ReleaseError("清单超出大小限制。")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise ReleaseError("清单不是有效JSON。") from exc


def atomic_json(path, value):
    path = no_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n"); stream.flush(); os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def running_images():
    if os.name != "nt":
        return set()
    output = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-CimInstance Win32_Process -Filter \"Name='jev-workspace.exe' OR Name='jev-runtime.exe'\" | ForEach-Object {$_.ExecutablePath}"],
        capture_output=True, encoding="utf-8-sig", timeout=20, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    return {str(Path(x.strip()).resolve()).casefold() for x in output.stdout.splitlines() if x.strip()}


class ReleaseStore:
    def __init__(self, root):
        self.root = no_links(root)
        self.root.mkdir(parents=True, exist_ok=True)
        marker = self.root / "installation.json"
        self.installed = marker.is_file()
        if self.installed and read_json(marker, 65536) != {"format": "jev-installation-v2"}:
            raise ReleaseError("安装布局标识无效。")
        self.release_root = no_links(self.root.parent / "app" if self.installed else self.root / "releases")
        self.release_root.mkdir(exist_ok=True)
        for name in (("profiles", "backups") if self.installed else ("objects", "releases", "profiles", "backups")):
            no_links(self.root / name).mkdir(exist_ok=True)

    @contextmanager
    def lock(self):
        path = no_links(self.root / ".catalog.lock")
        with path.open("a+b") as stream:
            if stream.tell() == 0:
                stream.write(b"0"); stream.flush()
            stream.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ReleaseError("另一版本操作正在执行，请等待完成后刷新；未并行变更。") from exc
            try:
                yield
            finally:
                stream.seek(0)
                if os.name == "nt":
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(stream, fcntl.LOCK_UN)

    def journal(self, action, **detail):
        with no_links(self.root / "operations.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"at": stamp(), "action": action, **detail}, ensure_ascii=False) + "\n")

    def manifest(self, release_id):
        folder = self.release_root / identifier(release_id)
        value = read_json(folder / "manifest.json")
        if value.get("release_id") != release_id or value.get("format") != "jev-release-v1":
            raise ReleaseError("版本清单身份不匹配。")
        rows = value.get("files")
        if not isinstance(rows, list) or not rows or len(rows) > 20000:
            raise ReleaseError("版本清单文件列表无效。")
        seen = set()
        for row in rows:
            rel = row.get("path", "")
            # Verify the original rollback payload, but never select this retired
            # SQL attachment for a new package or execute it during recovery.
            archived_attachment = (
                rel == "maintenance/nx-writeback/nx_master_update_name.sql"
                and row.get("sha256") == "1ff5987e13c5fc74cb414ecbafa9ddacba13df37f53d3913a3ade66e6f0634cd"
                and row.get("bytes") == 4067
            )
            allowed = immutable(rel) or archived_attachment or (
                value.get("prepared_installation") is True and rel in PREPARED_METADATA
            )
            if not allowed or rel.casefold() in seen or not re.fullmatch("[0-9a-f]{64}", row.get("sha256", "")):
                raise ReleaseError("版本清单存在非白名单、重复或非法文件。")
            if type(row.get("bytes")) is not int or row["bytes"] < 0:
                raise ReleaseError("版本清单大小无效。")
            seen.add(rel.casefold())
        if identity(rows) != value.get("content_hash"):
            raise ReleaseError("版本清单内容hash漂移。")
        capabilities = value.get("capabilities", [])
        if not isinstance(capabilities, list) or any(x not in {"date_parameters", "form_requests", "http_audit_rankings", "multiple_queries", "array_parameters", "gateway_access_policy", "username_password_jwt_v1", "dingtalk_collection_store_v1", "collection_source_metadata_v1", "mqtt_collection_qos1_v1", "collection_mqtt_retirement_v1", "database_collection_polling_v1", "collection_legacy_handover_v1", "collection_task_retirement_v1", "collection_editor_checkpoint_v1", "collection_credential_rotation_v1", "collection_adapter_pinning_v1", "collection_object_authorization_v1", "collection_verified_mssql_tls_v1", "collection_principal_audit_archive_v1", "collection_sqlite_source_v1", "collection_target_database_v1", "collection_mapping_defaults_v1", "collection_dingtalk_request_policy_v1", "collection_attendance_retirement_v1", "collection_daily_schedule_v1", "collection_target_business_key_v1", "collection_public_invocation_v1", "collection_sql_source_v1", "collection_target_backup_v1", "storage_current_profile_v1", "configuration_seed_v1"} for x in capabilities):
            raise ReleaseError("版本能力声明无效。")
        if (value.get("metadata_hash") or capabilities) and value.get("metadata_hash") != identity(
            {k: v for k, v in value.items() if k != "metadata_hash"}
        ):
            raise ReleaseError("版本元数据hash漂移。")
        return value

    def payload(self, release_id):
        return no_links(self.release_root / identifier(release_id) / "payload")

    def verify(self, release_id):
        value = self.manifest(release_id)
        payload = self.payload(release_id)
        files_in(payload)  # checks every descendant for reparse points
        actual = {p.relative_to(payload).as_posix() for p in payload.rglob("*") if p.is_file()}
        expected = {r["path"] for r in value["files"]}
        if value.get("prepared_installation") is True and "SHA256SUMS.json" in actual:
            if read_json(payload / "SHA256SUMS.json") != value["files"]:
                raise ReleaseError("发布校验文件与安装清单不一致。")
            actual.remove("SHA256SUMS.json")
        if actual != expected:
            raise ReleaseError("版本文件集合漂移；拒绝启动。")
        for row in value["files"]:
            p = no_links(payload / row["path"])
            if p.stat().st_size != row["bytes"] or digest(p) != row["sha256"]:
                raise ReleaseError("版本文件hash漂移：" + row["path"] + "；拒绝启动。")
        return {"release_id": release_id, "verified": True, "files": len(value["files"]),
                "content_hash": value["content_hash"]}

    def _object(self, source, sha, size):
        obj = no_links(self.root / "objects" / sha[:2] / sha)
        obj.parent.mkdir(exist_ok=True)
        if obj.exists():
            if obj.stat().st_size != size or digest(obj) != sha:
                raise ReleaseError("共享对象已漂移；拒绝复用或覆盖。")
        else:
            tmp = obj.with_name("." + sha + "." + uuid.uuid4().hex)
            try:
                shutil.copyfile(source, tmp)
                if tmp.stat().st_size != size or digest(tmp) != sha:
                    raise ReleaseError("来源文件在读取期间变化，拒绝发布。")
                os.replace(tmp, obj)
                obj.chmod(stat.S_IREAD | (stat.S_IXUSR if os.name != "nt" else 0))
            finally:
                tmp.unlink(missing_ok=True)
        return obj

    def register(self, bundle, release_id=None, label=None, *, prepared_installation=False):
        bundle = no_links(bundle)
        release_id = identifier(release_id or bundle.parent.name)
        if prepared_installation and not self.installed:
            raise ReleaseError("预装清单只允许用于独立安装根。")
        destination = no_links(self.release_root / release_id)
        if destination.exists():
            raise ReleaseError("版本ID已存在，禁止原地覆盖；请生成新版本。")
        runtime = bundle / "Runtime" / "jev-runtime.exe"
        legacy = bundle / "jev-workspace.exe"
        if not (runtime.is_file() or legacy.is_file()) or not (bundle / "frontend/index.html").is_file():
            raise ReleaseError("来源不是完整JEV可执行发布包。")
        selected = files_in(bundle)
        if prepared_installation:
            selected = sorted(selected + [(name, bundle / name) for name in PREPARED_METADATA if (bundle / name).is_file()])
        sums_path = bundle / "SHA256SUMS.json"
        if not sums_path.is_file():
            raise ReleaseError("缺少来源SHA256SUMS.json，不能作为已验证候选导入。")
        sums = read_json(sums_path)
        expected = {}
        for row in sums:
            rel = row.get("path", "")
            safe_relative(rel)
            if rel in expected:
                raise ReleaseError("来源hash清单有重复路径。")
            expected[rel] = row
        rows = []
        for rel, source in selected:
            sha, size = digest(source), source.stat().st_size
            if expected.get(rel, {}).get("sha256") != sha or expected[rel].get("bytes") != size:
                raise ReleaseError("来源完整性校验失败：" + rel)
            rows.append({"path": rel, "bytes": size, "sha256": sha})
        metadata = bundle / "BUILD-IDENTITY.json"
        if metadata.is_file() and expected.get("BUILD-IDENTITY.json", {}).get("sha256") != digest(metadata):
            raise ReleaseError("来源构建身份校验失败，不能伪造受管协议。")
        build = read_json(metadata) if metadata.is_file() else {}
        if "configuration_seed_v1" in build.get("capabilities", []):
            from .seed import validate_seed
            validate_seed(bundle)
        manifest = {"format": "jev-release-v1", "release_id": release_id, "label": label or release_id,
                    "registered_at": stamp(), "source_bundle": (f"app/{release_id}/payload" if prepared_installation else str(bundle)), "files": rows,
                    "content_hash": identity(rows), "logical_bytes": sum(r["bytes"] for r in rows),
                    "managed_protocol": build.get("managed_protocol", 0), "data_contract": build.get("data_contract"),
                    "capabilities": build.get("capabilities", []),
                    "source": build.get("source", {"status": "legacy_unknown"}),
                    "verification": build.get("verification", "legacy_checksums_only")}
        if prepared_installation:
            manifest["prepared_installation"] = True
        manifest["metadata_hash"] = identity(manifest)
        staging = no_links(self.release_root / (".staging-" + uuid.uuid4().hex))
        staging.mkdir()
        try:
            for row, (_, source) in zip(rows, selected):
                obj = None if self.installed or row["bytes"] == 0 else self._object(source, row["sha256"], row["bytes"])
                target = staging / "payload" / row["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                if row["bytes"] == 0:
                    # Empty marker files save no content space but can exhaust NTFS links.
                    target.write_bytes(b"")
                elif self.installed:
                    shutil.copyfile(source, target)
                else:
                    os.link(obj, target)  # Developer history shares immutable objects.
            atomic_json(staging / "manifest.json", manifest)
            os.rename(staging, destination)
        except BaseException:
            # Leave bounded staging evidence for explicit repair; never recursive-delete shared links.
            self.journal("register_failed", release_id=release_id, staging=str(staging))
            raise
        result = self.verify(release_id)
        self.journal("registered", release_id=release_id, content_hash=manifest["content_hash"])
        return result | {"manifest": manifest}

    def compact(self, release_id, *, apply=False, live_images=None):
        if self.installed:
            raise ReleaseError("正式安装不使用开发版本对象仓。")
        manifest = self.manifest(release_id)
        self.verify(release_id)
        source = no_links(manifest["source_bundle"])
        if source.stat().st_dev != self.root.stat().st_dev:
            raise ReleaseError("来源与对象仓不同卷，无法使用硬链接；未回退为重复复制。")
        images = running_images() if live_images is None else live_images
        runtime = source / "Runtime" / "jev-runtime.exe"
        executable = runtime if runtime.is_file() else source / "jev-workspace.exe"
        if str(executable.resolve()).casefold() in images:
            raise ReleaseError("该版本仍有进程运行，拒绝压实；请先正常停止。")
        changes = []
        for row in manifest["files"]:
            p = no_links(source / row["path"])
            if p.stat().st_size != row["bytes"] or digest(p) != row["sha256"]:
                raise ReleaseError("来源已变化，不能压实：" + row["path"])
            if row["bytes"] == 0:
                continue  # Keep zero-byte placeholders independent; no bytes to deduplicate.
            obj = no_links(self.root / "objects" / row["sha256"][:2] / row["sha256"])
            if not os.path.samefile(p, obj):
                changes.append((row, p, obj))
        result = {"release_id": release_id, "apply": apply, "files_to_link": len(changes),
                  "duplicate_bytes": sum(r["bytes"] for r, _, _ in changes), "linked_files": 0}
        if apply:
            for row, p, obj in changes:
                if digest(p) != row["sha256"] or digest(obj) != row["sha256"]:
                    raise ReleaseError("压实前内容变化，停止剩余操作。")
                # Hardlink replacement is atomic. Only the old independent file loses a link.
                tmp = p.with_name("." + p.name + ".jev-link-" + uuid.uuid4().hex)
                os.link(obj, tmp)
                try:
                    if os.name == "nt" and p.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                        if p.stat().st_nlink > 1:
                            raise ReleaseError("来源是其他只读共享链接，拒绝修改共享属性。")
                        p.chmod(stat.S_IREAD | stat.S_IWRITE)
                    os.replace(tmp, p)
                    if not os.path.samefile(p, obj) or digest(p) != row["sha256"]:
                        raise ReleaseError("压实后验证失败，停止后续操作。")
                    result["linked_files"] += 1
                finally:
                    if tmp.exists():
                        # Renaming a read-only link is safe; do not clear its shared read-only flag.
                        # Retain it for diagnosis if the OS blocks unlinking.
                        try:
                            tmp.unlink()
                        except PermissionError:
                            pass
            self.journal("compacted", **result)
        return result

    def prune(self, keep_release_ids):
        """Retain explicit/profile rollback releases and collect unreferenced objects."""
        keep = {identifier(value) for value in keep_release_ids}
        profiles = self.root / "profiles"
        if profiles.exists():
            for path in profiles.glob("*/profile.json"):
                try:
                    profile = read_json(path, 65536)
                except (OSError, ValueError, ReleaseError) as exc:
                    raise ReleaseError("运行配置无法核验，拒绝清理任何版本。") from exc
                for key in ("release_id", "previous_release_id"):
                    value = profile.get(key)
                    if value:
                        keep.add(identifier(value))
        if self.installed and len(keep) > 2:
            raise ReleaseError("正式安装最多保留当前与上一程序。")
        removed = []
        releases = self.release_root
        for path in sorted(releases.iterdir()):
            if path.name.startswith(".") or path.name in keep:
                continue
            identifier(path.name)
            no_links(path)
            manifest = self.manifest(path.name)
            self.verify(path.name)
            for row in manifest["files"]:
                target = no_links(path / "payload" / row["path"])
                if target.exists():
                    if os.name == "nt":
                        target.chmod(stat.S_IREAD | stat.S_IWRITE)
                    target.unlink()
            for folder in sorted((p for p in path.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
                no_links(folder)
                folder.rmdir()
            (path / "manifest.json").unlink()
            path.rmdir()
            removed.append(path.name)
        referenced = set()
        for path in releases.glob("*/manifest.json"):
            manifest = read_json(path)
            referenced.update(row["sha256"] for row in manifest.get("files", []))
        removed_objects = 0
        removed_bytes = 0
        for obj in (self.root / "objects").glob("*/*"):
            if not obj.is_file() or obj.name.startswith(".") or obj.name in referenced:
                continue
            no_links(obj)
            removed_bytes += obj.stat().st_size
            if os.name == "nt":
                obj.chmod(stat.S_IREAD | stat.S_IWRITE)
            obj.unlink()
            removed_objects += 1
        if os.name == "nt":
            for sha in referenced:
                obj = self.root / "objects" / sha[:2] / sha
                if obj.is_file():
                    obj.chmod(stat.S_IREAD)
        self.journal("pruned", keep=sorted(keep), removed=removed,
                     removed_objects=removed_objects, removed_bytes=removed_bytes)
        return {"kept": sorted(keep), "removed": removed,
                "removed_objects": removed_objects, "removed_bytes": removed_bytes}

    def inventory(self):
        versions, errors = [], []
        for path in sorted(self.release_root.iterdir(), reverse=True):
            if path.name.startswith("."):
                continue
            try:
                item = self.manifest(path.name)
                versions.append({k: v for k, v in item.items() if k != "files"})
            except (OSError, ValueError, ReleaseError) as exc:
                errors.append({"release_id": path.name, "error": str(exc)})
        objects = [p for p in (self.root / "objects").glob("*/*") if p.is_file() and not p.name.startswith(".")]
        stored = sum(p.stat().st_size for p in objects)
        logical = sum(v["logical_bytes"] for v in versions)
        if self.installed:
            stored = logical
        return {"store": str(self.root), "versions": versions, "errors": errors,
                "storage": {"objects": len(objects), "object_bytes": stored, "logical_bytes": logical,
                            "deduplicated_bytes": max(0, logical - stored)}}
