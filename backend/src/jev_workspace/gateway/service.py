"""Native gateway operations, isolated from integration task models."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
import time
import uuid

from .access import AccessController
from .arrays import array_lengths, decode_array_values
from .database import DatabaseRunner
from .models import AccessPolicyInput, EndpointInput
from .native_features import ResponseCache
from .sql import GatewayError, compile_endpoint_sql
from .storage import GatewayStore


def safe_object(value):
    return {k: v for k, v in value.items() if k not in {"password_encrypted", "secret_digest", "password_hash"}}


class GatewayService:
    def __init__(self, settings):
        from jev_workspace.data_management import paths
        if settings.storage_engine == "sqlite":
            self.store = GatewayStore(paths(settings.root)["gateway"])
        else:
            from jev_workspace.db_drivers import runtime_storage_config

            storage = runtime_storage_config()
            self.store = GatewayStore(
                paths(settings.root)["gateway"],
                engine=settings.storage_engine,
                external_config=storage,
            )
        from jev_workspace.security import IdentityStore, JwtAuth
        self.auth = JwtAuth(IdentityStore(settings.root), lifetime=settings.session_seconds, gateway=lambda: self)
        self.runner = DatabaseRunner(settings.root, settings.is_development, settings.gateway_allow_writes)
        self.access = AccessController()
        self.cache = ResponseCache()
        self._failure_counts = {}
        self._failure_lock = threading.Lock()
        self._access_policy = self.access_policy()
        self.settings = settings

    def bootstrap(self):
        from .actions import CATALOG
        return {"sources": [safe_object(x) | {"password_saved": bool(x.get("password_encrypted"))} for x in self.store.list("sources")],
                "endpoints": self.store.list("endpoints"), "groups": self.store.list("groups"),
                "apps": [safe_object(x) | {"username": "gateway:" + x["id"], "password_configured": bool(x.get("password_hash"))} for x in self.store.list("apps")],
                "alerts": self.store.list("alerts")[:100],
                "access_policy": self._access_policy,
                "module_actions": list(CATALOG),
                "module_action_conflicts": [safe_object(x) for x in self.store.list("endpoints") if x.get("path", "").startswith("modules/")],
                "capabilities": {"sqlite": self.settings.is_development, "writes": self.settings.gateway_allow_writes,
                    "array_parameters": True, "array_max_items": 100, "array_total_items": 500, "array_binding_limit": 900, "multiple_queries": True, "max_query_statements": 8, "query_timeout_seconds": 10, "concurrency": 4, "sql_syntax": ":name",
                    "mysql": True, "dynamic_conditions": True, "structured_transform": True,
                    "response_cache": self.cache.status(), "bounded_alerts": 100,
                    "access_policy": True, "rate_limit_scope": "single_process", "rate_limit_restart": "reset"}}

    def access_policy(self):
        try:
            return self.store.get("settings", "access-policy")
        except GatewayError as error:
            if error.status != 404:
                raise
            return {"id": "access-policy", "enabled": False, "allow_cidrs": [],
                    "deny_cidrs": [], "version": 0, "updated_at": ""}

    def save_access_policy(self, model: AccessPolicyInput):
        saved = self.store.save_named(
            "settings",
            "access-policy",
            model.model_dump(exclude={"version"}),
            model.version,
        )
        self._access_policy = saved
        return saved

    def check_client_ip(self, client_ip: str):
        self.access.check_ip(self._access_policy, client_ip)

    def source_configuration(self, model, key=None):
        value = model.model_dump(exclude={"password", "version"})
        old = self.store.get("sources", key) if key else {}
        if key and model.version != old["version"]:
            raise GatewayError("数据源已变化，请刷新后重试。", 409, "version_conflict")
        if model.driver == "sqlite":
            if not self.settings.is_development or not re.fullmatch(r"[A-Za-z0-9_-]+\.(?:db|sqlite|sqlite3)", model.database):
                raise GatewayError("验证数据库仅限开发环境，填写 sandbox 中的数据库文件名。")
            value.update(host="", username="", password_encrypted="", tls_ca="")
        else:
            if not model.host or not model.username:
                raise GatewayError("数据库主机和用户名必填。")
            if model.driver == "mysql" and not model.tls_ca:
                raise GatewayError("MySQL生产数据源必须配置TLS CA证书路径。")
            from jev_workspace.core.kingdee.source_reader import protect_secret
            encrypted = protect_secret(model.password) if model.password else old.get("password_encrypted", "")
            if not encrypted:
                raise GatewayError("首次保存生产数据源需要密码。")
            value["password_encrypted"] = encrypted
        return value

    def test_source_draft(self, model, key=None):
        return self.runner.test(self.source_configuration(model, key))

    def save_source(self, model, key=None):
        value = self.source_configuration(model, key)
        saved = self.store.save("sources", value, key, model.version)
        self.cache.clear()
        return safe_object(saved) | {"password_saved": bool(saved.get("password_encrypted"))}

    def validate_endpoint(self, model):
        if model.path.startswith("modules/"):
            raise GatewayError("modules/为内置业务动作保留路径，SQL接口不能占用。", 422, "reserved_path")
        value = model.model_dump(exclude={"version"})
        source = self.store.get("sources", model.source_id)
        self.store.get("groups", model.group_id)
        condition_names = {item.parameter for item in model.conditions}
        specs = {item.name: item for item in model.parameters}
        for condition in model.conditions:
            spec = specs.get(condition.parameter)
            if spec is None:
                raise GatewayError("动态条件参数必须先存在于请求参数定义中。", 422, "invalid_condition")
            if condition.operator in {"IN", "NOT IN"} and not spec.type.startswith("array_"):
                raise GatewayError("IN / NOT IN动态条件必须使用数组参数。", 422, "invalid_condition")
            if condition.operator not in {"IN", "NOT IN"} and spec.type.startswith("array_"):
                raise GatewayError("数组参数的动态条件只支持IN / NOT IN。", 422, "invalid_condition")
            if condition.operator == "LIKE" and spec.type != "string":
                raise GatewayError("LIKE动态条件只支持文本参数。", 422, "invalid_condition")
        plan = compile_endpoint_sql(
            model.sql,
            source["driver"],
            model.mode,
            multiple_queries=model.multiple_queries,
            array_lengths=array_lengths(value["parameters"]),
            conditions=value["conditions"],
            active_names=condition_names,
        )
        provided = [p.name for p in model.parameters]
        if len(provided) != len(set(provided)) or set(provided) != set(plan.names):
            raise GatewayError("参数定义必须与 SQL 中的 :参数 一一对应；请先解析参数。")
        if model.mode == "command":
            if model.method != "POST":
                raise GatewayError("写入接口必须使用 POST。")
            if not self.settings.gateway_allow_writes or not source.get("allow_writes"):
                raise GatewayError("写入未启用，请先检查网关和数据源写入开关。", 403, "write_disabled")
        value["source_version"] = source["version"]
        return value

    def save_endpoint(self, model, key=None):
        with self.store.lock:
            value = self.validate_endpoint(model) | {"enabled": False}
            saved = self.store.save("endpoints", value, key, model.version)
            self.cache.clear()
            return saved

    def toggle(self, key, model):
        with self.store.lock:
            old = self.store.get("endpoints", key)
            if old["version"] != model.version:
                raise GatewayError("配置已变化，请刷新。", 409, "version_conflict")
            if model.enabled:
                config = EndpointInput.model_validate({k: v for k, v in old.items() if k in EndpointInput.model_fields})
                old.update(self.validate_endpoint(config))
            saved = self.store.save("endpoints", old | {"enabled": model.enabled}, key, model.version)
            self.cache.clear()
            return saved

    def acknowledge_alert(self, key, version):
        return self.store.acknowledge_alert(key, version)

    def save_app(self, model, key=None):
        for group in model.groups:
            self.store.get("groups", group)
        from jev_workspace.security import hash_password
        value = model.model_dump(exclude={"version", "password"})
        old = self.store.get("apps", key) if key else {}
        if not key and not model.password:
            raise GatewayError("请设置应用登录密码（至少8位，含大小写、数字和符号）。", 422)
        value["password_hash"] = hash_password(model.password) if model.password else old.get("password_hash", "")
        value["password_version"] = int(old.get("password_version", 0)) + (1 if model.password else 0)
        saved = self.store.save("apps", value, key, model.version)
        self.access.reset(saved["id"])
        return safe_object(saved) | {"username": "gateway:" + saved["id"], "password_configured": bool(saved["password_hash"])}

    def rotate_app(self, key, version, password, confirmation):
        from jev_workspace.security import hash_password
        if password != confirmation:
            raise GatewayError("两次输入的新密码不一致。", 422)
        old = self.store.get("apps", key)
        old.pop("secret_digest", None)
        old["password_hash"] = hash_password(password)
        old["password_version"] = int(old.get("password_version", 0)) + 1
        saved = self.store.save("apps", old, key, version)
        self.access.reset(key)
        return safe_object(saved) | {"username": "gateway:" + key, "password_configured": True}

    def authorize(self, endpoint, authorization):
        # Even historical public endpoints require JWT; private controls group ACL, not authentication.
        scheme, _, token = authorization.partition(" ")
        current = self.auth.get(token) if scheme.lower() == "bearer" else None
        if current is None:
            raise GatewayError("请使用用户名和密码登录，携带Bearer JWT。", 401, "unauthorized")
        if current.role == "admin":
            return current.username, None
        if current.role != "gateway" or not current.app_id:
            raise GatewayError("账户无网关权限。", 403, "forbidden")
        app = self.store.get("apps", current.app_id)
        if endpoint["private"] and endpoint["group_id"] not in app["groups"]:
            raise GatewayError("应用无权访问此接口分组。", 403, "forbidden")
        return current.app_id, app

    def _execution_health(self, endpoint, status, code):
        path = endpoint["path"]
        threshold = int(endpoint.get("failure_alert_threshold", 0) or 0)
        with self._failure_lock:
            if status < 400:
                self._failure_counts.pop(path, None)
                return
            count = self._failure_counts.get(path, 0) + 1
            self._failure_counts[path] = count
        if threshold and count == threshold:
            self.store.record_alert(path, status, code, count)

    def execute_logged(self, endpoint, values, caller="admin-preview", *, audit=None, request_format=None, use_cache=False):
        started, trace = time.monotonic(), audit["trace_id"] if audit is not None else uuid.uuid4().hex
        status, code, count = 200, "ok", 0
        try:
            source = self.store.get("sources", endpoint["source_id"])
            if endpoint.get("source_version") != source["version"]:
                raise GatewayError("数据源已修改，请重新保存并上线接口。", 409, "source_changed")
            values = decode_array_values(endpoint.get("parameters", []), values, request_format)
            ttl = int(endpoint.get("cache_ttl_seconds", 0) or 0)
            cache_key = self.cache.key(endpoint, values) if use_cache and ttl and endpoint["mode"] == "query" else None
            result = self.cache.get(cache_key) if cache_key else None
            cache_hit = result is not None
            if result is None:
                result = self.runner.execute(source, endpoint, values)
                if cache_key:
                    self.cache.put(cache_key, result, ttl)
            count = result["row_count"]
            response = result | {
                "trace_id": trace,
                "duration_ms": round((time.monotonic() - started) * 1000),
            }
            if cache_key:
                response["cache_hit"] = cache_hit
            return response
        except GatewayError as error:
            status, code = error.status, error.code
            raise
        except Exception:
            status, code = 500, "execution_error"
            raise
        finally:
            elapsed = round((time.monotonic() - started) * 1000)
            if audit is not None:
                audit.update(row_count=count, execution_status=status, caller=caller)
            self.store.log(endpoint["path"], caller, status, elapsed, count, trace, code,
                           client_ip=audit["client_ip"] if audit is not None else "",
                           method=audit["method"] if audit is not None else "",
                           scope="http" if audit is not None else "preview" if caller=="admin-preview" else "execution",
                           execution_status=status, execution_duration_ms=elapsed, merge_trace=audit is not None)
            self._execution_health(endpoint, status, code)

    def preview(self, model):
        endpoint = self.validate_endpoint(model.endpoint)
        if endpoint["mode"] == "command" and not model.confirm_write:
            raise GatewayError("运行写入 SQL 会真实提交，请明确确认。", 409, "confirm_write")
        return self.execute_logged(endpoint, model.values)

    def invoke(self, path, method, values, authorization, *, request_format=None, audit=None):
        started = time.monotonic()
        endpoint = next((x for x in self.store.list("endpoints") if x["path"] == path and x["enabled"]), None)
        try:
            if not endpoint:
                raise GatewayError("接口不存在或尚未上线。", 404, "not_found")
            if endpoint["method"] != method:
                raise GatewayError("HTTP 方法不匹配。", 405, "method_not_allowed")
            caller, app = self.authorize(endpoint, authorization)
            if audit is not None:
                audit["caller"] = caller
            if app is not None:
                self.access.check_rate(app)
            if method == "POST" and request_format is not None and endpoint.get("request_format", "json") != request_format:
                raise GatewayError("Content-Type与接口配置不一致。", 415, "unsupported_media_type")
        except GatewayError as error:
            if audit is None:
                self.store.log(path, "unverified", error.status, round((time.monotonic() - started) * 1000), 0, uuid.uuid4().hex, error.code)
            raise
        return self.execute_logged(endpoint, values, caller, audit=audit, request_format=request_format, use_cache=True)

    def export_config(self):
        items = [{k: v for k, v in row.items() if k in EndpointInput.model_fields and k != "version"} for row in self.store.list("endpoints")]
        return {"format": "jev-gateway-v1", "endpoints": items,
                "note": "仅导出接口定义，不包含连接密码、应用凭证或访问策略；访问策略由JEV完整数据库备份覆盖。通过页面导入时须显式映射当前数据源和分组，导入后均未上线。"}

    def import_config(self, model):
        # Validate the entire import first, then one atomic database transaction.
        with self.store.lock:
            values = [self.validate_endpoint(x) | {"enabled": False} for x in model.endpoints]
            paths = [x["path"] for x in values]
            existing = {x["path"] for x in self.store.list("endpoints")}
            if len(paths) != len(set(paths)) or set(paths) & existing:
                raise GatewayError("导入路径重复或已存在；未导入任何接口。", 409)
            from .storage import now
            with self.store.connection() as db:
                for value in values:
                    key = uuid.uuid4().hex[:16]
                    self.store._put(db, "endpoints", key, value | {"id": key, "version": 1, "updated_at": now()})
                db.commit()
        return {"imported": len(values)}


    def preflight_import(self, model):
        # Explicit mapping even when foreign IDs happen to match local IDs.
        with self.store.lock:
            sources = {x.source_id for x in model.payload.endpoints}
            groups = {x.group_id for x in model.payload.endpoints}
            if set(model.source_map) != sources or set(model.group_map) != groups:
                raise GatewayError("请显式映射文件中的全部数据源和分组，不允许多余映射。", 422)
            mapped, rows, refs = [], [], []
            existing = {x["path"] for x in self.store.list("endpoints")}
            paths = set()
            for i, item in enumerate(model.payload.endpoints):
                value = item.model_copy(update={"source_id": model.source_map[item.source_id],
                    "group_id": model.group_map[item.group_id], "version": None})
                errors = []
                if value.path in paths or value.path in existing:
                    errors.append("路径重复或已存在，请修改文件中的路径后重新导入。")
                paths.add(value.path)
                try:
                    self.validate_endpoint(value)
                    refs.append([self.store.get("sources", value.source_id)["version"],
                                 self.store.get("groups", value.group_id)["version"]])
                except GatewayError as exc:
                    errors.append(exc.message)
                    refs.append(None)
                mapped.append(value)
                rows.append({"index": i + 1, "name": value.name, "path": value.path,
                    "source_id": value.source_id, "group_id": value.group_id, "errors": errors})
            token_data = [model.model_dump(exclude={"preview_token"}), refs, rows]
            token = hashlib.sha256(json.dumps(token_data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            return {"valid": all(not row["errors"] for row in rows), "items": rows,
                    "preview_token": token, "count": len(rows)}

    def commit_import(self, model):
        with self.store.lock:
            preview = self.preflight_import(model)
            if not model.preview_token or not hmac.compare_digest(model.preview_token, preview["preview_token"]):
                raise GatewayError("预检结果已过期或映射已变化，请重新预检；未导入任何接口。", 409, "stale_preview")
            if not preview["valid"]:
                raise GatewayError("预检存在错误；未导入任何接口。", 409, "import_conflict")
            from .models import ImportInput
            endpoints = [x.model_copy(update={"source_id": model.source_map[x.source_id],
                "group_id": model.group_map[x.group_id], "version": None}) for x in model.payload.endpoints]
            return self.import_config(ImportInput(format="jev-gateway-v1", endpoints=endpoints))
