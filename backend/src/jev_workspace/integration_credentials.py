"""Portable integration credentials. No embedded key, no machine/user dependency."""

import os
import secrets
from base64 import b64decode, b64encode
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "jev-aes1:"
KEY_NAME = ".integration.key"
ERROR = "连接密码不可用，请恢复原数据目录的 .integration.key 或重新输入密码。"


def key(store, create):
    if store.path == ":memory:":
        return vars(store).setdefault("_connection_key", secrets.token_bytes(32))
    path = Path(store.path).resolve().parent / KEY_NAME
    if create and not path.exists():
        # Publish an already complete key, never truncate a racing writer's file.
        temp = path.with_name(KEY_NAME + "." + secrets.token_hex(10))
        with open(
            os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
        ) as f:
            f.write(secrets.token_bytes(32))
            f.flush()
            os.fsync(f.fileno())
        try:
            # Windows rename is atomic and fails when another writer won.
            if os.name == "nt":
                os.rename(temp, path)
            else:
                os.link(temp, path)
        except FileExistsError:
            pass
        finally:
            temp.unlink(missing_ok=True)
    if path.is_symlink() or path.stat().st_size != 32:
        raise ValueError(ERROR)
    return path.read_bytes()


def credential(store, kind, value, *, decrypt=False):
    if not value:
        return ""
    try:
        if decrypt and not value.startswith(PREFIX):
            from .core.kingdee.source_reader import protect_secret

            return protect_secret(value, decrypt=True)
        aes = AESGCM(key(store, not decrypt))
        context = ("JEV/integration/" + kind).encode()
        if decrypt:
            raw = b64decode(value[len(PREFIX) :], validate=True)
            return aes.decrypt(raw[:12], raw[12:], context).decode("utf8")
        nonce = secrets.token_bytes(12)
        return PREFIX + b64encode(
            nonce + aes.encrypt(nonce, value.encode("utf8"), context)
        ).decode("ascii")
    except (OSError, InvalidTag, ValueError, TypeError, AttributeError):
        raise ValueError(ERROR) from None
