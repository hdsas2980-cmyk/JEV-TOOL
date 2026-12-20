"""Only reviewed domain explanations cross the HTTP boundary, never driver text."""
PUBLIC_MESSAGES = frozenset({
    "旧来源状态门禁尚未迁移；请将条件移至第三步筛选条件后重新保存。",
    "至少配置一个来源实体。", "配置名称不能为空。", "必须选择目标系统和目标业务类型。",
    "必须选择目标账套或目标环境。", "没有字段填充规则的配置不能启用。",
    "字段表达式必须指定字段路径。",
    "目标适配器没有提供当前业务字段目录。", "来源实体别名不能重复。",
    "多实体报文必须明确选择报文明细实体，不能猜测哪个关联实体代表明细行。",
    "来源读取失败，请检查网络、只读账号、TDS 版本及表字段配置。",
    "连接密码不可用，请恢复原数据目录的 .integration.key 或重新输入密码。",
    "数据中心绑定信息不完整，请核对目标连接。",
    "NX orgID 无效，请核对数据中心绑定。",
    "组织目标缺少完整、非敏感的连接身份。",
    "组织连接身份已经变化，须重新确认并发布。",
    "NX orgID、目标连接或数据中心重复，无法确定投递目标。",
    "组织连接须包含任务原目标，且属于同一金蝶服务环境。",
    "来源密码加解密失败，请使用原 Windows 账户或重新输入密码。",
    "未安装 SQL Server 连接组件，请运行项目安装脚本更新依赖。",
    "首次保存来源连接需要输入数据库账号密码。",
    "首次保存目标连接必须填写密码，后续留空保留原密码。",
    "目标连接不存在，请先在基本信息中保存目标连接。",
    "来源未配置，请先在工作台保存来源连接。",
    "来源连接名称必填且不能超过128字符。",
    "请填写用于唯一定位JU_VER记录的字段名。",
    "令牌字段不能同时作为行定位字段。",
    "请填写唯一行定位字段的值。",
    "刷新周期仅支持每1小时、6小时或12小时。",
    "表名、字段名仅支持字母、数字和下划线，且不能以数字开头。",
    "令牌字段必须为CHAR、VARCHAR、NCHAR或NVARCHAR类型。",
    "JU_VER令牌字段不存在或不唯一，请核对字段配置。",
    "JU_VER定位条件必须且只能匹配一行；未写入令牌。",
    "来源连接或令牌配置已变化，请重新保存后再刷新。",
    "令牌字段更新未确认恰好一行，已回滚。",
    "NX令牌写入失败，请检查数据库连接及JU_VER字段和更新权限。",
    "请先启用NX令牌同步并保存来源连接。",
    "来源连接不存在。",

    "已有来源连接不能修改服务器、数据库或端口；请新建连接 ID。",
    "来源 ID 必须是 1~64 位字母、数字、短横线或下划线。",
    "服务器必须是主机名、IP 或 SQL Server 实例名，不接受连接串。",
    "请配置来源数据库账号；JEV来源查询使用只读连接。",
    "TDS 版本应为 7.0 / 7.1 / 7.2 / 7.3 / 7.4。",
    "端口范围为 1~65535。",
    "库、表或字段名无效；只支持独立标识符，不接受 SQL。",
    "连接名称、数据中心 ID 和用户名必填，长度不超过128字符。",
    "新任务请先保存并校验，再显式启用。",
    "任务ID已存在，请重新载入或使用新的任务ID。",
    "目标登录验证失败，请检查地址、账套和凭据。",
    "目标地址必须是有效的 HTTP/HTTPS 服务根地址。",
    "请选择账套并填写目标账号。", "连接地址、账套或账号已改变，请重新填写密码。",
    "新连接或地址/账号已改变，请重新填写密码。",
    "读取远程账套失败，请确认服务已启用账套目录接口。",
    "远程账套目录为空，请确认指定地址已启用账套目录服务；不能手写账套 ID 绕过目录读取。",
    "已有目标连接不能改指其他服务或账套，请新增目标连接 ID。",
    "只读任务必须绑定独立目标连接；不会验证登录或写入目标。",
    "草稿或已停用配置不能创建只读任务。", "请先保存配置。",
    "来源连接不存在或绑定库不一致。", "只读计划要求配置的执行方式为 schedule。",
    "配置版本已改变，请重新载入后再创建只读任务。",
    "只读核查需要明确确认不会写入来源或目标。",
    "任务已不存在，请刷新任务列表。",
    "当前任务不属于已支持的目标系统只读核查对象。",
    "当前只支持已列出的八类目标系统任务。",
    "任务未绑定目标连接，请先在向导中选择账套并保存。",
    "业务路径已暂停或排除，未发起目标查询。",
    "目标只读核查失败或数据超限；未返回不完整结果，也未将失败视为空数据。",
    "请至少选择一个表头观察用匹配键和比较范围。",
    "单据必须选择主要分录的比较字段和匹配键，禁止用表头相同代替整单比较。",
    "比较字段必须来自已保存任务的同层级填充映射。",
    "匹配键必须包含在本次比较字段内。",
    "来源实体尚未配置唯一键；请在任务向导的数据来源步骤选择真实唯一键并保存。",
    "任务、来源或目标连接在读取期间改变，本次对账失效。",
    "两侧读取期间数据或来源元数据发生变化，结果失效；双读也不构成事务快照。",
    "业务路径尚未确认、已排除或已暂停；禁止预检和启用。",
})


def public_error(error: Exception) -> str:
    from .configuration_review import ConfigurationReviewError
    if isinstance(error, ConfigurationReviewError):
        return str(error)
    message = str(error)
    if message in PUBLIC_MESSAGES:
        return message
    if message.startswith(("令牌字段容量不足，", "NX令牌有效期必须为", "管理员身份不可用", "尚未设置管理员口令")):
        return message
    prefix = "缺少目标必填字段："
    if isinstance(error, ValueError) and message.startswith(prefix):
        # Only adapter-owned paths can be exposed, never arbitrary driver suffixes.
        from jev_workspace.core.integrations.kingdee.catalog import target_fields

        from .target_catalog import FORM_IDS
        fields = {}
        for kind in FORM_IDS:
            for field in target_fields("kingdee", kind):
                fields.setdefault(field.path, set()).add(field.label)
        missing = message[len(prefix):].split("、")
        if missing and all(path in fields for path in missing):
            return prefix + "、".join(
                f"{next(iter(fields[path]))}（{path}）" if len(fields[path]) == 1 else path
                for path in missing
            )
    return "配置或操作不符合业务规则，请检查必填项、连接和任务绑定。"


def configuration_issue(error: Exception) -> dict:
    """Return a safe, actionable editor issue for configuration validation."""
    message = public_error(error)
    raw = " ".join(str(error).split())[:1000]
    generic = "配置或操作不符合业务规则，请检查必填项、连接和任务绑定。"
    safe_prefixes = (
        "来源", "目标", "字段", "缺少目标必填字段：", "未知目标字段：",
        "关联", "存在未关联实体", "报文明细", "多实体报文", "筛选",
        "表达式", "函数表达式", "变量表达式", "配置", "必须选择",
        "至少配置", "没有字段填充", "执行方式", "定时执行", "Push",
        "采购入库 Push", "未启用 Push", "业务参数", "任务选项",
        "共享", "route_review", "mappings", "filters", "joins",
        "source_entities", "target_options", "目标动作参数",
    )
    if message == generic and raw.startswith(safe_prefixes):
        message = raw

    lowered = message.casefold()
    if any(token in message for token in ('组织','数据中心','orgID','org_code')):
        step, field, code = 'basic', 'organization_ids', 'organization_invalid'
    elif any(token in lowered for token in ("筛选", "filters")):
        step, field, code = "filters", "filters", "filter_invalid"
    elif any(token in lowered for token in ("目标字段", "字段填充", "映射", "mappings")):
        step, field, code = "mapping", "mappings", "mapping_invalid"
    elif any(token in lowered for token in ("来源实体", "来源主表", "关联", "joins", "source_entities", "明细实体")):
        step, field, code = "source", "source_entities", "source_invalid"
    elif "业务路径" in message or "route_review" in lowered:
        step, field, code = "basic", "target_options/route_review/state", "route_review_invalid"
    elif "trigger" in lowered or "定位规则" in message or "recordid" in lowered or "业务单号" in message:
        step, field, code = "basic", "target_options/trigger_selector", "trigger_selector_invalid"
    else:
        step, field, code = "basic", "configuration", "configuration_invalid"
    return {
        "severity": "error",
        "step": step,
        "field": field,
        "code": code,
        "message": message,
    }
