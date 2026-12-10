"""Account-scoped target profiles. Credential probes never perform document actions."""

from __future__ import annotations

import threading
from collections import OrderedDict
from time import monotonic
from urllib.parse import urlsplit

from jev_workspace.core.integrations.configuration import IntegrationConfig, _config_id
from jev_workspace.core.integrations.kingdee.client import (
    KingdeeClient,
    KingdeeConnection,
)
from jev_workspace.core.kingdee.source_reader import protect_secret


def _validate_target_base_url(value: object) -> str:
    base_url = str(value or "").strip().rstrip("/")
    try:
        parsed = urlsplit(base_url)
        host = parsed.hostname or ""
        numeric_host = host.replace(".", "").isdigit() and "." in host
        invalid_ipv4 = numeric_host and (len(host.split(".")) != 4 or any(
            not part.isdigit() or not 0 <= int(part) <= 255 for part in host.split(".")))
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or invalid_ipv4
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or "\\" in base_url
                or any(c.isspace() or ord(c) < 32 for c in base_url)
                or (parsed.port is not None and not 1 <= parsed.port <= 65535)):
            raise ValueError
    except ValueError:
        raise ValueError("目标地址必须是有效的 HTTP/HTTPS 服务根地址。") from None
    return base_url


def reference_binding(profile: dict) -> dict:
    """Non-secret provenance for account-specific organization/reference mappings.

    Labels and credentials are not identity. This is not business approval or
    proof that a code still exists; target changes require a fresh review.
    """
    return {
        "profile_id": profile["id"], "system": profile["system"],
        "base_url": _validate_target_base_url(profile["base_url"]),
        "account_id": profile["account_id"],
    }


class TargetProfiles:
    PREFIX = "integration-target:"

    def __init__(self, store, *, protector=protect_secret, client_factory=KingdeeClient):
        self.store = store
        self._protect = protector
        self._client = client_factory
        self._lock = threading.RLock()
        self._clients = threading.local()

    def _profile_client(self, value):
        # A client/session is never shared concurrently across worker threads.
        from jev_workspace.core.kingdee.mapping import fingerprint
        cache = getattr(self._clients, "cache", None)
        if cache is None:
            cache = self._clients.cache = OrderedDict()
        key, now = fingerprint(value), monotonic()
        entry = cache.pop(key, None)
        if entry is None or now - entry[0] >= 300:
            entry = (now, self._client(connection=KingdeeConnection(
                base_url=_validate_target_base_url(value["base_url"]),
                account_id=value["account_id"], username=value["username"],
                password=self._protect(value["password_encrypted"], decrypt=True), timeout=30,
            )))
        cache[key] = entry
        while len(cache) > 8:
            cache.popitem(last=False)
        return entry[1]

    @staticmethod
    def _public(value):
        return {key: item for key, item in value.items() if key != "password_encrypted"} | {
            "password_saved": bool(value.get("password_encrypted")),
        }

    def list(self) -> list[dict]:
        return [self._public(item) for item in self.store.settings(self.PREFIX)]

    def _get(self, profile_id: str) -> dict:
        value = self.store.setting(self.PREFIX + _config_id(profile_id, "目标连接 ID"))
        if not value:
            raise ValueError("目标连接不存在，请先在基本信息中保存目标连接。")
        return value

    def save(self, value: dict, password: str = "", *, allow_rebind: bool = False) -> dict:
        profile_id = _config_id(value.get("id", ""), "目标连接 ID")
        if value.get("system", "kingdee") != "kingdee":
            raise ValueError("当前目标连接适配器仅开放目标系统。")
        base_url = _validate_target_base_url(value.get("base_url"))
        if any(token in base_url for token in ("?", "#")):
            raise ValueError("目标地址必须是 HTTP/HTTPS 服务根地址，不能含账号密码、查询参数或片段。")
        account = str(value.get("account_id", "")).strip()
        username = str(value.get("username", "")).strip()
        label = str(value.get("name", "")).strip()
        if not account or not username or not label or max(len(account), len(username), len(label)) > 128:
            raise ValueError("连接名称、数据中心 ID 和用户名必填，长度不超过128字符。")
        if any(ord(character) < 32 for field in (account, username, label) for character in field):
            raise ValueError("目标连接字段不能包含控制字符。")
        with self._lock:
            previous = self.store.setting(self.PREFIX + profile_id) or {}
            if previous and not allow_rebind and (previous["base_url"] != base_url or previous["account_id"] != account):
                raise ValueError("已有目标连接不能改指其他服务或账套，请新增目标连接 ID。")
            secret = self._protect(password) if password else previous.get("password_encrypted", "")
            if not secret:
                raise ValueError("首次保存目标连接必须填写密码，后续留空保留原密码。")
            stored = {"id": profile_id, "name": label, "system": "kingdee", "base_url": base_url,
                      "account_id": account, "username": username, "password_encrypted": secret}
            self.store.put_setting(self.PREFIX + profile_id, stored)
            return self._public(stored)

    def binding(self, config: IntegrationConfig) -> dict:
        """Offline structural previews may be unbound; they never authorize dispatch."""
        if not config.target_profile_id:
            return {"status": "unbound", "dispatch_allowed": False}
        value = self._get(config.target_profile_id)
        if value["system"] != config.target_system or value["account_id"] != config.target_account:
            raise ValueError("配置的目标系统/账套与所选目标连接不一致，禁止跨账套使用。")
        proof = config.target_options.get("reference_binding")
        has_references = "reference_resolution" in config.target_options or "reference_binding" in config.target_options
        if has_references and (not isinstance(proof, dict) or proof != reference_binding(value)):
            raise ValueError(
                "组织及基础资料映射尚未绑定当前目标服务/账套；切换目标后必须重新读取目录、"
                "确认映射，禁止沿用测试账套编码。"
            )
        return {"status": "configured_unverified", "profile_id": value["id"], "account_id": value["account_id"],
                "dispatch_allowed": False}

    def command_binding(self, config: IntegrationConfig) -> dict:
        """Persist non-secret target provenance before the first network write."""
        self.binding(config)
        return reference_binding(self._get(config.target_profile_id))

    def command_document_status(self, binding: dict, form_id: str, fid: str, document_type: str, original_data=None) -> dict:
        """Never resolve an old command using a task's current (possibly edited) target."""
        from types import SimpleNamespace

        profile = self._get(binding.get("profile_id", ""))
        if reference_binding(profile) != binding:
            raise ValueError("命令原目标连接已改变，禁止改查其他账套。")
        config = SimpleNamespace(target_profile_id=binding["profile_id"],
                                 target_account=binding["account_id"], target_system=binding["system"])
        inspection, _ = self.readonly_inspection(config)
        if document_type == "material_group":
            # GroupSave creates a directory entry, not a BD_MATERIAL document.
            # No Submit/Audit status applies, but existence MUST be checked.
            from jev_workspace.core.integrations.kingdee.target_query import (
                read_group_command,
            )

            observed = read_group_command(inspection, form_id, fid, original_data)
            return {key: value for key, value in observed.items()
                    if key not in {"target_data_json", "target_data_format"}}
        from jev_workspace.core.integrations.kingdee.target_query import (
            read_target_document,
        )
        observed = read_target_document(inspection, form_id, document_type, target_id=fid)
        return {key: value for key, value in observed.items()
                if key not in {"target_data_json", "target_data_format"}}

    def inspection_fingerprint(self, config: IntegrationConfig) -> str:
        """Internal change token including credentials; never put it in a report."""
        from jev_workspace.core.kingdee.mapping import fingerprint

        self.binding(config)
        return fingerprint(self._get(config.target_profile_id))

    def unit_snapshot(self, config: IntegrationConfig):
        from jev_workspace.core.integrations.kingdee.unit_resolution import (
            load_unit_snapshot,
            uses_target_units,
        )
        if not uses_target_units(config):
            return None
        inspection, _ = self.readonly_inspection(config)
        return load_unit_snapshot(config, inspection)

    def ensure_new_record(self, config: IntegrationConfig, data: dict, form_id: str) -> None:
        """Create-only automatic lane. Existing target data requires reconciliation."""
        inspection, _ = self.readonly_inspection(config)
        model = data.get("Model", {})
        if config.target_type == "material_group":
            code = data.get("FNumber")
            if not isinstance(code, str) or not code.strip():
                raise ValueError("来源分组编码为空，禁止自动新建。")
            groups = [{k.casefold(): v for k, v in row.items()} for row in inspection.group_records(form_id, data.get("GroupFieldKey", ""))]
            if any(not row.get("fnumber") for row in groups):
                raise ValueError("目标分组目录缺少编码，禁止将无效目录视为空。")
            exists = any(str(row["fnumber"]).casefold() == code.casefold() for row in groups)
        else:
            if not isinstance(model, dict):
                raise ValueError("映射缺少目标 Model。")
            metadata = inspection.business_info(form_id)
            from jev_workspace.core.integrations.kingdee.create_only import (
                validate_new_identity,
            )
            validate_new_identity(data, metadata, form_id)
            if config.target_type == "unit":
                def reference_number(container, key, label):
                    value = container.get(key) if isinstance(container, dict) else None
                    number = value.get("FNumber") if isinstance(value, dict) else None
                    if not isinstance(number, str) or not number.strip():
                        raise ValueError(f"{label}编码为空，禁止自动新建计量单位。")
                    return number.strip()

                group_code = reference_number(model, "FUnitGroupId", "所属计量组")
                conversion = model.get("SubHeadEntity")
                if not isinstance(conversion, dict):
                    raise ValueError("缺少计量单位换算关系，禁止自动新建。")
                current_code = reference_number(conversion, "FCurrentUnitId", "当前单位")
                base_code = reference_number(conversion, "FDestUnitId", "目标基准单位")
                if current_code.casefold() == base_code.casefold():
                    raise ValueError("基准单位由计量组创建，单位任务禁止重复新建基准单位。")
                if not inspection.exact_code_exists("BD_UNITGROUP", "FNumber", group_code):
                    raise ValueError("所属计量组尚不存在，单位任务必须等待计量组创建完成。")
                if not inspection.exact_code_exists("BD_UNIT", "FNumber", base_code):
                    raise ValueError("目标基准单位尚不存在，禁止创建缺少换算目标的单位。")
            field = "FNumber" if config.target_type in {"supplier", "material", "warehouse", "unit_group", "unit"} else "FBillNo"
            exists = inspection.exact_code_exists(form_id, field, model.get(field))
        if exists:
            raise ValueError("目标已存在同业务编码，禁止覆盖或重复新建；请先完成差异核对。")

    def dispatch_client(self, config: IntegrationConfig) -> KingdeeClient:
        """Build the task's account-scoped client for a real write."""
        self.binding(config)
        if not config.target_profile_id:
            raise ValueError("正式触发必须绑定独立目标连接，禁止使用全局账套。")
        value = self._get(config.target_profile_id)
        try:
            return self._profile_client(value)
        except Exception:  # noqa: BLE001 - never expose credential-bearing connection errors
            raise ValueError("无法建立任务目标连接，请检查保存的地址、账套、账号和凭据。") from None

    def readonly_inspection(self, config: IntegrationConfig):
        """Create only the restricted reader, bound to this saved task's account."""
        from jev_workspace.core.integrations.kingdee.inspection import KingdeeInspection
        from jev_workspace.core.kingdee.mapping import fingerprint

        # Users must still be able to read the newly selected account's directory
        # to repair stale reference mappings. Read-only discovery validates the
        # connection identity, while preview/dispatch require reference provenance.
        value = self._get(config.target_profile_id)
        if value["system"] != config.target_system or value["account_id"] != config.target_account:
            raise ValueError("目标连接已变化，禁止跨账套读取；请重新载入任务。")
        try:
            client = self._profile_client(value)
        except Exception:  # noqa: BLE001 - protect credentials at the UI boundary
            raise ValueError("无法建立只读目标连接，请检查已保存的连接和凭据。") from None
        return KingdeeInspection(client), fingerprint(value)

    def discover_accounts(self, value: dict) -> list[dict]:
        """Read the public Kingdee account directory for the visible endpoint.

        This method deliberately does not accept or forward a username,
        password, account ID, session cookie, or business payload.  The result
        is a directory only; login remains a separate explicit action.
        """
        base_url = _validate_target_base_url(value.get("base_url"))
        if value.get("system", "kingdee") != "kingdee":
            raise ValueError("当前仅支持目标系统目标连接。")
        try:
            client = self._client(connection=KingdeeConnection(
                base_url=base_url, account_id="", username="", password=""
            ))
            rows = client.discover_data_centers()
        except Exception:  # noqa: BLE001 - never expose transport/server details in the UI
            raise ValueError("读取远程账套失败，请确认服务已启用账套目录接口。") from None
        result = []
        for row in rows:
            account_id = str(row.account_id).strip()
            name = str(row.name).strip()
            number = str(getattr(row, "number", "") or "").strip()
            if not account_id or not name:
                raise ValueError("远程账套目录返回了无法识别的行。")
            result.append({"account_id": account_id, "name": name, "number": number})
        if not result:
            raise ValueError("远程账套目录为空，请确认指定地址已启用账套目录服务；不能手写账套 ID 绕过目录读取。")
        return result

    def probe_draft(self, value: dict, password: str = "") -> dict:
        """Authenticate the visible draft, never a different saved connection."""
        base_url = _validate_target_base_url(value.get("base_url"))
        account = str(value.get("account_id", "")).strip()
        username = str(value.get("username", "")).strip()
        if not account or not username or max(len(account), len(username)) > 128:
            raise ValueError("请选择账套并填写目标账号。")
        if value.get("system", "kingdee") != "kingdee":
            raise ValueError("当前仅支持目标系统目标连接。")
        if not password:
            old = self._get(value.get("id", ""))
            if any(old.get(k) != v for k, v in {"base_url": base_url, "account_id": account, "username": username}.items()):
                raise ValueError("连接地址、账套或账号已改变，请重新填写密码。")
            password = self._protect(old.get("password_encrypted", ""), decrypt=True)
        try:
            client = self._client(connection=KingdeeConnection(base_url=base_url,
                account_id=account, username=username, password=password))
            client.login()
        except Exception:  # noqa: BLE001 - sanitize credential-bearing transport errors
            raise ValueError("目标登录验证失败，请检查地址、账套和凭据。") from None
        return {"status": "authenticated", "account_id": account,
                "target_written": False, "dispatch_allowed": False}

    def organizations(self, profile_id: str) -> list[dict]:
        """Explicit authenticated read of the saved account's organization directory."""
        value = self._get(profile_id)
        base_url = _validate_target_base_url(value["base_url"])
        try:
            client = self._client(connection=KingdeeConnection(
                base_url=base_url, account_id=value["account_id"], username=value["username"],
                password=self._protect(value["password_encrypted"], decrypt=True)))
            return client.organizations()
        except Exception:  # noqa: BLE001 - never expose credentials or server text
            raise ValueError("读取目标组织失败；请检查登录、组织查询权限及 WebAPI 服务。未猜测组织内码。") from None

    def probe(self, profile_id: str) -> dict:
        """Authenticate only; neither a login nor a stored profile proves business validity."""
        value = self._get(profile_id)
        try:
            connection = KingdeeConnection(
                base_url=value["base_url"], account_id=value["account_id"], username=value["username"],
                password=self._protect(value["password_encrypted"], decrypt=True),
            )
            client = self._client(connection=connection)
            client.login()
        except Exception:  # noqa: BLE001 - driver/auth errors may contain credentials; never echo them
            raise ValueError("目标登录验证失败，请检查服务地址、数据中心 ID、用户权限或重新保存凭据。") from None
        return {"profile_id": value["id"], "account_id": value["account_id"], "status": "authenticated",
                "target_written": False, "dispatch_allowed": False,
                "message": "仅验证登录成功；未执行单据操作，不代表目标字段和业务规则已验证。"}
