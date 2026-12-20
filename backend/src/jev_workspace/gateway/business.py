"""Static public aliases for existing Python business handlers, never HTTP proxying."""
import json
import re

from ..public_contracts import LEGACY_BUSINESS_PATHS
from ..security import assert_same_origin, request_session
from .sql import GatewayError

CATALOG = (
    {"id": "ocr.status", "module": "ocr", "method": "GET", "path": "/g/modules/ocr/status",
     "title": "读取OCR状态", "authorization": "管理员 JWT", "formats": ["query"], "example": {}},
    {"id": "ocr.templates", "module": "ocr", "method": "GET", "path": "/g/modules/ocr/templates",
     "title": "读取识别模板", "authorization": "管理员 JWT", "formats": ["query"], "example": {}},
    {"id": "ocr.template_recognize", "module": "ocr", "method": "POST", "path": "/g/modules/ocr/recognitions",
     "title": "按模板识别图片", "authorization": "管理员 JWT；不开放样本校正或模板修改",
     "formats": ["multipart/form-data", "application/x-www-form-urlencoded"],
     "example": {"files": {"image": "sample.jpg"}, "form": {"template_id": "template-id-from-list", "requested_side": "auto", "reveal_sensitive": "false"}},
     "body": {"image": "图片文件或纯Base64", "template_id": "先读取识别模板获取", "requested_side": "auto/front/back", "reveal_sensitive": "默认false", "return_image": "可选规范图片", "print_mode": "可选打印模式", "corners": "可选四角JSON"},
     "retry": "仅识别，不写入外部业务系统；12MB原图限制及模板规则保持不变"},
    {"id": "ocr.normalize", "module": "ocr", "method": "POST", "path": "/g/modules/ocr/images/normalize",
     "title": "规范裁剪图片", "authorization": "管理员 JWT；不运行OCR、不保存图片",
     "formats": ["multipart/form-data", "application/x-www-form-urlencoded"],
     "example": {"files": {"image": "sample.jpg"}, "form": {"template_id": "template-id-from-list", "output_type": "base64"}},
     "body": {"image": "图片文件或纯Base64", "template_id": "身份证或银行卡模板", "corners": "可选四角JSON", "print_mode": "可选打印模式", "output_type": "base64返回JSON；binary返回image/jpeg"},
     "retry": "只裁剪图片，无业务投递；二进制响应不套JSON外壳"},
    {"id": "integration.execute", "module": "integration", "method": "POST",
     "path": "/g/modules/integration/executions", "title": "执行已发布集成任务",
     "authorization": "管理员 JWT；执行已发布且启用的任务",
     "body": {"task_id": "已发布任务标识", "record_id": "按RecordID定位时填写",
              "org_code": "单组织用 JSON 字符串，如 01；固定任务省略",
              "org_codes": "主数据（含仓库）：2–5 个已发布组织的 JSON 数组，与 org_code 互斥；所选账套执行同一个 operation，支持全部九种操作",
              "operation": "auto（默认）/ insert / update 按任务动作链；save 仅保存，submit 仅提交，withdraw 仅撤销提交，audit 仅审核，unaudit 仅反审核，delete 删除原单（已提交先撤销，已审核先反审核）",
              "business_no": "按业务单号定位时填写；与record_id互斥，须符合任务配置"},
     "formats": ["application/json", "query"],
     "example": {"json": {"task_id": "published-task", "record_id": "source-record", "operation": "auto"}},
     "retry": "仅提示时直接显示 message；后续动作依赖成功时才判断本次 success=true。主档修正后用原请求 auto 重新提交；单据结果不明先核对原单，不自动重试"},
    {"id": "integration.command", "module": "integration", "method": "GET",
     "path": "/g/modules/integration/commands", "title": "查询JEV命令历史或金蝶目标",
     "authorization": "管理员 JWT", "formats": ["query"],
     "example": {"query": {"command_id": "original-command-id"}},
     "query": {"batch_id":"查多组织汇总，可加 org_code 核对分支", "org_code":"仅配合 batch_id", "command_id": "JEV命令ID：查询历史，有目标内码和原绑定时核对金蝶状态", "task_id": "金蝶独立读取时，与下列一个标识组合", "target_id": "金蝶内码：独立读取目标", "target_number": "金蝶编码/单号：独立读取目标，歧义返回409"},
     "retry": "除批次外三种方式互斥：command_id；task_id + target_id；task_id + target_number。无JEV命令历史不代表金蝶目标不存在"},
    {"id": "integration.run", "module": "integration", "method": "GET",
     "path": "/g/modules/integration/runs/{run_id}", "title": "查询集成运行记录",
     "authorization": "管理员 JWT", "formats": ["query"], "example": {},
     "path_parameters": {"run_id": "原运行记录标识"},
     "retry": "只读已保存的运行摘要，不触发采集或投递；不存在返回404"},
    {"id": "ocr.recognize", "module": "ocr", "method": "POST",
     "path": "/g/modules/ocr/id-cards/recognitions", "title": "身份证识别",
     "authorization": "管理员 JWT；网关SQL账户不能调用",
     "formats": ["multipart/form-data", "application/x-www-form-urlencoded"],
     "example": {"files": {"image": "idcard.png"}, "form": {"id_card_side": "back"}},
     "body": {"image": "图片文件或Base64", "id_card_side": "front / back"},
     "retry": "只识别不投递；图片上限沿用OCR的12MB合同"},
)
CATALOG = tuple(item | {"legacy_path": LEGACY_BUSINESS_PATHS[item["id"]]} for item in CATALOG)
POLICIES = {"module_" + item["id"].replace(".", "_"): item for item in CATALOG}
PATHS = {item["path"].removeprefix("/g/") for item in CATALOG}


def matches_business_path(path):
    return any(re.fullmatch(re.escape(template).replace(r"\{run_id\}", "[^/]+"), path) for template in PATHS)


def register(router, *, legacy=False):
    # Reuse the original callable AND its declared request/response schemas.
    # The underlying service remains the only implementation of each business.
    from ..core.api.integration_trigger import (
        execute_external_task_fixed,
        get_command,
        trigger_router,
    )
    from ..core.api.integrations import integration_router, integration_run_status
    from ..core.api.nx_recognition import nx_recognition_router, recognize_for_nx
    from ..management import (
        ocr_normalize_image,
        ocr_recognitions,
        ocr_status,
        ocr_templates,
    )
    from ..management import router as management_router
    bindings = (("module_ocr_status", management_router, ocr_status),
                ("module_ocr_templates", management_router, ocr_templates),
                ("module_ocr_template_recognize", management_router, ocr_recognitions),
                ("module_ocr_normalize", management_router, ocr_normalize_image),
                ("module_integration_execute", trigger_router, execute_external_task_fixed),
                ("module_integration_command", trigger_router, get_command),
                ("module_integration_run", integration_router, integration_run_status),
                ("module_ocr_recognize", nx_recognition_router, recognize_for_nx))
    for name, origin, endpoint in bindings:
        contract = next(route for route in origin.routes if route.endpoint is endpoint)
        policy = POLICIES[name]
        path = LEGACY_BUSINESS_PATHS[policy["id"]] if legacy else policy["path"].removeprefix("/g")
        router.add_api_route(path, endpoint,
            methods=[policy["method"]], name=name, summary=policy["title"], deprecated=legacy,
            dependencies=contract.dependencies,
            response_model=contract.response_model, responses=contract.responses,
            openapi_extra=contract.openapi_extra, response_class=contract.response_class)


def actor_for(request):
    assert_same_origin(request)
    actor, _ = request_session(request)
    if actor is None:
        raise GatewayError("请携带有效Bearer JWT。", 401, "unauthorized")
    if actor.role != "admin":
        raise GatewayError("当前账户没有此业务模块权限；网关SQL或采集授权不能授予该权限。", 403, "forbidden")
    return actor


def admit(service, actor, policy, *, path_params=None):
    path = policy["path"].removeprefix("/g/")
    concrete_path = path
    for key, value in (path_params or {}).items():
        concrete_path = concrete_path.replace("{" + key + "}", str(value))
    if any(item.get("path") in {path, concrete_path} for item in service.store.list("endpoints")):
        raise GatewayError("此路径与历史SQL接口冲突；请在网关核对旧配置，未触发业务。", 409, "module_path_conflict")
    service.access.check_rate({"id": "module:" + actor.username,
                               "rate_limit_per_minute": 60, "rate_limit_burst": 10})


def body_limit(request, policy):
    if any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
        raise GatewayError("请求参数不能重复。", 422, "invalid_parameters")
    if len(request.headers.getlist("content-type")) > 1 or len(request.headers.getlist("content-length")) > 1:
        raise GatewayError("请求内容类型和长度头不能重复。", 422, "invalid_parameters")
    if request.method == "GET":
        return 0
    if request.headers.get("content-encoding", "identity").lower() != "identity":
        raise GatewayError("不支持压缩请求体。", 415, "unsupported_media_type")
    if policy["module"] != "ocr":
        return 512_000
    from ..core.api.nx_recognition import MAX_FORM_BYTES, MAX_MULTIPART_BYTES
    media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if policy["id"] in {"ocr.template_recognize", "ocr.normalize"}:
        if media not in {"multipart/form-data", "application/x-www-form-urlencoded"}:
            raise GatewayError("OCR只接受图片文件表单或Base64表单。", 415, "unsupported_media_type")
        from ..ocr_images import MAX_BASE64
        return MAX_BASE64 * 3 + 65536
    if media == "multipart/form-data":
        return MAX_MULTIPART_BYTES
    if media == "application/x-www-form-urlencoded":
        return MAX_FORM_BYTES
    raise GatewayError("OCR只接受图片文件表单或Base64表单。", 415, "unsupported_media_type")


def validate_body(raw, request, policy):
    if not raw or policy["module"] == "ocr" or request.method == "GET":
        return
    media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media != "application/json":
        raise GatewayError("集成投递只接受JSON Body或Query参数。", 415, "unsupported_media_type")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError()
            result[key] = value
        return result
    try:
        value = json.loads(raw, object_pairs_hook=unique)
        if not isinstance(value, dict):
            raise TypeError()
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise GatewayError("请求须为不含重复字段的JSON对象。", 422, "invalid_parameters") from None
