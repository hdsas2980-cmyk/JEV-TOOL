"""Bounded service logging owned by the worker process."""
from __future__ import annotations

import logging
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path


class LoggerStream:
    def __init__(self, logger: logging.Logger, level: int):
        self.logger = logger
        self.level = level
        self._buffer = ""
        self._lock = threading.Lock()

    def write(self, text: str):
        if not text:
            return 0
        with self._lock:
            self._buffer += text
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                if line.rstrip():
                    self.logger.log(self.level, line.rstrip())
        return len(text)

    def flush(self):
        with self._lock:
            if self._buffer.rstrip():
                self.logger.log(self.level, self._buffer.rstrip())
            self._buffer = ""

    def isatty(self):
        return False


def configure_runtime_logging(root: Path, *, max_bytes: int = 10 * 1024 * 1024,
                              backup_count: int = 5, redirect_streams: bool = True) -> Path:
    logs = root / ".logs"
    logs.mkdir(exist_ok=True)
    path = logs / "service.log"
    handler = RotatingFileHandler(path, maxBytes=max_bytes, backupCount=backup_count,
                                  encoding="utf-8", delay=True)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s",
                                           datefmt="%Y-%m-%d %H:%M:%S"))
    root_logger = logging.getLogger()
    for existing in root_logger.handlers[:]:
        existing.close()
        root_logger.removeHandler(existing)
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "jev_workspace"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
        logger.setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").disabled = True
    if redirect_streams:
        sys.stdout = LoggerStream(logging.getLogger("jev_workspace.stdout"), logging.INFO)
        sys.stderr = LoggerStream(logging.getLogger("jev_workspace.stderr"), logging.ERROR)
    return path
