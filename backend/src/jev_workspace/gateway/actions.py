"""Static Python module actions. No user-provided imports, URLs or admin proxying."""

from pydantic import BaseModel, ConfigDict, Field

from . import ding_admin
from .business import CATALOG as BUSINESS_CATALOG
from .business import matches_business_path
from .sql import GatewayError

PREFIX = "modules/"
CATALOG = (
    {"id": "collection.run", "module": "collection", "method": "POST",
     "path": "/g/modules/collection/run", "title": "触发已发布同步或考勤任务",
     "authorization": "管理员或采集账户JWT；任务执行及来源/目标权限",
     "formats": ["application/json"],
     "example": {"json": {"task_id": "published-task-id", "version": 1, "request_id": "caller-unique-request-0001"}},
     "retry": "同次重试保持request_id及版本不变，查询原运行记录；中断后先核对目标",
     "body": {"task_id": "同步任务或考勤任务的已发布任务 ID", "version": "已发布版本号", "request_id": "16至80位唯一请求编号；重试必须保持相同编号"}},
    {"id": "collection.run_status", "module": "collection", "method": "GET",
     "path": "/g/modules/collection/status", "title": "查询同步或考勤任务运行状态",
     "authorization": "管理员或采集账户JWT；非管理员仅查自己发起且有任务读取权限的回执",
     "formats": ["query"], "query": {"run_id": "触发接口返回的运行ID"}, "example": {"query": {"run_id": "0123456789abcdef0123456789abcdef"}}},
) + BUSINESS_CATALOG + ding_admin.CATALOG


class RunInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    version: int = Field(ge=1, strict=True)
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{16,80}$")


class StatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")


def invoke(app, gateway, actor, path, method, values, request_format, audit=None, *, session_valid=lambda: False):
    from ..collection.activity import CollectionBusy
    from ..collection.execution_authority import CollectionAuthorizationError
    from ..collection.repository import CollectionConflict
    if actor.role not in {"admin", "collection"}:
        raise GatewayError("当前账户没有采集模块权限；网关SQL授权不会授予业务权限。", 403, "forbidden")
    # Upgrades must not silently shadow an older user-defined SQL endpoint.
    if any(item.get("path") == path for item in gateway.store.list("endpoints")):
        raise GatewayError("此路径与历史SQL接口冲突；请管理员在网关核对并改名或删除旧配置，未触发业务。", 409, "module_path_conflict")
    if matches_business_path(path):
        raise GatewayError("模块动作的HTTP方法不匹配。", 405, "method_not_allowed")
    ding = path.startswith(ding_admin.PREFIX)
    match = path == "modules/collection/run"
    query = path == "modules/collection/status"
    if not match and not query and not ding:
        raise GatewayError("模块动作不存在。", 404, "not_found")
    if method != ("GET" if query else "POST"):
        raise GatewayError("模块动作的HTTP方法不匹配。", 405, "method_not_allowed")
    if (match or ding) and request_format != "json":
        raise GatewayError("模块动作只接受JSON对象。", 415, "unsupported_media_type")
    if audit is not None:
        audit["caller"] = actor.username
    gateway.access.check_rate({"id": "module:" + actor.username, "rate_limit_per_minute": 60, "rate_limit_burst": 10})
    service = getattr(app.state, "collection_service", None)
    if service is None:
        raise GatewayError("采集服务未就绪。", 503, "module_unavailable")
    try:
        if ding:
            result = ding_admin.invoke(service, gateway, actor, path, values, session_valid)
            if audit is not None:
                audit["row_count"] = len(result.get("rows", result.get("items", [])))
        elif query:
            body = StatusInput.model_validate(values)
            result = {"run": service.public_run(body.run_id, actor=actor)}
        else:
            body = RunInput.model_validate(values)
            result = service.start_public(body.task_id, body.version, body.request_id, actor=actor)
        if audit is not None:
            audit["execution_status"] = 200
        return result
    except CollectionAuthorizationError:
        raise GatewayError("采集执行权限已变化，请核对账户授权。", 403, "forbidden") from None
    except (CollectionBusy, CollectionConflict) as error:
        raise GatewayError(str(error), 409, "collection_conflict") from None
    except ValueError:
        raise GatewayError("采集参数或已发布配置无效，请核对后重试。", 422, "invalid_parameters") from None
