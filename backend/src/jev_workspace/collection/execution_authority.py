"""Persisted collection actors and cooperative permission-revocation boundaries."""
from threading import Event
from time import monotonic

from fastapi import HTTPException

from ..security import Session
from .principals import Principals


class CollectionAuthorizationError(ValueError):
    def __init__(self):
        super().__init__("采集账户已停用或操作/来源/目标权限已撤销；请核对授权后重新启动。")


def actor_binding(actor):
    if actor is None:
        return None  # Historical host-managed jobs, never a request-body default.
    if not isinstance(actor, Session) or actor.role not in {"admin", "collection"}:
        raise CollectionAuthorizationError()
    binding = {"role": actor.role, "username": actor.username}
    if actor.role == "collection":
        if not actor.principal_id or actor.username != "collection:" + actor.principal_id:
            raise CollectionAuthorizationError()
        binding["principal_id"] = actor.principal_id
    return binding


def resolve_binding(binding):
    if binding is None:
        return None
    if not isinstance(binding, dict) or not isinstance(binding.get("username"), str):
        raise CollectionAuthorizationError()
    if binding.get("role") == "admin" and set(binding) == {"role", "username"}:
        return Session("", 0, binding["username"], "admin")
    if (binding.get("role") == "collection" and set(binding) == {"role", "username", "principal_id"}
            and isinstance(binding["principal_id"], str)
            and binding["username"] == "collection:" + binding["principal_id"]):
        return Session("", 0, binding["username"], "collection", principal_id=binding["principal_id"])
    raise CollectionAuthorizationError()


def require_execution(store, binding, identifier, definition, permission="task.execute"):
    actor = resolve_binding(binding)
    if actor is None:
        return
    try:
        Principals(store).require_task(actor, permission, identifier, definition)
    except (HTTPException, ValueError, TypeError, KeyError):
        raise CollectionAuthorizationError() from None


class AuthorizedCancellation:
    """Event-compatible cancellation; never forcibly interrupts an in-flight commit.

    Recheck before each adapter boundary and during waits. Infrastructure errors
    also stop acquisition instead of granting access when authority is unavailable.
    """
    def __init__(self, check):
        self._event = Event()
        self._check = check
        self.revoked = False

    def set(self):
        self._event.set()

    def is_set(self):
        if self._event.is_set():
            return True
        try:
            self._check()
        except Exception:  # noqa: BLE001 - loss of permission authority fails closed
            self.revoked = True
            self._event.set()
        return self._event.is_set()

    def wait(self, timeout=None):
        deadline = None if timeout is None else monotonic() + timeout
        while not self.is_set():
            remaining = .2 if deadline is None else min(.2, deadline - monotonic())
            if remaining <= 0:
                return False
            self._event.wait(remaining)
        return True
