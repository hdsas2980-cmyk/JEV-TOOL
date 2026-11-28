"""Explicit single-machine deployment settings; never inherit a desktop profile implicitly."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    root: Path
    host: str = "0.0.0.0"
    port: int = 8766
    deployment_profile: str = "production"
    secure_cookie: bool = False
    warmup_ocr: bool = False
    session_seconds: int = 28800
    dev_auto_login: bool = False
    frontend_dir: Path | None = None
    gateway_enabled: bool = False
    gateway_allow_writes: bool = False
    storage_engine: str = "sqlite"

    def __post_init__(self):
        if not 1 <= self.port <= 65535:
            raise ValueError("服务端口必须介于1～65535。")
        if not 300 <= self.session_seconds <= 86400:
            raise ValueError("管理会话有效期必须介于300～86400秒。")
        if self.deployment_profile not in {"development", "production"}:
            raise ValueError("部署配置必须为development或production。")
        if self.dev_auto_login and self.deployment_profile != "development":
            raise ValueError("免登录仅允许在development配置中启用。")
        if self.deployment_profile == "development" and self.host not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("development配置只能监听本机回环地址。")
        if self.storage_engine not in {"sqlite", "mssql", "mysql"}:
            raise ValueError("运行数据库类型必须为sqlite、mssql或mysql。")

    @classmethod
    def from_environment(cls):
        default_root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[3]
        root = Path(os.getenv("JEV_WORKSPACE_ROOT") or default_root).resolve()
        return cls(root=root, host=os.getenv("JEV_HOST", "0.0.0.0"),
                   port=int(os.getenv("JEV_PORT", "8766")),
                   deployment_profile=os.getenv("JEV_DEPLOYMENT_PROFILE", "production").lower(),
                   secure_cookie=os.getenv("JEV_COOKIE_SECURE", "false").lower() == "true",
                   warmup_ocr=os.getenv("JEV_OCR_WARMUP", "false").lower() == "true",
                   session_seconds=int(os.getenv("JEV_ADMIN_SESSION_SECONDS", "28800")),
                   dev_auto_login=os.getenv("JEV_DEV_AUTO_LOGIN", "false").lower() == "true",
                    gateway_enabled=os.getenv("JEV_GATEWAY_ENABLED", "false").lower() == "true",
                    gateway_allow_writes=os.getenv("JEV_GATEWAY_ALLOW_WRITES", "false").lower() == "true",
                    storage_engine=os.getenv("JEV_STORAGE_ENGINE", "sqlite").strip().lower(),
                   frontend_dir=Path(os.environ["JEV_FRONTEND_DIR"]).resolve() if os.getenv("JEV_FRONTEND_DIR") else None)

    @property
    def is_development(self):
        return self.deployment_profile == "development"

    @property
    def config_file(self):
        return self.root / "jev.env"

    @property
    def database(self):
        return self.root / "sqlite.db"

    @property
    def attendance_database(self):
        from .data_management import paths
        return paths(self.root)["cache"]

    @property
    def frontend(self):
        return self.frontend_dir or self.root / "frontend"
