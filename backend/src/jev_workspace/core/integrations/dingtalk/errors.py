"""Structured legacy DingTalk errors. Never classify using provider message text."""
import re

MESSAGES = {
    "api": "钉钉接口返回错误；请核对接口参数及平台状态。",
    "credentials": "钉钉应用凭据无效；请核对 AppKey 与 AppSecret。",
    "token": "钉钉访问令牌失效；受控刷新未恢复，请检查应用凭据后重新执行。",
    "auth": "钉钉鉴权失败；请核对应用授权和接口权限。",
    "permission": "钉钉接口权限不足；请在应用后台核对通讯录或考勤读取权限。",
    "rate_limit": "钉钉接口限流；本次有限重试已结束，请稍后重新执行。",
    "quota": "钉钉接口调用额度不足；请核对企业调用额度，不会自动反复重试。",
    "busy": "钉钉服务繁忙；本次有限重试已结束，请稍后重新执行。",
    "protocol": "钉钉响应结构异常；未将不完整窗口写入目标，请核对接口响应契约。",
    "pagination": "钉钉分页异常或超过安全上限；未写入不完整窗口，请缩小人员或日期范围后核对。",
    "network": "钉钉接口网络请求失败；请检查网络与平台可达性。",
    "http": "钉钉接口 HTTP 请求失败；请检查网络与平台状态。",
    "redirect": "钉钉采集请求收到重定向，已拒绝跳转；请核对网络与平台端点，不会转发凭据。",
    "response_limit": "钉钉单次响应超过采集上限（2 MiB）；未写入不完整窗口，请缩小采集范围并核对接口契约。",
}
TOKEN_CODES = {40001, 40014, 42001}
RATE_CODES = {45009, 90002, 90005, 90006, 90007, 90018}


def numeric_code(value):
    if type(value) is int and -1 <= value <= 999999999:
        return value
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,9}", value):
        number = int(value)
        if number >= -1:
            return number
    return None


class DingTalkApiError(RuntimeError):
    """Safe public classification; optional legacy message is never persisted by runs."""
    def __init__(self, message=None, *, kind="api", code=None, subcode=None):
        self.kind = kind if kind in MESSAGES else "api"
        self.code, self.subcode = numeric_code(code), numeric_code(subcode)
        super().__init__(message or MESSAGES[self.kind])

    def public(self):
        return {"error_code": "dingtalk_" + self.kind, "message": MESSAGES[self.kind],
                "provider_error": {"code": self.code, "subcode": self.subcode}}

    @property
    def retryable(self):
        return self.kind in {"rate_limit", "busy"}


def response_error(response, *, token_endpoint=False):
    if not isinstance(response, dict):
        return DingTalkApiError(kind="protocol")
    code = numeric_code(response.get("errcode", response.get("errorCode", 0)))
    if code == 0:
        return None
    if code is None:
        return DingTalkApiError(kind="protocol")
    subcode = numeric_code(response.get("sub_code", response.get("subCode"))) if code == 88 else None
    effective = subcode if subcode is not None else code
    if token_endpoint and effective == 40001:
        kind = "credentials"
    elif effective in TOKEN_CODES:
        kind = "token"
    elif effective == 60011:
        kind = "permission"
    elif effective == 90020:
        kind = "quota"
    elif effective in RATE_CODES:
        kind = "rate_limit"
    elif effective == -1:
        kind = "busy"
    elif code == 88:
        kind = "auth"
    else:
        kind = "api"
    return DingTalkApiError(kind=kind, code=code, subcode=subcode)
