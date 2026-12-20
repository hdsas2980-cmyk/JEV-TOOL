"""Transient DingTalk projections. Directory visibility is not employment status."""
import json

from pydantic import TypeAdapter

from ..core.integrations.dingtalk.errors import DingTalkApiError, numeric_code
from . import ding_admin_transport as api
from .ding_admin_contracts import DepartmentId, EditDepartment, UserId

_department = TypeAdapter(DepartmentId)
_user = TypeAdapter(UserId)


class UnsafeHierarchy(Exception):
    pass


class OutsideScope(Exception):
    pass


def require(condition):
    if not condition:
        raise DingTalkApiError(kind="protocol")


def department_id(value):
    require(type(value) in (str, int))
    return _department.validate_python(str(value))


def text(value):
    require(isinstance(value, str) and value.strip() and len(value) <= 256 and value.isprintable())
    return value


def department(row):
    require(isinstance(row, dict))
    result = {"department_id": department_id(row["dept_id"]), "name": text(row["name"])}
    if row.get("parent_id") not in (None, 0, "0"):
        result["parent_id"] = department_id(row["parent_id"])
    return result


def user(row):
    require(isinstance(row, dict))
    result = {"user_id": _user.validate_python(row["userid"]), "name": text(row["name"]),
              "employment_status": "unknown"}
    if "active" in row:
        require(type(row["active"]) is bool)
        result["activated"] = row["active"]
    return result


def page(items, cursor, more, body):
    require(type(more) is bool and len(items) <= body.size)
    if more:
        require(items and type(cursor) is int and body.cursor < cursor <= 2**63 - 1)
    return {"items": items, "has_more": more, "next_cursor": cursor if more else None}


class Directory:
    def __init__(self, client):
        self.client = client
        self.root = department_id(client.root_department_id)

    def call(self, path, payload):
        # No automatic retries, including token refresh on mutations.
        result = self.client._call("POST", path, payload, refresh_invalid_token=False)
        require(numeric_code(result.get("errcode")) == 0 and result.get("success", True) is True
                and not result.get("errorCode") and not result.get("code"))
        return result

    def get_department(self, identifier):
        item = department(self.call(api.DEPARTMENT, {"dept_id": int(identifier)})["result"])
        require(item["department_id"] == identifier)
        return item

    def check_scope(self, identifier, item=None):
        # A configured subtree is narrower than the provider's app permissions.
        if self.root == "1":
            return
        seen = set()
        while identifier != self.root:
            if identifier in seen or len(seen) >= 16 or identifier == "1":
                raise OutsideScope()
            seen.add(identifier)
            identifier = (item or self.get_department(identifier)).get("parent_id")
            if not identifier:
                raise OutsideScope()
            item = None

    def detail(self, identifier):
        item = self.get_department(identifier)
        self.check_scope(identifier, item)
        if identifier == self.root:
            item.pop("parent_id", None)
        return item

    def person(self, identifier, *, membership=None):
        raw = self.call(api.USER, {"userid": identifier})["result"]
        item = user(raw)
        require(item["user_id"] == identifier)
        ids = raw.get("dept_id_list")
        # The official schema is Number[], but its response example serializes
        # that array as JSON text. Accept only a complete, bounded array either way.
        if isinstance(ids, str):
            require(len(ids) <= 4096)
            ids = json.loads(ids)
        require(isinstance(ids, list) and 1 <= len(ids) <= 100)
        item["department_ids"] = [department_id(d) for d in ids]
        require(len(set(item["department_ids"])) == len(ids))
        for dept in item["department_ids"]:
            if membership is None:
                self.check_scope(dept)
            else:
                self.trace(dept, membership)
        for key in ("title", "job_number"):
            if raw.get(key):
                item[key] = text(raw[key])
        return item

    def employment(self, action, body):
        if self.root != "1":
            # HR pages contain IDs, not department membership. Never infer scope.
            raise OutsideScope()
        if action == "employment/onjob":
            response = self.call(api.ON_JOB, {"offset": body.cursor, "size": body.size, "status_list": "2,3,5,-1"})
            require(response.get("success") is True)
            data = response["result"]
            ids, cursor = data["data_list"], data.get("next_cursor")
            more = cursor is not None
        else:
            token = self.client._request_transport("POST", api.OAUTH, {
                "appKey": self.client.app_key, "appSecret": self.client.app_secret})
            require(isinstance(token.get("accessToken"), str) and token["accessToken"].strip() and not token.get("code"))
            data = self.client._request_transport("GET", api.DISMISSED, {
                "accessToken": token["accessToken"], "nextToken": body.cursor, "maxResults": body.size})
            require(not data.get("code") and not data.get("errcode"))
            ids, cursor, more = data["userIdList"], data.get("nextToken"), data["hasMore"]
        require(isinstance(ids, list) and len(ids) <= body.size)
        items = [{"user_id": _user.validate_python(uid)} for uid in ids]
        require(len(set(ids)) == len(ids))
        return {"evidence": action.split("/")[1], **page(items, cursor, more, body)}

    def query(self, action, body):
        if action == "organization":
            return {"root": self.detail(self.root)}
        if action == "departments/get":
            return {"department": self.detail(body.department_id)}
        if action == "users/get":
            return {"user": self.person(body.user_id)}
        if action in {"employment/onjob", "employment/dismissed"}:
            return self.employment(action, body)
        self.check_scope(body.department_id)
        payload = {"dept_id": int(body.department_id)}
        if action == "departments/list":
            rows = self.call(api.CHILDREN, payload)["result"]
            require(isinstance(rows, list) and len(rows) <= 1000)
            items = [department(row) for row in rows]
            require(all(i.get("parent_id") == body.department_id and i["department_id"] != body.department_id for i in items))
            require(len({i["department_id"] for i in items}) == len(items))
            return {"items": items}
        require(action == "users/list")
        result = self.call(api.MEMBERS, {**payload, "cursor": body.cursor, "size": body.size})["result"]
        rows = result["list"]
        require(isinstance(rows, list) and len(rows) <= body.size)
        items = [user(row) for row in rows]
        require(len({i["user_id"] for i in items}) == len(items))
        return page(items, result.get("next_cursor"), result["has_more"], body)

    def trace(self, identifier, tree, *, forbidden=None):
        """Prove every edge, including for a tenant-root application. Cache only within one row."""
        seen = set()
        while True:
            if identifier == forbidden or identifier in seen:
                raise UnsafeHierarchy()
            if not identifier or len(seen) > 16 or (identifier == "1" and self.root != "1"):
                raise OutsideScope()
            if identifier not in tree:
                tree[identifier] = self.get_department(identifier)
            if identifier == self.root:
                return
            seen.add(identifier)
            identifier = tree[identifier].get("parent_id")

    def snapshot(self, row, moving=frozenset()):
        tree = {}
        if isinstance(row, EditDepartment):
            if row.department_id in {"1", self.root}:
                raise OutsideScope()
            parent = row.changes.parent_id
            if not parent:
                return self.detail(row.department_id)
            self.trace(row.department_id, tree)
            item = tree[row.department_id]
            self.trace(parent, tree, forbidden=row.department_id)
            # Never rely on the outcome of another move. This also rejects cycles
            # spanning multiple rows, including through unmodified descendants.
            if (moving - {row.department_id}).intersection(tree):
                raise UnsafeHierarchy()
        else:
            if not row.changes.department_ids:
                return self.person(row.user_id)
            item = self.person(row.user_id, membership=tree)
            for dept in row.changes.department_ids:
                self.trace(dept, tree)
            if moving.intersection(tree):
                raise UnsafeHierarchy()
        # Hash the projected paths as well as the target. A moved/renamed ancestor
        # invalidates the preview, even if it remains in the authorized subtree.
        return {**item, "_scope": tree}

    def update(self, row):
        changes = row.changes.model_dump(exclude_unset=True)
        if isinstance(row, EditDepartment):
            if "parent_id" in changes:
                changes["parent_id"] = int(changes["parent_id"])
            self.call(api.DEPARTMENT_UPDATE, {"dept_id": int(row.department_id), **changes})
        else:
            if "department_ids" in changes:
                changes["dept_id_list"] = ",".join(changes.pop("department_ids"))
            self.call(api.USER_UPDATE, {"userid": row.user_id, **changes})
