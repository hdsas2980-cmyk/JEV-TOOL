"""Explicit, paged personnel discovery. No address-book cache or raw payload storage."""
import time
from threading import Lock

from pydantic import Field

from .activity import activity
from .contracts import Contract, Ref
from .dingtalk_transport import CollectionTransport
from .repository import CollectionConflict

_lock = Lock()


class PeopleRequest(Contract):
    expected_revision: int = Field(ge=0, strict=True)
    application_ref: Ref
    department_id: str | None = Field(default=None, pattern=r"^[0-9]{1,20}$")
    cursor: int = Field(default=0, ge=0, le=2**63-1, strict=True)
    confirm: bool = Field(default=False, strict=True)


class PeopleTransport(CollectionTransport):
    def __init__(self):
        super().__init__()
        self.deadline = time.monotonic() + 20
        self.calls = 0

    def __call__(self, method, path, payload, timeout):
        self.calls += 1
        remaining = self.deadline - time.monotonic()
        if self.calls > 4 or remaining <= 0 or path == "/attendance/list":
            raise ValueError("人员发现已达到本次读取上限。")
        return super().__call__(method, path, payload, min(timeout, remaining))


def discover(resources, body):
    if not body.confirm:
        raise ValueError("请确认读取当前应用授权范围内的部门和人员；只用于选择，不保存通讯录。")
    if not _lock.acquire(blocking=False):
        raise CollectionConflict("正在读取人员，请稍后重试。")
    try:
        with activity.work("collection"):
            if resources.read()["revision"] != body.expected_revision:
                raise CollectionConflict("应用配置已变化，请重新打开人员选择。")
            client = resources.application_client(body.application_ref, transport=PeopleTransport())
            department = body.department_id or client.root_department_id
            client.max_retry = 0
            try:
                children = client._call("POST", "/topapi/v2/department/listsub", {"dept_id": int(department)}, refresh_invalid_token=False) if body.cursor == 0 else {"result": []}
                page = client._call("POST", "/topapi/v2/user/list", {"dept_id": int(department), "cursor": body.cursor, "size": 50}, refresh_invalid_token=False)
                result = page["result"]
                if not isinstance(children["result"], list) or len(children["result"]) > 1000 or not isinstance(result["list"], list) or len(result["list"]) > 50 or type(result.get("has_more", False)) is not bool:
                    raise ValueError()
                departments = [{"id": str(row["dept_id"]), "name": str(row["name"])[:200]} for row in children["result"]]
                if any(not d["id"].isascii() or not d["id"].isdecimal() or len(d["id"]) > 20 for d in departments):
                    raise ValueError()
                people = []
                for row in result["list"]:
                    identifier = row["userid"]
                    if not isinstance(identifier, str) or not identifier.strip() or len(identifier) > 128:
                        raise ValueError()
                    if row.get("active", True) is not False:
                        people.append({"id": identifier, "name": str(row.get("name") or identifier)[:200]})
                cursor = result.get("next_cursor") if result.get("has_more") else None
                if cursor is not None:
                    if isinstance(cursor, str) and cursor.isascii() and cursor.isdecimal() and len(cursor) <= 19:
                        cursor = int(cursor)
                    if type(cursor) is not int or not 0 <= cursor <= 2**63-1 or cursor == body.cursor or not result["list"]:
                        raise ValueError()
                elif result.get("has_more"):
                    raise ValueError()
            except Exception:  # noqa: BLE001 - provider errors may contain credentials or personnel
                raise ValueError("人员读取失败，请核对应用通讯录权限、部门授权范围与网络后重试。") from None
            if resources.read()["revision"] != body.expected_revision:
                raise CollectionConflict("读取期间配置已变化，人员结果已丢弃。")
            return {"department_id": department, "departments": departments, "items": people,
                    "next_cursor": cursor, "persisted": False,
                    "message": "仅返回本部门当前页姓名和人员ID；不代表完整通讯录或考勤权限。"}
    finally:
        _lock.release()
