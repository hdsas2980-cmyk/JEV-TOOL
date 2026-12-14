"""Small Kingdee WebAPI adapter.

The adapter is disabled unless all required environment values are present. It
uses the standard K3Cloud ValidateUser + DynamicFormService document
operations and keeps request/response handling out of the NX route.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from jev_workspace.core.integrations.execution_scope import measured


class KingdeeClientError(RuntimeError):
    """A classified failure while calling the Kingdee WebAPI."""

    def __init__(self, code: str, message: str, *, unknown: bool = False, http_status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.unknown = unknown
        self.http_status = http_status


@dataclass(frozen=True)
class KingdeeOperationResult:
    operation: str
    success: bool
    fid: str | None
    bill_no: str | None
    response: dict[str, Any]


# Kept as a public compatibility name for callers that only perform Save.
KingdeeSaveResult = KingdeeOperationResult


@dataclass(frozen=True)
class KingdeeConnection:
    """Explicit account-scoped settings; never supplement these from global environment."""

    base_url: str
    account_id: str
    username: str
    password: str = field(repr=False)
    lcid: int = 2052
    timeout: float = 30.0


@dataclass(frozen=True)
class KingdeeDataCenter:
    """Public data-center directory row returned by the fixed Kingdee endpoint."""

    account_id: str
    name: str
    number: str = ""


class KingdeeClient:
    """Configured client; ``configured`` is false until real test settings exist."""

    # This is a public, read-only catalog endpoint.  It is deliberately fixed:
    # discovery must not become an arbitrary-path request or a credentialed
    # business operation.
    # Verified against the user's K3Cloud deployment: AccountService returns
    # a top-level JSON array without credentials; AuthService returns a plain
    # response_error with HTTP 200. Prefer the working public catalog route.
    DATA_CENTER_PATH = (
        "/Kingdee.BOS.ServiceFacade.ServicesStub.Account.AccountService.GetDataCenterList.common.kdsvc"
    )
    # Retain a fixed legacy route only for HTTP 404, never to bypass an
    # authentication error or retry an arbitrary user-controlled URL.
    DATA_CENTER_COMPAT_PATH = (
        "/Kingdee.BOS.WebApi.ServicesStub.AuthService.GetDataCenterList.common.kdsvc"
    )
    DATA_CENTER_RESPONSE_LIMIT = 1_048_576

    def __init__(self, *, opener: Any = urllib.request.urlopen,
                 connection: KingdeeConnection | None = None) -> None:
        # Existing document intake keeps its environment configuration. Profile
        # clients use only explicit settings, including fixed operation paths.
        setting = os.getenv if connection is None else lambda _name, default="": default
        self.base_url = setting("JEV_KINGDEE_BASE_URL", "").strip().rstrip("/")
        self.login_path = setting(
            "JEV_KINGDEE_LOGIN_PATH",
            "/Kingdee.BOS.WebApi.ServicesStub.AuthService.ValidateUser.common.kdsvc",
        ).strip()
        self.save_path = setting(
            "JEV_KINGDEE_SAVE_PATH",
            "/Kingdee.BOS.WebApi.ServicesStub.DynamicFormService.Save.common.kdsvc",
        ).strip()
        self.submit_path = setting(
            "JEV_KINGDEE_SUBMIT_PATH",
            "/Kingdee.BOS.WebApi.ServicesStub.DynamicFormService.Submit.common.kdsvc",
        ).strip()
        self.audit_path = setting(
            "JEV_KINGDEE_AUDIT_PATH",
            "/Kingdee.BOS.WebApi.ServicesStub.DynamicFormService.Audit.common.kdsvc",
        ).strip()
        self.push_path = setting(
            "JEV_KINGDEE_PUSH_PATH",
            "/Kingdee.BOS.WebApi.ServicesStub.DynamicFormService.Push.common.kdsvc",
        ).strip()
        self.account_id = setting("JEV_KINGDEE_ACCOUNT_ID", "").strip()
        self.username = setting("JEV_KINGDEE_USERNAME", "").strip()
        self.password = setting("JEV_KINGDEE_PASSWORD", "").strip()
        self.lcid = int(setting("JEV_KINGDEE_LCID", "2052") or "2052")
        self.timeout = _env_float("JEV_KINGDEE_TIMEOUT_SECONDS", 30.0, minimum=1.0) if connection is None else connection.timeout
        if connection is not None:
            self.base_url = connection.base_url.rstrip("/")
            self.account_id = connection.account_id
            self.username = connection.username
            self.password = connection.password
            self.lcid = connection.lcid
        self._opener = opener
        self._session_id: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.account_id and self.username and self.password)

    def discover_data_centers(self) -> list[KingdeeDataCenter]:
        """Read the public Kingdee data-center directory without credentials.

        The endpoint is intentionally separate from :meth:`login`: a returned
        catalog proves only that the service exposes a directory, not that the
        current user can authenticate to any selected account.
        """
        if not self.base_url:
            raise KingdeeClientError("kingdee_not_configured", "目标系统服务地址尚未配置。")
        request_kwargs = {
            "max_response_bytes": self.DATA_CENTER_RESPONSE_LIMIT,
            "no_redirects": True,
            "allow_list": True,
        }
        try:
            response = self._post(self.DATA_CENTER_PATH, {}, None, **request_kwargs)
        except KingdeeClientError as error:
            if error.http_status != 404:
                raise
            response = self._post(self.DATA_CENTER_COMPAT_PATH, {}, None, **request_kwargs)
        return _extract_data_centers(response)

    @measured("target_save")
    def save(self, *, form_id: str, data: dict[str, Any]) -> KingdeeOperationResult:
        """Save one document and return its Kingdee FID/bill number.

        Save intentionally does not imply business completion. The service
        layer calls :meth:`submit` and :meth:`audit` only within the workbench
        policy, so the boundary is explicit and each operation is observable.
        """
        return self._operation(
            operation="save",
            path=self.save_path,
            form_id=form_id,
            payload={"formid": form_id, "data": data},
        )

    @measured("target_group_save")
    def group_save(self, *, form_id: str, data: dict[str, Any]) -> KingdeeOperationResult:
        """Material groups use GroupSave, not a guessed BD_MATERIALGROUP form."""
        return self._operation(
            operation="group_save",
            path="/Kingdee.BOS.WebApi.ServicesStub.DynamicFormService.GroupSave.common.kdsvc",
            form_id=form_id, payload={"formid": form_id, "data": data},
        )

    def reverse_action(self, *, action: str, form_id: str, fid: str, group_field=None):
        """Fixed single-id operations. GroupDelete is NOT Delete on its owner form."""
        if not str(fid).isascii() or not str(fid).isdigit() or int(fid) <= 0:
            raise ValueError("金蝶操作必须指定单个有效内码。")
        if group_field is not None:
            if action != "delete" or not group_field:
                raise ValueError("分组删除需要明确的 GroupFieldKey。")
            method = "GroupDelete"
            payload = {"data": {"FormId": form_id, "GroupFieldKey": group_field, "GroupPkIds": str(fid)}}
        else:
            method = {"unaudit": "UnAudit", "delete": "Delete"}[action]
            payload = {"formid": form_id, "data": {"Ids": str(fid), "Numbers": [], "CreateOrgId": 0, "UseOrgId": 0}}
        return self._operation(operation=action,
                               path=f"/Kingdee.BOS.WebApi.ServicesStub.DynamicFormService.{method}.common.kdsvc",
                               form_id=form_id, payload=payload)

    @measured("target_submit")
    def submit(self, *, form_id: str, fid: str, bill_no: str | None = None) -> KingdeeOperationResult:
        """Submit a saved document by FID."""
        return self._operation(
            operation="submit",
            path=self.submit_path,
            form_id=form_id,
            payload={
                "formid": form_id,
                "data": {
                    "CreateOrgId": 0,
                    "Numbers": [bill_no] if bill_no else [],
                    "Ids": str(fid),
                    "SelectedPostId": 0,
                    "UseOrgId": 0,
                    "NetworkCtrl": "",
                    "IgnoreInterationFlag": "",
                },
            },
        )

    @measured("target_audit")
    def audit(self, *, form_id: str, fid: str, bill_no: str | None = None) -> KingdeeOperationResult:
        """Audit a submitted document by FID."""
        return self._operation(
            operation="audit",
            path=self.audit_path,
            form_id=form_id,
            payload={
                "formid": form_id,
                "data": {
                    "CreateOrgId": 0,
                    "Numbers": [bill_no] if bill_no else [],
                    "Ids": str(fid),
                    "InterationFlags": "",
                    "UseOrgId": 0,
                    "NetworkCtrl": "",
                    "IsVerifyProcInst": "true",
                    "IgnoreInterationFlag": "",
                    "UseBatControlTimes": "false",
                },
            },
        )

    @measured("target_push")
    def push(
        self,
        *,
        form_id: str,
        source_fid: str,
        target_form_id: str,
        target_bill_type_id: str | int = "",
        target_org_id: int = 0,
        is_enable_default_rule: bool = True,
        is_draft_when_save_fail: bool = True,
        custom_params: dict[str, Any] | None = None,
    ) -> KingdeeOperationResult:
        """Convert a source document to a target document using Kingdee Push."""
        return self._operation(
            operation="push",
            path=self.push_path,
            form_id=form_id,
            payload={
                "formid": form_id,
                "data": {
                    "Ids": str(source_fid),
                    "Numbers": [],
                    "EntryIds": [],
                    "RuleId": "",
                    "TargetBillTypeId": str(target_bill_type_id),
                    "TargetOrgId": target_org_id,
                    "TargetFormId": target_form_id,
                    "IsEnableDefaultRule": is_enable_default_rule,
                    "IsDraftWhenSaveFail": is_draft_when_save_fail,
                    "CustomParams": custom_params or {},
                },
            },
        )

    def view(self, *, form_id: str, fid: str) -> dict[str, Any]:
        """Read one Kingdee document model by FID for reconciliation."""
        if not self.configured:
            raise KingdeeClientError("kingdee_not_configured", "目标系统 WebAPI 尚未配置。")
        if not self._session_id:
            self._session_id = self._login()
        payload = {
            "formid": form_id,
            "data": {"CreateOrgId": 0, "Id": str(fid), "IsSortBySeq": True},
        }
        try:
            response = self._post(
                "/Kingdee.BOS.WebApi.ServicesStub.DynamicFormService.View.common.kdsvc",
                payload,
                self._session_id,
            )
        except KingdeeClientError as error:
            if error.code == "kingdee_auth_failed":
                self._session_id = self._login()
                response = self._post(
                    "/Kingdee.BOS.WebApi.ServicesStub.DynamicFormService.View.common.kdsvc",
                    payload,
                    self._session_id,
                )
            else:
                raise
        result = response.get("Result") if isinstance(response.get("Result"), dict) else {}
        if not _as_bool((result.get("ResponseStatus") or {}).get("IsSuccess")):
            raise KingdeeClientError("kingdee_view_failed", _error_message(response, operation="view"))
        model = result.get("Result")
        if not isinstance(model, dict):
            raise KingdeeClientError("kingdee_view_failed", "目标系统查看响应未返回单据模型。")
        return model

    def _operation(
        self,
        *,
        operation: str,
        path: str,
        form_id: str,
        payload: dict[str, Any],
    ) -> KingdeeOperationResult:
        if not self.configured:
            raise KingdeeClientError("kingdee_not_configured", "目标系统 WebAPI 尚未配置。")
        if not self._session_id:
            self._session_id = self._login()
        try:
            response = self._post(path, payload, self._session_id)
        except KingdeeClientError as error:
            if error.code == "kingdee_auth_failed":
                self._session_id = self._login()
                response = self._post(path, payload, self._session_id)
            else:
                raise
        result = _extract_operation_result(operation, response)
        if not result.success:
            raise KingdeeClientError(
                f"kingdee_{operation}_failed",
                _error_message(response, operation=operation),
            )
        return result

    def organizations(self) -> list[dict[str, str]]:
        """Read only the fixed organization directory; no caller-supplied query."""
        session = self._session_id or self.login()
        rows, seen = [], set()
        for page in range(10):
            response = self._post(
                "/Kingdee.BOS.WebApi.ServicesStub.DynamicFormService.ExecuteBillQuery.common.kdsvc",
                {"data": {"FormId": "ORG_Organizations", "FieldKeys": "FOrgID,FNumber,FName",
                          "FilterString": "", "OrderString": "FOrgID", "TopRowCount": 0,
                          "StartRow": page * 200, "Limit": 200}}, session,
                max_response_bytes=1_048_576, no_redirects=True, allow_list=True)
            if not isinstance(response, list) or len(response) > 200:
                raise KingdeeClientError("kingdee_invalid_response", "目标组织目录返回结构无效，或当前用户无组织查询权限。")
            for row in response:
                if not isinstance(row, list) or len(row) != 3 or isinstance(row[0], bool):
                    raise KingdeeClientError("kingdee_invalid_response", "目标组织目录存在无法识别的行。")
                org_id = str(row[0]).strip()
                number, name = str(row[1] or "").strip(), str(row[2] or "").strip()
                if not org_id.isascii() or not org_id.isdigit() or int(org_id) <= 0 or not name:
                    raise KingdeeClientError("kingdee_invalid_response", "目标组织目录缺少有效内码或名称。")
                if org_id not in seen:
                    rows.append({"id": org_id, "number": number, "name": name})
                    seen.add(org_id)
            if len(response) < 200:
                return rows
        raise KingdeeClientError("kingdee_catalog_limit", "目标组织目录超过 2000 行安全上限；未使用不完整目录。")

    def login(self) -> str:
        """Validate credentials without performing a business operation."""
        if not self.configured:
            raise KingdeeClientError("kingdee_not_configured", "Kingdee WebAPI is not configured.")
        self._session_id = self._login()
        return self._session_id

    @measured("target_login")
    def _login(self) -> str:
        response = self._post(
            self.login_path,
            {
                "acctid": self.account_id,
                "username": self.username,
                "password": self.password,
                "lcid": self.lcid,
            },
            None,
        )
        result_type = response.get("LoginResultType")
        if result_type not in (None, 1, "1", True):
            raise KingdeeClientError("kingdee_auth_failed", _login_error_message(response))
        context = response.get("Context")
        if not isinstance(context, dict):
            context = {}
        session = (
            response.get("KDSVCSessionId")
            or response.get("sessionid")
            or context.get("SessionId")
            or context.get("sessionid")
        )
        if not session:
            raise KingdeeClientError("kingdee_auth_failed", "目标系统登录响应未返回会话标识。")
        return str(session)

    @measured("target_http")
    def _post(
        self,
        path: str,
        payload: dict[str, Any],
        session_id: str | None,
        *,
        max_response_bytes: int | None = None,
        no_redirects: bool = False,
        allow_list: bool = False,
        preserve_decimals: bool = False,
    ) -> dict[str, Any] | list:
        url = f"{self.base_url}/{path.lstrip('/')}"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"},
            method="POST",
        )
        if session_id:
            request.add_header("Cookie", f"kdservice-sessionid={session_id}")
        opener = _safe_urlopen if no_redirects and self._opener is urllib.request.urlopen else self._opener
        try:
            with opener(request, timeout=self.timeout) as response:
                if max_response_bytes is None:
                    raw = response.read()
                else:
                    raw = response.read(max_response_bytes + 1)
                    if len(raw) > max_response_bytes:
                        raise KingdeeClientError(
                            "kingdee_response_too_large", "目标系统目录响应超过安全大小限制。", unknown=True
                        )
        except urllib.error.HTTPError as error:
            if error.code in {401, 403}:
                raise KingdeeClientError("kingdee_auth_failed", "目标系统鉴权失败。", http_status=error.code) from error
            raise KingdeeClientError("kingdee_http_error", f"目标系统 HTTP {error.code}。", unknown=True, http_status=error.code) from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise KingdeeClientError("kingdee_network_error", "目标系统请求网络失败。", unknown=True) from error
        try:
            value = json.loads(raw.decode("utf-8"), parse_float=Decimal if preserve_decimals else float)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            text = raw.decode("utf-8", errors="replace").strip()
            if text.startswith("response_error"):
                raise KingdeeClientError(
                    "kingdee_server_error",
                    _compact_server_error(text),
                ) from error
            raise KingdeeClientError("kingdee_invalid_response", "目标系统返回不是有效 JSON。", unknown=True) from error
        if allow_list and isinstance(value, list):
            return value
        if not isinstance(value, dict):
            raise KingdeeClientError("kingdee_invalid_response", "目标系统返回结构不是对象。", unknown=True)
        return value


def _extract_data_centers(response: dict[str, Any] | list) -> list[KingdeeDataCenter]:
    """Parse the observed direct array and known catalog envelopes strictly.

    The deployed AccountService returns a direct list; legacy fixtures use
    ``Result``, ``Result.Result``, ``Result.DataCenterList`` or ``Data``.
    Every row still requires a stable nonempty Id and Name. Unknown shapes
    must never become misleading account options.
    """
    payload: Any = response
    if isinstance(response, list):
        pass
    elif not isinstance(response, dict):
        raise KingdeeClientError("kingdee_invalid_response", "目标系统账套目录响应结构不受支持。", unknown=True)
    elif isinstance(response.get("Result"), list):
        payload = response["Result"]
    elif isinstance(response.get("Result"), dict):
        result = response["Result"]
        status = result.get("ResponseStatus")
        if isinstance(status, dict) and "IsSuccess" in status and not _as_bool(status.get("IsSuccess")):
            raise KingdeeClientError("kingdee_catalog_failed", _error_message(response), unknown=True)
        if isinstance(result.get("Result"), list):
            payload = result["Result"]
        elif isinstance(result.get("DataCenterList"), list):
            payload = result["DataCenterList"]
        else:
            raise KingdeeClientError("kingdee_invalid_response", "目标系统账套目录响应缺少数据中心列表。", unknown=True)
    elif isinstance(response.get("Data"), list):
        payload = response["Data"]
    else:
        raise KingdeeClientError("kingdee_invalid_response", "目标系统账套目录响应结构不受支持。", unknown=True)

    if not payload or not isinstance(payload, list):
        raise KingdeeClientError("kingdee_catalog_empty", "目标系统服务未返回可选择的账套。", unknown=True)
    rows: list[KingdeeDataCenter] = []
    seen: set[str] = set()
    for item in payload:
        if not isinstance(item, dict) or not isinstance(item.get("Id"), (str, int)) or not isinstance(item.get("Name"), str):
            raise KingdeeClientError("kingdee_invalid_response", "目标系统账套目录行缺少 Id 或 Name。", unknown=True)
        account_id = str(item["Id"]).strip()
        name = item["Name"].strip()
        number = str(item.get("Number", "")).strip() if item.get("Number") is not None else ""
        if not account_id or not name or account_id in seen:
            if account_id in seen:
                continue
            raise KingdeeClientError("kingdee_invalid_response", "目标系统账套目录包含空白或重复标识。", unknown=True)
        seen.add(account_id)
        rows.append(KingdeeDataCenter(account_id=account_id, name=name, number=number))
    return rows


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _safe_urlopen(request, *, timeout: float):
    """Open one request without following redirects."""
    opener = urllib.request.build_opener(_NoRedirectHandler)
    return opener.open(request, timeout=timeout)


def _extract_operation_result(operation: str, response: dict[str, Any]) -> KingdeeOperationResult:
    result = response.get("Result") if isinstance(response.get("Result"), dict) else response
    status = result.get("ResponseStatus") if isinstance(result.get("ResponseStatus"), dict) else {}
    success = _as_bool(status.get("IsSuccess"))
    if "IsSuccess" in result:
        success = _as_bool(result.get("IsSuccess"))
    data = status.get("SuccessEntitys")
    entity = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
    fid = (
        entity.get("Id")
        or entity.get("FID")
        or result.get("Id")
        or result.get("FID")
    )
    bill_no = (
        entity.get("Number")
        or entity.get("BillNo")
        or result.get("Number")
        or result.get("BillNo")
    )
    if not fid and isinstance(result.get("NeedReturnData"), list):
        returned = result["NeedReturnData"]
        if returned and isinstance(returned[0], dict):
            fid = returned[0].get("Id") or returned[0].get("FID")
            bill_no = bill_no or returned[0].get("Number") or returned[0].get("BillNo")
    return KingdeeOperationResult(
        operation=operation,
        success=success,
        fid=_as_text(fid),
        bill_no=_as_text(bill_no),
        response=response,
    )


def _error_message(response: dict[str, Any], *, operation: str = "save") -> str:
    status = response.get("Result", {}).get("ResponseStatus") if isinstance(response.get("Result"), dict) else None
    errors = status.get("Errors") if isinstance(status, dict) else None
    if isinstance(errors, list):
        messages = [item.get("Message") for item in errors if isinstance(item, dict) and item.get("Message")]
        if messages:
            return "；".join(str(item) for item in messages)[:500]
    labels = {"save": "保存", "group_save": "分组保存", "submit": "提交", "audit": "审核", "push": "下推", "view": "查看",
              "unaudit": "反审核", "delete": "删除"}
    return str(response.get("Message") or f"目标系统{labels.get(operation, operation)}失败。")[:500]


def _login_error_message(response: dict[str, Any]) -> str:
    return str(response.get("Message") or response.get("msg") or "目标系统登录失败。")[:500]


def _compact_server_error(text: str) -> str:
    return " ".join(text.split())[:500]


def _as_text(value: Any) -> str | None:
    return None if value is None else str(value)


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def _env_float(name: str, default: float, *, minimum: float) -> float:
    try:
        return max(float(os.getenv(name, str(default))), minimum)
    except ValueError:
        return default
