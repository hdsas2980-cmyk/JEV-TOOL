"""NX directory batches: compare previews, claim once, never retry uncertain writes."""
import hashlib
import json
import secrets
import time
from copy import deepcopy
from threading import Lock

from fastapi import HTTPException

from ..core.integrations.dingtalk.basic import DingTalkCancelled
from ..core.integrations.dingtalk.errors import DingTalkApiError
from .activity import activity
from .ding_admin_contracts import EditDepartment, Preview
from .ding_admin_directory import Directory, OutsideScope, UnsafeHierarchy
from .ding_admin_transport import AdminTransport, Deadline
from .execution_authority import actor_binding
from .principals import Principals
from .repository import CollectionConflict

PREFIX = "gateway-ding-admin-v1:"
TTL = 300
_structure_lock = Lock()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def receipt(record):
    result = {k: record[k] for k in ("request_id", "status", "expires_at", "rows", "updated_at")}
    if result["status"] == "previewed" and time.time() >= result["expires_at"]:
        result["status"] = "expired"
    if result["status"] == "running" and time.time() - result["updated_at"] > 120:
        result["status"] = "uncertain"
    return result


def save(store, key, previous, current):
    try:
        store.compare_and_put_setting(key, previous, current)
    except ValueError:
        raise CollectionConflict("批次状态已变化，请查询原回执，不要重新投递。") from None


def failure(error, *, sent=False):
    if isinstance(error, DingTalkApiError):
        # Only an explicit business rejection is definite. Never include provider text.
        if sent and (error.code is None or error.code <= 0 or error.kind == "protocol"):
            return {"status": "uncertain", "code": "verify_provider"}
        return {"status": "failed", "code": "dingtalk_" + error.kind, "provider_code": error.code}
    if sent:
        return {"status": "uncertain", "code": "verify_provider"}
    code = "invalid_response"
    if isinstance(error, (HTTPException, OutsideScope)):
        code = "forbidden"
    elif isinstance(error, UnsafeHierarchy):
        code = "unsafe_hierarchy"
    elif isinstance(error, CollectionConflict):
        code = "changed"
    elif isinstance(error, DingTalkCancelled):
        code = "deadline"
    return {"status": "failed", "code": code}


def preview_diff(row, snapshot):
    changes = row.changes.model_dump(exclude_unset=True)
    diff = {"row_id": row.row_id, "before": {key: snapshot.get(key) for key in changes}, "after": changes}
    if "department_ids" in changes:
        old, new = snapshot["department_ids"], changes["department_ids"]
        diff["department_change"] = {
            "mode": "replace_all", "retained": [i for i in old if i in new],
            "added": [i for i in new if i not in old], "removed": [i for i in old if i not in new],
            "warning": "完整替换所属部门，未列出的兼职部门将移出；不会删除人员。",
        }
    elif "parent_id" in changes:
        diff["department_change"] = {"mode": "move_subtree", "warning": "调整上级将影响整个部门子树。"}
    if "_scope" in snapshot:
        ids = ([*snapshot["department_ids"], *changes["department_ids"]] if "department_ids" in changes
               else [row.department_id, snapshot["parent_id"], changes["parent_id"]])
        diff["department_names"] = {i: snapshot["_scope"][i]["name"] for i in ids}
    return diff


class Operation:
    def __init__(self, service, actor, action, body, session_valid, writes_enabled):
        self.service, self.actor, self.action, self.body = service, actor, action, body
        self.session_valid, self.writes_enabled = session_valid, writes_enabled
        self.store = service.store
        self.ref = body.application_ref
        self.principals = Principals(service.store)
        self.batch = action.startswith("batch/")
        self.moving = {r.department_id for r in getattr(body, "rows", ())
                       if isinstance(r, EditDepartment) and r.changes.parent_id}
        self.sent = False

    def authorize(self):
        if not self.session_valid():
            raise HTTPException(401, "登录已失效。")
        self.principals.require(self.actor, "source.use", "applications", self.ref)
        self.principals.require(self.actor, "dingtalk.write" if self.batch else "dingtalk.read", "applications", self.ref)
        if isinstance(self.body, Preview) and self.body.changes_structure:
            self.principals.require(self.actor, "dingtalk.read", "applications", self.ref)

    def verify(self):
        self.authorize()
        if self.service.resources.read().get("applications", {}).get(self.ref) != self.application:
            raise CollectionConflict("应用配置已变化，请重新核对。")

    def before_write(self):
        self.verify()
        if not self.writes_enabled():
            raise HTTPException(403, "网关受控写入未启用。")
        self.sent = True

    def execute(self):
        with activity.work("collection"):
            self.authorize()
            if self.batch:
                key = PREFIX + digest([actor_binding(self.actor), self.ref, self.body.request_id])[:40]
                previous = self.store.setting(key)
                if self.action == "batch/status":
                    if not previous:
                        raise HTTPException(404, "批次不存在。")
                    return receipt(previous)
                fingerprint = digest(self.body.model_dump(exclude={"confirm", "preview_token"}, exclude_unset=True))
                if previous and previous["fingerprint"] != fingerprint:
                    raise CollectionConflict("同一请求编号不能更换批次内容。")
                if self.action == "batch/confirm":
                    if not previous or not secrets.compare_digest(previous["token_hash"], digest(self.body.preview_token)):
                        raise CollectionConflict("预览不存在或确认凭证不匹配。")
                    if previous["status"] != "previewed":
                        return receipt(previous)
                    if time.time() >= previous["expires_at"]:
                        raise CollectionConflict("预览已过期。")
                    if not self.writes_enabled():
                        raise HTTPException(403, "网关受控写入未启用。")
                elif previous and previous["status"] != "previewed":
                    raise CollectionConflict("该请求已确认，请查询原回执。")
            state = self.service.resources.read()
            self.application = state.get("applications", {}).get(self.ref)
            if not self.application or self.application.get("archived") or self.application.get("enabled") is False:
                raise HTTPException(404, "应用不可用。")
            self.deadline = Deadline(60 if self.batch else 10)
            transport = AdminTransport(self.deadline, self.before_write if self.action == "batch/confirm" else None)
            client = self.service.resources.application_client(self.ref, state=state, transport=transport, cancel_event=self.deadline)
            self.directory = Directory(client)
            if not self.batch:
                result = self.directory.query(self.action, self.body)
                self.verify()
                return result
            if self.action == "batch/preview":
                return self.preview(key, previous, fingerprint)
            if previous["application_hash"] != digest(self.application):
                raise CollectionConflict("应用配置已变化，不能使用旧预览。")
            if not self.body.changes_structure:
                return self.confirm(key, previous)
            # In one service process, two independently valid previews must not
            # concurrently reparent A below B and B below A before either recheck.
            if not _structure_lock.acquire(blocking=False):
                raise CollectionConflict("正在调整组织归属，请核对批次状态后重新预览。")
            try:
                return self.confirm(key, previous)
            finally:
                _structure_lock.release()

    def preview(self, key, previous, fingerprint):
        rows, snapshots, diffs = [], [], []
        for row in self.body.rows:
            self.verify()
            item = {"row_id": row.row_id, "action": row.action, "fields": sorted(row.changes.model_fields_set)}
            try:
                snapshot = self.directory.snapshot(row, self.moving)
                diffs.append(preview_diff(row, snapshot))
                snapshots.append(digest(snapshot))
                item["status"] = "ready"
            except (DingTalkApiError, DingTalkCancelled, OutsideScope, UnsafeHierarchy, ValueError, TypeError, KeyError) as error:
                item.update(failure(error))
            rows.append(item)
        self.verify()
        if len(snapshots) != len(rows):
            return {"request_id": self.body.request_id, "status": "blocked", "rows": rows}
        token = secrets.token_hex(32)
        now = int(time.time())
        record = {"request_id": self.body.request_id, "status": "previewed", "expires_at": now + TTL,
                  "updated_at": now, "rows": rows, "token_hash": digest(token), "snapshots": snapshots,
                  "fingerprint": fingerprint, "application_hash": digest(self.application)}
        save(self.store, key, previous, record)
        result = {**receipt(record), "preview_token": token}
        # Never persist the directory values or expose them to a write-only delegate.
        if self.principals.allows(self.actor, "dingtalk.read", "applications", self.ref):
            result["diffs"] = diffs
        return result

    def confirm(self, key, previous):
        record = deepcopy(previous)
        record.update(status="running", updated_at=int(time.time()))
        for item in record["rows"]:
            item["status"] = "pending"
        save(self.store, key, previous, record)  # Exactly one consumer, also across processes.
        stop = False
        for index, row in enumerate(self.body.rows):
            previous = deepcopy(record)
            item = record["rows"][index]
            self.sent = False
            try:
                self.verify()
                if digest(self.directory.snapshot(row, self.moving)) != record["snapshots"][index]:
                    raise CollectionConflict("目标已变化。")
                # Conservative persistent marker: a crash after dispatch is never a retry signal.
                item["status"] = "uncertain"
                record["updated_at"] = int(time.time())
                save(self.store, key, previous, record)
                previous = deepcopy(record)
                self.directory.update(row)
                item["status"] = "succeeded"
            except Exception as error:  # noqa: BLE001 - never replay or leak an ambiguous provider failure.
                item.update(failure(error, sent=self.sent))
                stop = (item["status"] == "uncertain" or isinstance(error, (HTTPException, DingTalkCancelled))
                        or isinstance(error, DingTalkApiError) and error.kind in {"rate_limit", "quota", "token", "auth", "permission"})
            record["updated_at"] = int(time.time())
            save(self.store, key, previous, record)
            if stop:
                break
        previous = deepcopy(record)
        for pending in record["rows"]:
            if pending["status"] == "pending":
                pending["status"] = "skipped"
        statuses = {r["status"] for r in record["rows"]}
        record["status"] = ("uncertain" if "uncertain" in statuses else "succeeded" if statuses == {"succeeded"}
                            else "partial" if "succeeded" in statuses else "failed")
        record["updated_at"] = int(time.time())
        save(self.store, key, previous, record)
        return receipt(record)
