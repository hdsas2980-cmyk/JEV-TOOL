"""Per-application, bounded DingTalk request policy; never reads environment."""
from pydantic import Field, model_validator
from .contracts import Contract


class DingTalkRequestPolicy(Contract):
    page_size: int = Field(default=50, ge=1, le=100, strict=True)
    max_pages: int = Field(default=1000, ge=1, le=5000, strict=True)
    max_retry: int = Field(default=5, ge=0, le=10, strict=True)
    timeout_seconds: float = Field(default=15.0, ge=1, le=30, strict=True, allow_inf_nan=False)
    qps_interval_seconds: float = Field(default=0.2, ge=0.05, le=60, strict=True, allow_inf_nan=False)
    backoff_base_seconds: float = Field(default=2.0, ge=0.1, le=120, strict=True, allow_inf_nan=False)
    backoff_max_seconds: float = Field(default=60.0, ge=1, le=600, strict=True, allow_inf_nan=False)

    @model_validator(mode="after")
    def consistent(self):
        if self.backoff_max_seconds < self.backoff_base_seconds:
            raise ValueError("重试最大等待不能小于初始等待。")
        return self


def legacy_policy(values):
    """Reject incompatible limits rather than inherit the legacy client's clamps."""
    try:
        fields = DingTalkRequestPolicy.model_fields
        policy = {key: (int if key in {"page_size", "max_pages", "max_retry"} else float)(
            values["JEV_DINGTALK_" + key.upper()]) for key in fields}
        return DingTalkRequestPolicy.model_validate(policy)
    except (ValueError, TypeError, KeyError, OverflowError):
        raise ValueError("旧钉钉请求策略不符合采集安全范围（超时1～30秒、最多5000页、重试0～10次）；请核对后重新预览，参数未自动截断或替换。") from None
