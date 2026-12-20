"""Static NX directory catalog. The collection module owns object authorization."""
from fastapi import HTTPException
from pydantic import ValidationError

from .sql import GatewayError

PREFIX = "modules/dingtalk/"
_PAGE = {"cursor": 0, "size": 50}
_DEPT = {"department_id": "1"}
_STATUS = {"request_id": "nx-directory-request-0001"}
_PREVIEW = {**_STATUS, "rows": [
    {"row_id": "nx-1", "action": "user.update", "user_id": "example-user",
     "changes": {"department_ids": ["201", "202"], "title": "示例岗位"}},
    {"row_id": "nx-2", "action": "department.update", "department_id": "301",
     "changes": {"parent_id": "302", "name": "示例部门"}},
]}
_BATCH_NOTES = {
    "batch/preview": "只读预览。调部门须核对 diffs 中的完整前后集合及 retained（保留）、added（新增）、removed（移出）。"
                     "调整上级影响整棵子树，禁止自指、下挂子孙或同批依赖。仅 previewed 可确认，令牌有效 5 分钟。",
    "batch/confirm": "会实际写入，须开启网关受控写入。原样重传预览内容及令牌，确认保留所有兼职。"
                     "逐行检查回执；中断或 uncertain 时查 batch/status 并核对钉钉，不自动重发。",
    "batch/status": "仅查当前账户和应用的行级回执。HTTP 200 不保证全部成功；不确定行先核对目标，勿自动重发。",
}
_ROUTES = {
    "organization": ("查询钉钉授权根部门", {}),
    "departments/list": ("查询直属子部门", _DEPT),
    "departments/get": ("查询部门详情", _DEPT),
    "users/list": ("分页查询部门成员", {**_DEPT, **_PAGE}),
    "users/get": ("查询成员详情", {"user_id": "example-user"}),
    "employment/onjob": ("分页查询智能人事在职名单", _PAGE),
    "employment/dismissed": ("分页查询智能人事离职名单", _PAGE),
    "batch/preview": ("预览人员调部门、部门调整上级及资料修改", _PREVIEW),
    "batch/confirm": ("确认人员调部门、部门调整上级及资料修改", {**_PREVIEW, "preview_token": "请替换为预览返回值", "confirm": True}),
    "batch/status": ("查询自己的批次行级回执", _STATUS),
}
_FIELDS = {"application_ref": "钉钉应用ID", "department_id": "部门ID字符串", "user_id": "人员ID字符串",
           "cursor": "首次为0，后续用next_cursor", "size": "1至50", "request_id": "16至80位唯一请求编号",
           "rows": "1至20行，row_id 和同类目标不可重复。user.update 指定 user_id，changes 支持 name、title、job_number、"
                   "department_ids（非空、去重的部门 ID 字符串数组，完整集合替换，须列全保留的兼职部门；省略则不改）。"
                   "department.update 指定 department_id，changes 支持 name、parent_id（新上级 ID 字符串）。禁止删人。",
           "confirm": "人工核对预览后明确传 true；不接受数字或文本",
           "preview_token": "五分钟内有效的预览凭证"}


def entry(action, title, example):
    permission = "dingtalk.write" if action.startswith("batch/") else "dingtalk.read"
    body = {"application_ref": "example-app", **example}
    authorization = "管理员或采集账户JWT；同一应用 source.use + " + permission
    if action in {"batch/preview", "batch/confirm"}:
        authorization += "；调部门或调整上级还须 dingtalk.read"
    return {"id": "dingtalk." + action.replace("/", "."), "module": "dingtalk", "method": "POST",
            "path": "/g/" + PREFIX + action, "title": title, "formats": ["application/json"],
            "authorization": authorization, **({"retry": _BATCH_NOTES[action]} if action in _BATCH_NOTES else {}),
            "body": {key: _FIELDS[key] for key in body}, "example": {"json": body}}


CATALOG = tuple(entry(action, *definition) for action, definition in _ROUTES.items())


def invoke(service, gateway, actor, path, values, session_valid):
    from ..collection.ding_admin import Operation, OutsideScope
    from ..collection.ding_admin_contracts import REQUESTS
    from ..collection.repository import CollectionConflict
    from ..core.integrations.dingtalk.basic import DingTalkCancelled
    from ..core.integrations.dingtalk.errors import DingTalkApiError

    action = path.removeprefix(PREFIX)
    if action not in _ROUTES:
        raise GatewayError("钉钉动作不存在。", 404, "not_found")
    try:
        body = REQUESTS[action].model_validate(values)
    except ValidationError:
        raise GatewayError("钉钉请求字段或批次行无效。", 422, "invalid_parameters") from None
    try:
        return Operation(service, actor, action, body, session_valid, lambda: gateway.settings.gateway_allow_writes).execute()
    except HTTPException as error:
        raise GatewayError(error.detail, error.status_code, {401: "unauthorized", 403: "forbidden", 404: "not_found"}.get(
            error.status_code, "dingtalk_error")) from None
    except OutsideScope:
        raise GatewayError("不在配置的根部门范围内，或无法核实范围。", 403, "forbidden") from None
    except CollectionConflict:
        raise
    except DingTalkCancelled:
        raise GatewayError("钉钉操作超时，请核对批次状态。", 504, "dingtalk_timeout") from None
    except DingTalkApiError as error:
        raise GatewayError("钉钉调用未成功，请检查接口权限、范围及服务状态。", 502, "dingtalk_" + error.kind) from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise GatewayError("钉钉配置或响应不符合契约。", 502, "dingtalk_protocol") from None
