# 集成任务真实回归自动化

## 测试层次
1. 单元/合成接口回归：不接触业务环境，适合每次代码修改自动运行。
2. 真实只读预检：复制选定运行库，核对目标绑定、动态字段目录、来源完整单据和原筛选表达式。默认没有目标写入。
3. 显式授权真实写入：原应用ASGI网关、用户名密码登录/JWT、业务服务、真实来源驱动与真实目标HTTP接口。没有模拟目标响应；不运行调度器，不占用工作台端口。
4. 必要时单独进行目标适配器协议探针。更换测试对象编码、修正单位引用等探针不能冒充原任务原样通过；须保留差异、原响应及目标回读。

## 边界
- 范围按目标主机和账套双白名单。URL跳转被禁止，不能把允许的目标当作访问其他目标的入口。
- 工具只修改独立证据目录中的数据库副本。不会启用用户原任务、发布草稿、改NX记录或运行后台采集。
- 默认只读。执行命令必须显式带`--allow-target-write`；测试环境也会真实产生业务单据。
- 不删除原outbox/幂等记录。未知结果先查询；既有对象保护属于有效保护，不算新建成功。
- 结果文件存在则拒绝再次执行同一轮。新轮次前应先查旧命令、确认无未知结果，并重新只读审计；不得靠更换目录/命令名绕过未确认状态。
- 完整数据库、预览报文和目标View数据仅保存在本机证据目录。禁止把凭据、业务样本和数据库上传公开仓库。
- 当前来源审计使用已有SQL Server来源适配器。目标是金蝶；不宣称覆盖其他适配器。
- ASGI模式覆盖真实应用的路由/鉴权/业务链路，但不覆盖NX模板、真实TCP监听、浏览器或GUI。它不等于NX端端到端验收。

## 使用（PowerShell）
在源码目录执行，先将变量替换为实际选定的测试环境：

```powershell
$repo = 'E:\jev狗头军师\Jev-workspace'
Set-Location -LiteralPath $repo
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = Join-Path $repo 'backend\src'
$python = Join-Path $repo 'backend\.venv\Scripts\python.exe'
$source = '<选定候选或运行目录，包含sqlite.db/cache.db/JEV_SC.db>'
$evidence = Join-Path $repo 'backend\dist\evidence\live-regression-<唯一批次>'
$targetHost = '<明确获准的测试目标主机>'
$account = '<明确获准的测试账套ID>'

# 新批次：SQLite backup一致性快照 + 真实只读预检
& $python scripts/integration_live_regression.py `
  --initialize-from $source --evidence $evidence --host $targetHost --account $account

# 检查audit.json中的选定样本和目标绑定后，再显式执行真实写入
& $python scripts/integration_live_execute.py `
  --evidence $evidence --host $targetHost --account $account --allow-target-write
```

工具为测试副本初始化临时登录身份，不读取或重置用户原身份，口令不输出。执行时任务必须已发布；未启用的已发布任务只在副本内临时启用，原状态记录在结果中。

## 后续复测
确认原命令状态后，可输出新的只读审计文件：

```powershell
& $python scripts/integration_live_regression.py `
  --evidence $evidence --host $targetHost --account $account --audit-output audit-round2.json
```

再人工核对该文件并选择有必要复测的任务；执行时用`--audit-file audit-round2.json --run-name round2 --allow-target-write`。同一轮结果不得覆盖。工具仍通过原命令状态、来源身份和目标查重保护，不能保证任意更换批次名就具有重试安全性。

## 结果解释
- `delivered_verified`：本轮投递成功且目标回读满足动作；分组检查存在性，不要求并不存在的审核状态。
- `existing_verified`：复用已有命令，目标核验通过；不是本轮新建。
- `delivered_unverified` / `target_status_mismatch`：接口成功但目标尚未证实或状态不符，不得判绿。
- `failed_or_blocked`：保留具体原因，区分已有对象、配置、数据、目标业务校验。
- `unknown_requires_review`：5xx/未知状态需查询，禁止自动再次写入。
- `blocked_preflight`：无合格来源样本或预检失败，没有真实新建覆盖。
- `excluded`：非白名单或不在授权范围。

`target-operations.jsonl`在每个写请求前落盘started标记，之后记录真实响应或异常；登录口令、JWT和目标会话标识不记录。字段回读需检查关键业务值，不能只判断HTTP 200。

## 持续执行建议
- 每次改动自动跑合成回归和工具安全门禁。
- 构建候选后执行一次只读真实预检，保存当前绑定与任务指纹。
- 真实写入使用明确选定的测试数据、唯一编码及持久证据，手动批准批次；目前不启用无审批定时写入。
- 失败优先分清：目录缺字段 / 映射缺字段 / 引用编码错误 / 来源空值 / 动态赋值顺序 / 关账及审批规则。
- 日期、数量、单位换算、来源筛选和发布配置不得为了把测试变绿而擅改。

## 已补齐的定位调用（2026-12-05第二轮）
预检从已发布任务的trigger_selector读取定位方式，并从配置的来源主表字段读取实际business_no；执行时显式发送record_id或business_no，不用目标FBillNo猜来源定位值。任务只接受自己配置的参数类型，禁止两种值同时传入。历史轮次缺少external_selector时仅兼容record_id任务；business_no任务须重新生成预检证据。

## 2026-12-07：自动诊断与只读回读

### 预检范围
- `source_filter_observation` 只读统计已发布过滤字段分布，区分“没有来源数据”和“新样本不符合当前筛选”；不会改 RTID/状态或放宽筛选。
- `reference_preflight` 根据实际目标元数据核对引用编码、可用状态。明确不存在/停用的引用标为 `blocked_target_references`。类型受控引用按报文中的控制字段查真实资料目录，不把类型占位目录当业务对象。
- 不能核实的目录（例如部分分组协议）保留 `unverified`，不自动猜编码或按近似名称替换。

### 成功定义加强
`delivered_verified` / `existing_verified` 同时需要目标动作状态核实和实际发送字段回读一致。对照使用 outbox 的公开 `data` 字段、目标实时元数据 EntryName/PropertyName 和 View 结果，而非重新计算的预览。

明细按整行多重集比较，目标调整行顺序可以通过，但单位/数量错行、重复行和缺行不通过。多语言字段使用本次连接语言；缺元数据/歧义/不支持结构标为 `unverified`，不能算通过。仅比较提交字段不能证明省略的目标默认值。

- `*_with_warnings`：目标动作及已传字段通过，但原响应仍有警告，不能称“无告警业务闭环”。金蝶 `IsSuccess=true` 与非空 Errors 可以同时出现。
- 历史命令的 Save/Submit/Audit/Push 警告从 outbox response 读取；幂等命中不应丢失原警告。
- 组织关账与单据结案分别分类，不建议通过改业务日期规避。

### 不重投的回读工具
```powershell
& $python scripts/integration_live_recheck.py `
  --evidence $evidence --host $targetHost --account $account `
  --execution execution-<原批次>.json --output recheck-<新批次>.json
```

工具只允许登录、元数据读取和查询类目标请求；禁止 Save/Submit/Audit/Delete 及网络重定向。执行文件、输出和可选默认断言文件必须在当前证据目录内，输出不可覆盖。逐条校验命令所属任务、原目标绑定与当前连接一致、表单未变；服务初始化/关闭异常也恢复只读拦截器。无需重新执行任务、重新预览或人工解锁。

默认传播需要另给经核对的断言文件：
```json
{
  "<测试任务ID>": {
    "Model": {
      "SubHeadEntity1": {"FStoreUnitID": {"FNumber": "<已确认单位编码>"}}
    }
  }
}
```
加 `--expectations defaults.json` 后，报告分别包含 `field_verification`（实际已传字段）和 `default_verification`（指定默认字段）。两者都通过，才可对指定字段作通过结论。只读工具的进程正常退出只表示报告生成；自动化调用方必须检查每条状态、目标动作和警告，不能把退出码0直接解释成业务成功。

### 回归层次与剩余边界
1. 合成测试覆盖主机/账套白名单、禁写、禁止跳转、输出保护、任务归属、原绑定/表单漂移、资源异常恢复、字段比较和告警分类。
2. 私有真实录制重放对正确样本及错误单位/数量/重复明细/错误默认断言进行验证，不把业务原文加入仓库。
3. 授权真实回读验证工具与目标协议；新写入仍须显式批准和真实来源样本，不能自动放行未知投递或清理幂等记录。
4. 该自动化达到本轮已核实场景的可重复诊断与字段回读，不等于覆盖全部目标对象、嵌套异构明细、下游财务单据或 NX 全流程。

### 可重复执行的工程回归
在源码根目录执行（不会主动触发真实目标写入）：
```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = "$PWD/backend/src"
& backend/.venv/Scripts/python.exe -m pytest `
  backend/tests/test_live_regression_diagnostics.py `
  backend/tests/test_live_regression_tools.py `
  backend/tests/test_live_regression_recheck.py -q
& backend/.venv/Scripts/python.exe -m pytest backend/tests -q -ra
```
全量测试期间冻结被测代码及测试夹具；不得在长时间回归过程中修改模块后将混合版本的结果作为最终验收。以代码哈希不变的完整复跑结果为准，保留先前失败证据。

## 用户确认的退货价格验收（2026-12-07追加）

用户已明确直接按采购退货来源price/taxPrice供值，不再讨论价格来源。默认不要求由JEV去查采购订单或发票价格，也不替代正常业务配置。

真实执行后使用只读复核：
```powershell
& $python scripts/integration_live_recheck.py `
  --evidence $evidence --host $targetHost --account $account `
  --execution execution-<新退货批次>.json --output payable-prices-<新批次>.json `
  --verify-return-payables
```

结果中的`field_verification`与`payable_price_verification`必须分别检查。后者按退货FID+分录ID+来源表核对应付关联，再比较两价格；不是按单号碰巧查到应付就通过。`verified`只表示指定关联行的价格有值且一致，不代表应付单已经审核，也不代表采购发票/付款全流程通过。

`not_generated`表示未找到精确关联分录；`mismatch`表示应付价格为零或与已提交且回读一致的退货价格不同；`unverified`表示原命令没提交价格、元数据/读取缺失或当前一对一验收不支持的分裂/合并关系。禁止用主单审核成功覆盖这些结果。

同一成功来源记录不能为了测新价格重复创建退货。没有未消费样本时，继续完成映射、预览和工具回归，单独报告真实新写入待新样本，不能伪造业务通过。

## 自动执行验收已包含下游价格（2026-12-07继续推进）
`integration_live_execute.py` 对包含Audit动作的采购退货任务自动执行应付价格核验，不需要另传开关。主单结果保留为`primary_result`，如果应付核验未通过，最终`result`为`payable_prices_mismatch`、`payable_prices_not_generated`或`payable_prices_unverified`。未知/失败的主命令不会因下游读成功而升级成通过。

执行结束后的查询与核验阶段禁止任何目标写入，仍保持精确主机/账套守卫。原命令所属任务、原目标绑定和目标表单必须匹配；不能用当前重新配置的任务去解释旧命令。

旧命令复查仍用`integration_live_recheck.py --verify-return-payables`；它不会再次执行网关。用已有单据测试新核验代码时，应优先该只读路径，不能为了检查报告格式重新投递原单。
