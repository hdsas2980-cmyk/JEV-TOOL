"""Web-owned collection profiles; explicit DDL, no environment mutation."""
from copy import deepcopy
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from ..collection_store import CollectionStore, create_sql, database_name
from ..core.kingdee.source_reader import protect_secret
from .activity import collection_work
from .contracts import Contract, Ref
from .dingtalk_policy import DingTalkRequestPolicy
from .database_source import DatabaseConnection, DatabaseReader
from .repository import CollectionRepository


class Application(Contract):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    name: str = Field(min_length=1, max_length=100)
    app_key: str = Field(min_length=1, max_length=256)
    app_secret: str | None = Field(default=None, max_length=2048)
    root_department_id: str = Field(default="1", min_length=1, max_length=64, pattern=r"^[0-9]+$")
    request_policy: DingTalkRequestPolicy = Field(default_factory=DingTalkRequestPolicy)


class Target(Contract):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False, hide_input_in_errors=True)
    name: str = Field(min_length=1, max_length=100)
    engine: Literal["sqlite", "mssql", "mysql"] = "sqlite"
    database: str = Field(default="JEV_SC", min_length=1, max_length=64)
    host: str = Field(default="", max_length=253, pattern=r"^[a-zA-Z0-9_.:\-]*$")
    port: int = Field(default=0, ge=0, le=65535, strict=True)
    username: str = Field(default="", max_length=128)
    password: str | None = Field(default=None, max_length=2048)
    tls_ca: str = Field(default="", max_length=1024)
    tls_mode: Literal["verify", "local-encrypted"] = "verify"
    tls_server_name: str = Field(default="", max_length=253)

    @model_validator(mode="after")
    def connection_fields(self):
        self.database = database_name(self.database)
        from ..mssql_tls import validate_policy
        if self.engine == "mssql":
            validate_policy(self.host, self.tls_mode, self.tls_ca, self.tls_server_name)
        elif self.tls_mode != "verify" or self.tls_server_name:
            raise ValueError("仅SQL Server目标可设置证书服务器名或本机加密例外。")
        if self.engine != "sqlite" and (not self.host or not self.username):
            raise ValueError("外部采集库须填写主机和账号。")
        if self.engine == "sqlite" and (self.host or self.username or self.password or self.port or self.tls_ca):
            raise ValueError("SQLite 目标不接受外部连接参数。")
        return self


class ResourceSave(Contract):
    expected_revision: int = Field(ge=0, strict=True)
    id: Ref
    definition: Application | Target


def public_resource(item):
    result = deepcopy(item)
    secret = result.pop("protected_secret", "")
    result["secret_configured"] = bool(secret)
    return result


class Resources(CollectionRepository):
    def list(self):
        state = self.read()
        return {"revision": state["revision"], "applications": [public_resource(v) for v in state.get("applications", {}).values()],
                "targets": [public_resource(v) for v in state.get("targets", {}).values()],
                "databases": [public_resource(v) for v in state.get("databases", {}).values()]}

    def references(self, state, kind, identifier, *, published_only=False):
        from .checkpoints import checkpoint_reference
        result = []
        if not published_only:
            result.extend("checkpoint:" + item["id"] for item in state.get("checkpoints", {}).values()
                          if checkpoint_reference(item["editor"], kind) == identifier)
        for item in state["tasks"].values():
            if item.get("archived") and not item["releases"]:
                continue
            definitions = [r["definition"] for r in item["releases"]]
            if not published_only:
                definitions.append(item["draft"])
            for definition in definitions:
                ref = definition["source"].get("application_ref") if kind == "applications" else definition["source"].get("connection_ref") if kind == "databases" else definition["sink"]["connection_ref"]
                if ref == identifier:
                    result.append(item["id"])
                    break
        return result

    def save_resource(self, revision, kind, identifier, definition):
        if kind not in {"applications", "targets", "databases"}:
            raise ValueError("采集配置类型无效。")
        model = {"applications": Application, "targets": Target, "databases": DatabaseConnection}[kind]
        checked = model.model_validate(definition)
        values = checked.model_dump()
        secret = values.pop("app_secret" if kind == "applications" else "password")

        def change(state):
            if self.references(state, kind, identifier, published_only=True):
                raise ValueError("已发布任务正在引用此配置，请新增配置并重新绑定，不得静默更换。")
            existing = state.setdefault(kind, {}).get(identifier)
            if kind == "applications" and existing and "request_policy" not in checked.model_fields_set:
                values["request_policy"] = DingTalkRequestPolicy.model_validate(existing.get("request_policy", {})).model_dump()
            if not existing and any(e["kind"] == kind and e["resource_id"] == identifier for e in state.get("credential_audit", [])):
                raise ValueError("该配置标识已保留凭据审计，不能删除后复用，请使用新标识。")
            if not existing and len(state[kind]) >= 100:
                raise ValueError("采集配置数量已达上限。")
            identity_fields = ("app_key",) if kind == "applications" else ("engine", "host", "port", "username", "database", "file_path", "tls_ca", "tls_mode", "tls_server_name") if kind == "databases" else ("engine", "host", "port", "username", "database", "tls_ca", "tls_mode", "tls_server_name")
            needs_secret = kind == "applications" or (kind in {"databases", "targets"} and values["engine"] != "sqlite")
            if existing and any(values[k] != existing.get(k, "verify" if k == "tls_mode" else "JEV_SC" if kind == "targets" and k == "database" else "") for k in identity_fields) and secret is None and needs_secret:
                raise ValueError("连接身份已改变，请重新输入凭据，不复用旧密码。")
            if (secret == "" or (not existing and secret is None)) and needs_secret:
                raise ValueError("请填写应用密钥或连接密码。")
            protected = existing.get("protected_secret", "") if existing else ""
            if (kind in {"databases", "targets"} and values["engine"] == "sqlite"):
                protected = ""
            elif secret is not None:
                protected = protect_secret(secret) if secret else ""
            item = values | {"id": identifier, "revision": (existing or {}).get("revision", 0) + 1,
                             "protected_secret": protected}
            if existing and "credential_revision" in existing:
                # Once credentials are audited, ordinary editing must never bypass rotation.
                if protected != existing.get("protected_secret"):
                    raise ValueError("该配置已启用凭据修订，请通过独立轮换入口更换密码。")
                item["credential_revision"] = existing["credential_revision"]
            state[kind][identifier] = item
            if kind in {"databases", "targets"} and item["engine"] == "mssql":
                state["tls_contract"] = 1
            return public_resource(item)
        return self._change(revision, change)

    def delete_resource(self, revision, kind, identifier):
        def change(state):
            if kind == "targets" and identifier in state.get("backup_policy", {}).get("definition", {}).get("target_ids", []):
                raise ValueError("目标被配对备份计划引用，请先从备份范围移除并保存，不能直接删除。")
            if self.references(state, kind, identifier):
                raise ValueError("配置被草稿或发布版本引用，不能删除。")
            if identifier not in state.get(kind, {}):
                raise ValueError("配置不存在。")
            state.setdefault("resource_archive", {})[kind + ":" + identifier] = {"id": identifier, "name": state[kind][identifier]["name"]}
            del state[kind][identifier]
            return {"id": identifier, "deleted": True, "business_data_deleted": False}
        return self._change(revision, change)

    def target_store(self, root, identifier, *, state=None):
        item = (state if state is not None else self.read()).get("targets", {}).get(identifier)
        if not item:
            raise ValueError("采集目标配置不存在。")
        saved = {"JEV_COLLECTION_ENGINE": item["engine"], "JEV_COLLECTION_DATABASE": item.get("database", "JEV_SC")}
        for field in ("host", "port", "username", "tls_ca"):
            saved["JEV_COLLECTION_" + field.upper()] = str(item[field])
        if item["engine"] == "mssql":
            saved["JEV_COLLECTION_TLS_MODE"] = item.get("tls_mode", "verify")
            saved["JEV_COLLECTION_TLS_SERVER_NAME"] = item.get("tls_server_name", "")
        saved["JEV_COLLECTION_PASSWORD"] = protect_secret(item["protected_secret"], decrypt=True) if item["protected_secret"] else ""
        return CollectionStore(root, saved)

    def record_store(self, root, identifier, schema, *, state=None):
        from .record_store import RecordStore
        target = self.target_store(root, identifier, state=state)
        return RecordStore(target.root, target.saved, schema)

    def ddl_preview(self, root, identifier):
        state = self.read()
        sink = self.target_store(root, identifier, state=state)
        return {"revision": state["revision"], "resource_revision": state["targets"][identifier]["revision"], "target": sink.target,
                "database": sink.database, "table_sql": create_sql(sink.engine),
                "effect": "仅在指定库或表不存在时创建；现有不兼容结构报错，不覆盖；不会切换旧采集配置。",
                "initialized": False}

    def application_client(self, identifier, *, transport=None, state=None, cancel_event=None):
        from ..core.integrations.dingtalk.basic import DingTalkBasicClient
        item = (state if state is not None else self.read()).get("applications", {}).get(identifier)
        if not item or not item.get("protected_secret"):
            raise ValueError("钉钉应用未配置有效凭据。")
        if transport is None:
            from .dingtalk_transport import CollectionTransport
            transport = CollectionTransport(cancel_event=cancel_event)
        return DingTalkBasicClient(app_key=item["app_key"],
            app_secret=protect_secret(item["protected_secret"], decrypt=True),
            root_department_id=item["root_department_id"], transport=transport, cancel_event=cancel_event,
            **DingTalkRequestPolicy.model_validate(item.get("request_policy", {})).model_dump())

    @collection_work
    def test_application(self, identifier):
        client = self.application_client(identifier)
        try:
            client._get_access_token()
        except Exception:  # noqa: BLE001 - never disclose connector credentials
            raise ValueError("应用授权验证失败，请核对AppKey、AppSecret与网络；未读取人员或考勤。") from None
        return {"authorized": True, "data_permissions_verified": False,
                "message": "应用令牌获取成功；通讯录和考勤数据权限须在采集验收中另行确认。"}






    def database_reader(self, identifier, *, state=None):
        item = (state if state is not None else self.read()).get("databases", {}).get(identifier)
        if not item:
            raise ValueError("数据库来源配置不存在。")
        profile = {key: value for key, value in item.items() if key not in {"id", "revision", "protected_secret", "credential_revision"}}
        password = protect_secret(item["protected_secret"], decrypt=True) if item["protected_secret"] else ""
        return DatabaseReader(profile, password)
