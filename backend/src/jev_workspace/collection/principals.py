"""Collection-only principals and explicit object grants in the unified core store.

This is an opt-in authority, not a second signing service. Account provisioning is
admin-only; no principal is created or enabled during startup or migration.
"""
import re
from copy import deepcopy
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import ConfigDict, Field, SecretStr, model_validator

from ..security import Session, hash_password
from .contracts import Contract, TaskDefinition
from .repository import CollectionConflict

KEY = "collection-principals-v1"
PrincipalId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")]
Permission = Literal["dingtalk.read", "dingtalk.write", "read", "source.manage", "source.use", "task.edit", "task.publish",
                     "task.execute", "target.manage", "target.use", "target.ddl"]
Kind = Literal["tasks", "applications", "databases", "targets"]
Scope = Annotated[str, Field(min_length=1, max_length=80,
                             pattern=r"^(\*|[a-zA-Z0-9][a-zA-Z0-9_.-]*)$")]
KINDS = {
    "dingtalk.read": {"applications"}, "dingtalk.write": {"applications"},
    "read": {"tasks", "applications", "databases", "targets"},
    "source.manage": {"applications", "databases"},
    "source.use": {"applications", "databases"},
    "task.edit": {"tasks"}, "task.publish": {"tasks"}, "task.execute": {"tasks"},
    "target.manage": {"targets"}, "target.use": {"targets"}, "target.ddl": {"targets"},
}


class Grant(Contract):
    permission: Permission
    kind: Kind
    ids: list[Scope] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def valid_scope(self):
        if self.kind not in KINDS[self.permission]:
            raise ValueError("权限与资源类型不匹配。")
        if len(set(self.ids)) != len(self.ids) or ("*" in self.ids and len(self.ids) != 1):
            raise ValueError("对象范围不能重复，全部对象须单独明确选择。")
        return self


class PrincipalDefinition(Contract):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    name: str = Field(min_length=1, max_length=100)
    enabled: bool = Field(default=False, strict=True)
    grants: list[Grant] = Field(default_factory=list, max_length=64)
    password: SecretStr | None = Field(default=None, repr=False)
    password_confirmation: SecretStr | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def consistent(self):
        if not self.name.strip() or any(ord(c) < 32 for c in self.name):
            raise ValueError("账户名称不能为空或包含控制字符。")
        if ((self.password is None) != (self.password_confirmation is None)
                or (self.password is not None and self.password != self.password_confirmation)):
            raise ValueError("两次输入的密码不一致。")
        pairs = [(g.permission, g.kind) for g in self.grants]
        if len(set(pairs)) != len(pairs):
            raise ValueError("同类权限范围请合并，不能重复定义。")
        return self


def public_principal(item):
    return {k: deepcopy(v) for k, v in item.items() if k != "password_hash"}


def require_owner(actor):
    # actor is resolved by the existing JWT authority, never from request JSON.
    if not isinstance(actor, Session) or actor.role != "admin":
        raise HTTPException(403, "只有本机管理员可维护采集账户授权。")


class Principals:
    def __init__(self, store):
        self.store = store

    def read(self):
        return self.store.setting(KEY) or {"schema": 1, "revision": 0, "accounts": {}, "audit": []}

    def list(self, actor):
        require_owner(actor)
        state = self.read()
        return {"revision": state["revision"],
                "items": [public_principal(v) for v in state["accounts"].values()],
                "audit": deepcopy(state["audit"][-50:]), "audit_count": len(state["audit"]),
                "audit_capacity": 10000, "archived_audit_count": state.get("archived_audit_count", 0),
                "archive_batches": state.get("archive_batches", 0), "archive_head": state.get("archive_head")}

    def _change(self, revision, actor, action, identifier, change):
        require_owner(actor)
        if type(revision) is not int or revision < 0:
            raise ValueError("授权配置修订无效。")
        before = self.store.setting(KEY)
        state = deepcopy(before) if before else self.read()
        if state["revision"] != revision:
            raise CollectionConflict("采集授权已变化，请重新读取。")
        item = change(state)
        state["revision"] += 1
        state["audit"].append({"at": datetime.now(UTC).isoformat(), "actor": actor.username,
                               "action": action, "principal_id": identifier,
                               "revision": state["revision"]})
        # Do not silently discard authorization history when the bounded store fills.
        if len(state["audit"]) > 10000:
            raise CollectionConflict("授权审计达到容量限制，请先由管理员归档审计记录。")
        try:
            self.store.compare_and_put_setting(KEY, before, state)
        except ValueError:
            raise CollectionConflict("采集授权已被其他窗口修改，请刷新。") from None
        return {"revision": state["revision"], "item": public_principal(item), "tokens_revoked": True}

    def save(self, revision, identifier, definition, actor, *, create=False):
        from pydantic import TypeAdapter
        require_owner(actor)
        TypeAdapter(PrincipalId).validate_python(identifier)
        checked = PrincipalDefinition.model_validate(definition)
        encoded = hash_password(checked.password.get_secret_value()) if checked.password is not None else None

        def change(state):
            previous = state["accounts"].get(identifier)
            if create and previous is not None:
                raise CollectionConflict("账户标识已使用，包含已归档账户；不能复用身份。")
            if not create and previous is None:
                raise ValueError("采集账户不存在。")
            if previous and previous.get("archived"):
                raise ValueError("已归档账户不能恢复或复用。")
            if previous is None and (encoded is None or len(state["accounts"]) >= 500):
                raise ValueError("新账户须设置密码，账户总数不能超过500。")
            item = {"id": identifier, "username": "collection:" + identifier,
                    "name": checked.name, "enabled": checked.enabled, "archived": False,
                    "grants": [g.model_dump(mode="json") for g in checked.grants],
                    "version": previous["version"] + 1 if previous else 1,
                    "password_hash": encoded if encoded is not None else previous["password_hash"]}
            state["accounts"][identifier] = item
            return item
        return self._change(revision, actor, "create" if create else "update", identifier, change)

    def archive(self, revision, identifier, actor):
        def change(state):
            item = state["accounts"].get(identifier)
            if item is None or item.get("archived"):
                raise ValueError("账户不存在或已归档。")
            item.update(enabled=False, archived=True, version=item["version"] + 1, grants=[])
            return item
        return self._change(revision, actor, "archive", identifier, change)

    def account(self, username):
        if not isinstance(username, str) or not username.startswith("collection:"):
            return None
        identifier = username[len("collection:"):]
        item = self.read()["accounts"].get(identifier)
        if not item or item.get("archived") or item.get("enabled") is not True:
            return None
        # Never accept a role or gateway app_id from mutable module configuration.
        if (item.get("username") != username or item.get("id") != identifier
                or type(item.get("version")) is not int or item["version"] < 1
                or not isinstance(item.get("password_hash"), str) or not item["password_hash"]):
            return None
        return {"password_hash": item["password_hash"], "version": item["version"],
                "role": "collection", "principal_id": identifier}

    def allows(self, actor, permission, kind, identifier):
        if permission not in KINDS or kind not in KINDS[permission] or not isinstance(identifier, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", identifier):
            return False
        if not isinstance(actor, Session):
            return False
        if actor.role == "admin":
            return True
        if actor.role != "collection" or not actor.principal_id or actor.username != "collection:" + actor.principal_id:
            return False
        item = self.read()["accounts"].get(actor.principal_id)
        if not item or item.get("archived") or item.get("enabled") is not True:
            return False
        # Read current grants on every decision, including background schedule checks.
        try:
            grants = [Grant.model_validate(g) for g in item["grants"]]
        except (ValueError, TypeError, KeyError):
            return False
        return any(g.permission == permission and g.kind == kind and ("*" in g.ids or identifier in g.ids)
                   for g in grants)

    def require(self, actor, permission, kind, identifier):
        if not self.allows(actor, permission, kind, identifier):
            raise HTTPException(403, "当前账户没有该采集操作或对象的权限。")

    def require_task(self, actor, permission, identifier, definition):
        """A task grant never implicitly grants access to its credential references."""
        if permission not in {"task.edit", "task.publish", "task.execute"}:
            raise ValueError("无效的任务权限。")
        self.require(actor, permission, "tasks", identifier)
        checked = TaskDefinition.model_validate(definition)
        source = checked.source
        if source.kind == "dingtalk.attendance":
            self.require(actor, "source.use", "applications", source.application_ref)
        elif source.kind == "database.reader":
            self.require(actor, "source.use", "databases", source.connection_ref)
        else:
            raise HTTPException(403, "未知来源不允许使用凭据。")
        self.require(actor, "target.use", "targets", checked.sink.connection_ref)

    def require_source(self, actor, source):
        from pydantic import TypeAdapter

        from .contracts import Source
        source = TypeAdapter(Source).validate_python(source)
        kind, identifier = (("applications", source.application_ref) if source.kind == "dingtalk.attendance"
                            else ("databases", source.connection_ref))
        self.require(actor, "source.use", kind, identifier)

    def require_create_task(self, actor):
        if isinstance(actor, Session) and actor.role == "admin":
            return
        item = self.read()["accounts"].get(getattr(actor, "principal_id", None))
        if (not isinstance(actor, Session) or actor.role != "collection" or not item
                or actor.username != "collection:" + actor.principal_id
                or item.get("enabled") is not True or item.get("archived")):
            raise HTTPException(403, "当前账户没有创建采集任务的权限。")
        try:
            allowed = any(g.permission == "task.edit" and g.kind == "tasks" and g.ids == ["*"]
                          for g in (Grant.model_validate(v) for v in item["grants"]))
        except (ValueError, TypeError, KeyError):
            allowed = False
        if not allowed:
            raise HTTPException(403, "创建新任务须明确授予全部任务编辑权限。")
