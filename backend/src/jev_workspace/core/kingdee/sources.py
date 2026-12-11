"""Workbench-owned source configurations and source-to-outbox orchestration."""

from __future__ import annotations

import re
import threading
import uuid
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar

from jev_workspace.core.integrations.execution_scope import measured
from jev_workspace.core.kingdee.mapping import (
    ENTITIES,
    fingerprint,
    map_record,
    source_fields,
    stable_json,
    validate_mapping,
)
from jev_workspace.core.kingdee.source_reader import (
    SqlServerReader,
    identifier,
    protect_secret,
)

_metadata_scope = ContextVar("source_metadata_scope", default=None)


def canonical_source_key(value: str, sql_type: str):
    """Decode the already-resolved SQL key, not a general expression conversion.

    HTTP selectors preserve bigint as strings; read plans retain strict numeric
    types. Never round through float and never relax general expression typing.
    """
    from decimal import Decimal
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ValueError("来源定位键必须是已解析的规范字符串。")
    sql_type = sql_type.lower()
    bounds = {"tinyint": (0, 255), "smallint": (-32768, 32767),
              "int": (-2147483648, 2147483647), "bigint": (-9223372036854775808, 9223372036854775807)}
    if sql_type in bounds:
        if not re.fullmatch(r"-?[0-9]+", value):
            raise ValueError("来源整数定位键格式错误。")
        number = int(value)
        if not bounds[sql_type][0] <= number <= bounds[sql_type][1]:
            raise ValueError("来源定位键超出 SQL 字段范围。")
        return number
    if sql_type in {"decimal", "numeric"}:
        if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?(?:[Ee][+-]?[0-9]{1,2})?", value):
            raise ValueError("来源数值定位键格式错误。")
        number = Decimal(value)
        if not number.is_finite() or number.adjusted() > 37 or number.as_tuple().exponent < -38:
            raise ValueError("来源数值定位键超出 SQL 字段范围。")
        return number
    if sql_type in {"varchar", "nvarchar", "char", "nchar", "uniqueidentifier"}:
        return value
    raise ValueError("当前触发仅支持文本或数字来源定位键。")


class SourceMappings:
    def __init__(self, delivery, *, reader=None):
        self.delivery = delivery
        self.store = delivery.store
        self.reader = reader or SqlServerReader()
        self._lock = threading.RLock()

    def sources(self) -> list[dict]:
        return [{k: v for k, v in row.items() if k != "password_encrypted"}
                | {"password_saved": bool(row.get("password_encrypted"))}
                for row in self.store.settings("source:")]

    def save_source(self, config: dict, password: str = "", *, allow_rebind: bool = False) -> dict:
        source_id = str(config.get("id", ""))
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", source_id):
            raise ValueError("来源 ID 必须是 1~64 位字母、数字、短横线或下划线。")
        server = str(config.get("server", "")).strip()
        label = str(config.get("name") or source_id).strip()
        if not label or len(label) > 128 or any(ord(character) < 32 for character in label):
            raise ValueError("来源连接名称必填且不能超过128字符。")
        if not re.fullmatch(r"[a-zA-Z0-9_.\\-]{1,200}", server):
            raise ValueError("服务器必须是主机名、IP 或 SQL Server 实例名，不接受连接串。")
        identifier(config.get("database", ""))
        if not str(config.get("username", "")).strip():
            raise ValueError("请配置来源数据库账号；JEV来源查询使用只读连接。")
        # SQL Server 2012 is still present in the authorized read-only source
        # network.  TDS 7.4 fails before login there; 7.0 remains compatible
        # with both that source and newer SQL Server versions.
        tds_version = str(config.get("tds_version") or "7.0")
        if tds_version not in {"7.0", "7.1", "7.2", "7.3", "7.4"}:
            raise ValueError("TDS 版本应为 7.0 / 7.1 / 7.2 / 7.3 / 7.4。")
        try:
            port = int(config.get("port", 1433))
            if not 1 <= port <= 65535:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("端口范围为 1~65535。") from None
        with self._lock:
            old = self.store.setting("source:" + source_id) or {}
            secret = protect_secret(password) if password else old.get("password_encrypted", "")
            if not secret:
                raise ValueError("首次保存来源连接需要输入数据库账号密码。")
            target = {"server": server, "port": port, "database": config["database"]}
            if old and not allow_rebind and any(old.get(k) != v for k, v in target.items()):
                raise ValueError("已有来源连接不能修改服务器、数据库或端口；请新建连接 ID。")
            from jev_workspace.nx_token_sync import (
                validate_config as validate_nx_token_sync,
            )

            token_sync = validate_nx_token_sync(
                config.get("nx_token_sync", old.get("nx_token_sync", {}))
            )
            value = {"id": source_id, "name": label, **target, "username": config["username"], "tds_version": tds_version,
                     "password_encrypted": secret, "nx_token_sync": token_sync}
            self.store.put_setting("source:" + source_id, value)
        return next(row for row in self.sources() if row["id"] == source_id)

    def discover_databases(self, config: dict, password: str = "") -> list[str]:
        """Probe a draft without storing it or mutating a saved binding."""
        server = str(config.get("server", "")).strip()
        username = str(config.get("username", "")).strip()
        if not re.fullmatch(r"[a-zA-Z0-9_.\\-]{1,200}", server) or not username:
            raise ValueError("请填写有效的来源地址和只读账号。")
        try:
            port = int(config.get("port", 1433))
            if not 1 <= port <= 65535:
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError("端口范围为 1~65535。") from None
        tds = str(config.get("tds_version") or "7.0")
        if tds not in {"7.0", "7.1", "7.2", "7.3", "7.4"}:
            raise ValueError("TDS 版本不受支持。")
        old = self.store.setting("source:" + str(config.get("id", ""))) or {}
        if password:
            secret = protect_secret(password)
        elif all(old.get(k) == v for k, v in {"server": server, "port": port, "username": username}.items()):
            secret = old.get("password_encrypted", "")
        else:
            secret = ""
        if not secret:
            raise ValueError("新连接或地址/账号已改变，请重新填写密码。")
        return self.reader.databases({"server": server, "port": port, "username": username,
            "database": "master", "tds_version": tds, "password_encrypted": secret})

    def _source(self, source_id: str) -> dict:
        result = self.store.setting("source:" + source_id)
        if not result:
            raise ValueError("来源未配置，请先在工作台保存来源连接。")
        return result

    def mappings(self, entity: str | None = None) -> list[dict]:
        return [row for row in self.store.settings("mapping:")
                if entity is None or row["entity"] == entity]

    def save_mapping(self, config: dict) -> dict:
        value = validate_mapping(config)
        with self._lock:
            self._source(value["source_id"])
            self.store.put_setting("mapping:" + value["id"], value)
        return value

    def _mapping(self, mapping_id: str) -> dict:
        result = self.store.setting("mapping:" + mapping_id)
        if result is None:
            raise ValueError("映射不存在，请先在工作台配置并保存映射。")
        return validate_mapping(result)

    def tables(self, source_id: str) -> list[dict]:
        return self.reader.tables(self._source(source_id))

    def columns(self, source_id: str, schema: str, table: str) -> list[dict]:
        return self.reader.columns(self._source(source_id), schema, table)

    def key_candidates(self, source_id: str, schema: str, table: str) -> list[dict]:
        return self.reader.key_candidates(self._source(source_id), schema, table)

    @contextmanager
    def execution_scope(self):
        token = _metadata_scope.set({})
        try:
            with getattr(self.reader, "execution_scope", nullcontext)():
                yield
        finally:
            _metadata_scope.reset(token)

    def _execution_columns(self, source, schema, table):
        cache = _metadata_scope.get()
        if cache is None:
            return self.reader.columns(source, schema, table)
        key = (id(self.reader), fingerprint(source), schema, table)
        if key not in cache:
            cache[key] = self.reader.columns(source, schema, table)
        return cache[key]

    @measured("source_resolve")
    def resolve_integration_record(self, config, *, record_id: str | None = None,
                                   business_no: str | None = None) -> str:
        """Resolve a task-bound source header without accepting SQL or table names."""
        if not record_id and not business_no:
            raise ValueError("selector 至少包含 record_id 或 business_no。")
        source = dict(self._source(config.source_id))
        if source["database"].casefold() != config.source_database.casefold():
            raise ValueError("配置库与来源连接绑定库不一致，禁止跨库定位。")
        root = config.source_entities[0]
        options = config.target_options or {}
        parameters = options.get("business_parameters") or {}
        source_parameters = parameters.get("source") if isinstance(parameters, dict) else {}
        if not isinstance(source_parameters, dict):
            source_parameters = {}
        business_path = source_parameters.get("business_field")
        business_field = str(business_path or "").rsplit(".", 1)[-1] or None
        return self.reader.find_key(
            source, schema=root.schema, table=root.name, key=root.key,
            record_id=str(record_id) if record_id is not None else None,
            business_field=business_field,
            business_no=str(business_no) if business_no is not None else None,
        )

    def external_record_id_for_business(self, config, business_no: str, canonical_key: str) -> str:
        """Keep external RecordID distinct from a task's stable business key."""
        source = dict(self._source(config.source_id))
        if source["database"].casefold() != config.source_database.casefold():
            raise ValueError("配置库与来源连接绑定库不一致，禁止跨库定位。")
        root = config.source_entities[0]
        path = config.target_options.get("business_parameters", {}).get("source", {}).get("business_field", "")
        parts = str(path).split(".")
        if len(parts) != 2 or parts[0] != (root.alias or root.name):
            raise ValueError("业务编号字段必须属于来源主实体。")
        external_id = self.reader.find_key(source, schema=root.schema, table=root.name, key="RecordID",
                                           business_field=parts[1], business_no=business_no)
        if self.resolve_integration_record(config, record_id=external_id, business_no=business_no) != canonical_key:
            raise ValueError("来源定位在读取期间发生变化，禁止投递。")
        return external_id

    def integration_trigger_identity(self, config) -> dict:
        source = self._source(config.source_id)
        root = config.source_entities[0]
        return {"server": str(source["server"]).casefold(), "port": int(source["port"]),
                "database": config.source_database.casefold(),
                "schema": root.schema.casefold(), "table": root.name.casefold()}

    @measured("source_guard")
    def integration_trigger_guard(self, config, record_key: str, *, field_catalog=None) -> dict:
        """Observe only configured source dependencies; never assume table/status names.

        The same task filters are evaluated by integration_preview. Snapshot the
        rows/versions used by that plan before and after assembly/target preflight
        so a changed source cannot bypass the configured conditions.
        """
        from jev_workspace.core.integrations.business_parameters import (
            apply_business_parameters,
        )
        from jev_workspace.core.integrations.trigger_guard import TriggerGuardError
        from jev_workspace.core.kingdee.mapping import fingerprint

        if "integration_guard" in config.target_options:
            raise TriggerGuardError("guard_not_ready", "旧来源状态门禁尚未迁移；请将条件移至第三步筛选条件后重新保存。")
        try:
            config = apply_business_parameters(config, field_catalog=field_catalog)
            source, plan = self._integration_read_plan(config, record_key=record_key,
                                                       canonical_record_key=True, row_limit=2000)
            rows = self.reader.integration_sample(source, plan)
            if len(rows) > plan.limit:
                raise TriggerGuardError("source_snapshot_too_large", "来源记录超过完整性检查上限，未执行投递。")
            return {"source_snapshot": fingerprint({"fields": plan.fields, "rows": rows})}
        except TriggerGuardError:
            raise
        except ValueError as error:
            # SourceReader translates database/driver failures into safe messages.
            # Keep the actual deterministic read-plan configuration error, instead
            # of hiding the missing field or invalid association from the caller.
            message = " ".join(str(error).split())[:500]
            raise TriggerGuardError("guard_not_ready", f"来源读取计划失败：{message}未执行投递。") from None
        except Exception:  # noqa: BLE001 - source driver text must not cross the API boundary
            raise TriggerGuardError("guard_not_ready", "来源字段或关联读取失败；请检查任务的数据来源、筛选条件及映射，未执行投递。") from None

    def _integration_read_plan(self, config, *, record_key=None, after_key=None,
                               row_limit=2000, canonical_record_key=False):
        """Shared plan for preview and the source-change guard."""
        from jev_workspace.core.integrations.preview import build_read_plan

        with self._lock:
            source = dict(self._source(config.source_id))
        if source["database"].casefold() != config.source_database.casefold():
            raise ValueError("配置库与来源连接绑定库不一致，禁止跨库预览。")
        metadata = {
            entity.alias or entity.name: self._execution_columns(source, entity.schema, entity.name)
            for entity in config.source_entities
        }
        if canonical_record_key:
            if record_key is None or after_key is not None:
                raise ValueError("触发定位必须是单个已解析主键，不能使用分页游标。")
            root = config.source_entities[0]
            key_type = next((c["type"] for c in metadata[root.alias or root.name] if c["name"] == root.key), "")
            record_key = canonical_source_key(record_key, key_type)
        plan = build_read_plan(config, metadata, record_key=record_key, after_key=after_key, row_limit=row_limit)
        return source, plan

    @measured("source_assembly")
    def integration_preview(self, config, *, record_key=None, after_key=None,
                            document_limit=20, row_limit=2000, now=None, evaluation_id="preview",
                            canonical_record_key=False, field_catalog=None, organizations=None) -> dict:
        from jev_workspace.core.integrations.business_parameters import (
            apply_business_parameters,
        )
        from jev_workspace.core.integrations.preview import (
            preview_page,
            validate_target,
        )

        if field_catalog is None:
            from jev_workspace.target_catalog import prepare_target_configuration
            config, field_catalog = prepare_target_configuration(self.delivery.targets, config)
        else:
            config = apply_business_parameters(config, field_catalog=field_catalog)
            validate_target(config, field_catalog=field_catalog)
        from jev_workspace.core.integrations.target_parameters import needs_organization_directory
        if organizations is None and needs_organization_directory(config):
            organizations = self.delivery.targets.organizations(config.target_profile_id)
        source, plan = self._integration_read_plan(config, record_key=record_key, after_key=after_key,
                                                   row_limit=row_limit, canonical_record_key=canonical_record_key)
        from jev_workspace.core.integrations.kingdee.unit_resolution import (
            uses_target_units,
        )
        units = self.delivery.targets.unit_snapshot(config) if uses_target_units(config) else None
        result = preview_page(config, plan, self.reader.integration_sample(source, plan),
                              document_limit=document_limit, now=now, evaluation_id=evaluation_id,
                              unit_snapshot=units, field_catalog=field_catalog, organizations=organizations)
        if units is not None:
            result["unit_snapshot_digest"] = units.digest
        result["target_observation"] = ({key: field_catalog.get(key) for key in (
            "code", "form_id", "account_id", "profile_id", "binding_fingerprint", "metadata_digest", "field_authority")}
            if field_catalog else None)
        result["read_plan"] = {"sql": plan.sql, "limit": plan.limit, "fields": list(plan.fields)}
        return result

    def sample(self, mapping_id: str) -> list[dict]:
        mapping = self._mapping(mapping_id)
        return self.reader.sample(
            self._source(mapping["source_id"]), mapping["header"], source_fields(mapping)["header"],
        )

    def preview(self, mapping_id: str, record_id: str) -> dict:
        with self._lock:
            mapping = self._mapping(mapping_id)
            source = self._source(mapping["source_id"])
        if not str(record_id).strip() or len(str(record_id)) > 128:
            raise ValueError("来源记录 ID 不能为空，且最多 128 字符。")
        header, detail = self.reader.record(source, mapping, record_id, source_fields(mapping))
        key_value = header.get(mapping["header"]["key"])
        canonical_id = str(key_value) if key_value is not None else ""
        if not canonical_id or len(canonical_id) > 128:
            raise ValueError("来源主键为空或超过 128 字符，禁止投递。")
        version = header.get(mapping["version_column"])
        if version is None or str(version).strip() == "":
            raise ValueError("来源版本为空，禁止投递。")
        data = map_record(mapping, header, detail)
        # Object identity includes connection, table and entity, NOT editable mapping ID.
        identity = {"server": source["server"].casefold(), "port": source["port"],
                    "database": source["database"].casefold(),
                    "header": {k: mapping["header"][k].casefold() for k in ("schema", "table", "key")},
                    "entity": mapping["entity"]}
        request = {
            "request_id": "source-" + uuid.uuid4().hex,
            "source_system": "db-" + fingerprint(identity)[:40],
            "document_type": mapping["entity"], "form_id": ENTITIES[mapping["entity"]][1],
            "source_document_id": canonical_id,
            "source_document_no": str(header.get(mapping.get("number_column")) or "") or None,
            "source_version": stable_json(version), "mapping_version": mapping["revision"],
            "dispatch_mode": "sync", "data": data,
        }
        if mapping.get("push"):
            push = mapping["push"]
            fid = header.get(push["source_fid_column"])
            if not str(fid or "").isdigit() or int(fid) < 1:
                raise ValueError("来源未关联有效的目标系统采购订单 FID，禁止无来源采购入库。")
            request.update(source_kingdee_fid=str(fid), push_options={
                "target_bill_type_id": push["target_bill_type_id"],
                "target_org_id": int(push["target_org_id"]),
            })
        policy = self.delivery.workflow().to_dict()
        digest = fingerprint({"mapping": mapping, "source": identity,
                              "header": header, "detail": detail, "workflow": policy})
        # Preview is read-only: no outbox entry and no Kingdee HTTP request.
        return {"mapping_id": mapping_id, "record_id": record_id,
                "snapshot": digest, "mapping_revision": mapping["revision"],
                "detail_count": len(detail), "workflow": policy, "request": request,
                "notice": "映射预览不代表目标系统基础资料校验通过；投递后以目标系统回执为准。"}

    def submit(self, mapping_id: str, record_id: str, *, expected_snapshot: str) -> dict:
        # Configuration and policy cannot change between fresh preview and intake.
        # Always acquire the configuration gate before the source lock.
        with self.delivery._dispatch_lock, self._lock:
            preview = self.preview(mapping_id, record_id)
            if not expected_snapshot or preview["snapshot"] != expected_snapshot:
                raise ValueError("来源、映射或审批策略已变化，请重新预览后确认投递。")
            request = preview["request"]
            history = self.store.source_history(
                request["source_system"], request["document_type"], request["source_document_id"],
            )
            for previous in history:
                if previous["source_version"] == request["source_version"]:
                    continue
                if previous["status"] not in {"saved", "failed"}:
                    raise ValueError("来源存在已提交/审核、未完成或结果未知的旧版本，请先核实处理，禁止新建重复单据。")
                fid = previous.get("kingdee_fid")
                if fid:
                    model = request["data"].get("Model") or request["data"]
                    mapped_id = next((v for k, v in model.items() if k.lower() in {
                        "fid", "fmaterialid", "grouppkid",
                    }), None)
                    if str(mapped_id or "") != str(fid):
                        raise ValueError("来源已有目标系统记录，新版本必须显式映射原目标系统内码；禁止自动另建记录。")
                    if request.get("source_kingdee_fid"):
                        raise ValueError("入库已有目标记录，当前来源入口不支持变更后再次下推，请先人工核实。")
            evidence_id = "snapshot:" + preview["snapshot"]
            # Keep an exact immutable mapping and request snapshot before a remote side effect.
            self.store.put_setting(evidence_id, {
                "mapping": self._mapping(mapping_id), "preview": preview,
            })
            result = self.delivery.submit(request)
            if (result.get("deduplicated") and result["status"] in {"queued", "failed"}
                    and self.delivery.client.configured):
                result = self.delivery.dispatch(result["outbox_id"])
                result.update(deduplicated=True, retried=True)
            return result
