"""Explicit deployment entrypoint and non-destructive SQLite backup import."""
from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import closing
from pathlib import Path
from urllib.parse import quote

from jev_workspace.core.deployment.environment import load_environment_file

from .config import Settings
from .db_drivers import sqlite_connect


def import_database(source: Path, destination: Path) -> None:
    source, destination = source.resolve(strict=True), destination.resolve()
    if source == destination:
        raise ValueError("来源库与目标库不能相同。")
    if not source.is_file():
        raise ValueError("来源数据库不存在。")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the new path exclusively; never replace an existing workbench database.
    with destination.open("xb"):
        pass
    try:
        with closing(sqlite_connect("file:" + quote(source.as_posix(), safe="/:") + "?mode=ro", uri=True)) as reader:
            if reader.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("来源数据库完整性检查未通过。")
            with closing(sqlite_connect(destination)) as writer:
                reader.backup(writer)
                if writer.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("导入后的数据库完整性检查未通过。")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def _upgrade_imported_unified_schema(root: Path, database: Path) -> None:
    """Apply current additive schemas to a new unified snapshot only.

    The source snapshot remains untouched.  Legacy layouts keep their existing
    startup migration path; unified candidates must pass the current contract
    before a service is ever started.
    """
    if database.resolve().parent != root.resolve():
        raise ValueError("导入数据库必须位于明确的部署目录。")
    with closing(sqlite_connect(database)) as connection:
        marker = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='_jev_storage_layout'"
        ).fetchone()
    if not marker:
        return
    from .core.kingdee.storage import KingdeeStore
    from .gateway.storage import GatewayStore

    kingdee = KingdeeStore(database)
    kingdee.close()
    GatewayStore(database)


def main(argv: list[str] | None = None):
    # Frozen Python ignores PYTHONIOENCODING; explicitly agree on UTF-8 with the
    # PowerShell menu and redirected service logs on Chinese Windows systems.
    if getattr(sys, "frozen", False):
        for stream in (sys.stdout, sys.stderr):
            if callable(getattr(stream, "reconfigure", None)):
                stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="JEV工作台单机 Web 服务")
    parser.add_argument("--root", type=Path, help="部署目录，内含jev.env/sqlite.db/frontend")
    parser.add_argument("--host", help="监听地址，默认0.0.0.0")
    parser.add_argument("--port", type=int, help="监听端口，默认8766")
    parser.add_argument("--import-database", type=Path, metavar="SOURCE", help="只导入既有任务 SQLite 到尚不存在的新库，不启动服务")
    parser.add_argument("--import-attendance-database", type=Path, metavar="SOURCE", help="同时导入既有考勤缓存 SQLite，不启动服务")
    parser.add_argument("--import-cache-database", type=Path, metavar="SOURCE", help="导入双库布局的cache.db，不启动服务")
    parser.add_argument("--control", choices=("start", "stop", "restart", "status", "force-stop"), help="管理本机JEV服务，不打开额外服务窗口")
    parser.add_argument("--confirm-pid", type=int, help="强制结束时必须明确确认状态中显示的进程号")
    parser.add_argument("--control-json", action="store_true", help="以JSON输出本机管理结果（不含秘密）")
    parser.add_argument("--frontend", type=Path, help="受管版本的不可变前端目录")
    parser.add_argument("--release-id", help="受管发布身份，仅由本机启动器传入")
    parser.add_argument("--release-content-hash", help="受管发布内容hash")
    parser.add_argument("--release-store", type=Path, help="本机去重版本仓；不启动业务服务")
    parser.add_argument("--release-control", help="JSON控制请求；WPF与脚本共享此入口")
    parser.add_argument("--desktop-control", choices=("status", "start", "stop", "settings", "module-settings", "save-module-settings", "save-settings", "accept-settings", "reveal-secret", "data-status", "data-backup", "data-migrate", "data-verify", "data-test", "data-preflight", "data-external-migrate", "data-external-rollback", "data-import-preview", "data-import", "data-legacy-preview", "data-legacy-retire", "data-legacy-restore", "data-legacy-restore-preview", "data-legacy-resume", "data-legacy-align-preview", "data-legacy-align", "data-legacy-unalign-preview", "data-legacy-unalign", "auth-reset"), help="本机GUI控制入口")
    parser.add_argument("--desktop-read-session", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--desktop-host-session", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.desktop_host_session:
        if (args.root is None or args.desktop_read_session or args.desktop_control or args.control or args.release_store or args.release_control
                or args.import_database or args.import_attendance_database or args.import_cache_database
                or args.host or args.port is not None or args.frontend or args.release_id or args.release_content_hash):
            parser.error("桌面主机会话只接受固定安装root。")
        from .desktop_host import serve
        raise SystemExit(serve(args.root, sys.stdin, sys.stdout))
    if args.desktop_read_session:
        if (args.root is None or args.desktop_control or args.control or args.release_store or args.release_control
                or args.import_database or args.import_attendance_database or args.import_cache_database
                or args.host or args.port is not None or args.frontend or args.release_id or args.release_content_hash):
            parser.error("本机读取会话必须指定root，不可混用其他控制操作。")
        from .desktop_session import serve
        raise SystemExit(serve(args.root, sys.stdin, sys.stdout))
    if args.desktop_control:
        if not args.root or args.control or args.release_store or args.release_control or args.host or args.port or args.import_database or args.import_attendance_database or args.import_cache_database or args.frontend or args.release_id or args.release_content_hash:
            parser.error("桌面控制只能使用明确的安装目录。")
        from .desktop_control import main as desktop_main
        raise SystemExit(desktop_main(args.root, args.desktop_control))
    if args.release_store is not None or args.release_control is not None:
        if args.release_store is None or args.release_control is None or args.control or args.import_database or args.import_attendance_database or args.import_cache_database:
            parser.error("版本控制需要--release-store和--release-control，不得与服务/数据库导入混用。")
        from .releases.controller import main as release_main
        raise SystemExit(release_main(args.release_store, args.release_control))
    if bool(args.release_id) != bool(args.release_content_hash):
        parser.error("受管版本ID与内容hash须同时提供。")
    if args.release_id:
        import re
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", args.release_id) or not re.fullmatch(r"[0-9a-f]{64}", args.release_content_hash):
            parser.error("受管发布身份无效。")
    if args.control and (args.import_database or args.import_attendance_database or args.import_cache_database):
        parser.error("服务管控与数据库导入不能同时执行。")
    root = (args.root or Settings.from_environment().root).resolve()
    os.environ["JEV_WORKSPACE_ROOT"] = str(root)
    os.environ["JEV_CONFIG_FILE"] = str(root / "jev.env")
    # Status/stop must still work when an operator has just saved an invalid env.
    # Their target is the verified running instance, not the newly edited port.
    if args.control not in {"status", "stop", "force-stop"}:
        load_environment_file(root / "jev.env")
    if args.host:
        os.environ["JEV_HOST"] = args.host
    if args.port is not None:
        if not 1 <= args.port <= 65535:
            parser.error("端口必须介于1～65535。")
        os.environ["JEV_PORT"] = str(args.port)
    if args.frontend:
        os.environ["JEV_FRONTEND_DIR"] = str(args.frontend.resolve())
    if args.release_id:
        os.environ["JEV_RELEASE_ID"] = args.release_id
        os.environ["JEV_RELEASE_CONTENT_HASH"] = args.release_content_hash
    try:
        if args.control in {"status", "stop", "force-stop"}:
            from .process_control import control_settings
            settings = control_settings(root, host=args.host, port=args.port)
        else:
            settings = Settings.from_environment()
    except (ValueError, TypeError):
        if not args.control:
            raise
        result = {"status": "blocked", "message": "env运行参数无效，请检查端口、会话有效期等配置；未停止或新建服务。"}
        print(json.dumps(result, ensure_ascii=False) if args.control_json else result["message"])
        raise SystemExit(1) from None
    if args.control:
        from .process_control import ControlError, control_service
        try:
            result = (control_service(settings, args.control, confirm_pid=args.confirm_pid)
                          if args.confirm_pid is not None
                          else control_service(settings, args.control))
        except ControlError as error:
            result = {"status": "blocked", "message": str(error)}
        print(json.dumps(result, ensure_ascii=False) if args.control_json else "\n".join(
            [result["message"], *[f"{label}: {result[key]}" for key, label in (("pid", "进程ID"), ("url", "访问地址"), ("root", "部署目录")) if result.get(key)]]))
        if result["status"] == "blocked" or (args.control in {"start", "restart"} and (not result.get("ready") or result["status"] != "running")) or (args.control in {"stop", "force-stop"} and result["status"] != "stopped"):
            raise SystemExit(1)
        return
    if args.import_database or args.import_attendance_database or args.import_cache_database:
        from .runtime import service_guard
        with service_guard(root):
            created = []
            try:
                if args.import_database:
                    import_database(args.import_database, settings.database)
                    created.append(settings.database)
                if args.import_attendance_database:
                    import_database(args.import_attendance_database, root / "attendance.sqlite3")
                    created.append(root / "attendance.sqlite3")
                if args.import_cache_database:
                    import_database(args.import_cache_database, root / "cache.db")
                    created.append(root / "cache.db")
                if args.import_database:
                    _upgrade_imported_unified_schema(root, settings.database)
            except BaseException:
                for path in created:
                    path.unlink(missing_ok=True)
                raise
        print("数据库已通过 SQLite backup 导入；来源文件保持不变。未启动业务服务。")
        return
    import uvicorn

    from .app import create_app
    from .runtime_logging import configure_runtime_logging
    configure_runtime_logging(root)
    app = create_app(settings)
    server = uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, workers=1,
                                         reload=False, proxy_headers=False, access_log=False, log_config=None))
    app.state.request_shutdown = lambda: setattr(server, "should_exit", True)
    server.run()
