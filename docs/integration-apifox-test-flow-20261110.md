# JEV 集成任务 Apifox 回归流程（2026-12-18）

> 本文取代 2026-11-12 旧版流程。旧版 API-Key 换短期令牌、URL access_token 及旧 NX 外部路径均已停用。当前接口契约见 `integration-nx-apifox.openapi.json`。

## 目标

为所有集成任务建立 Apifox 场景，从本机 Apifox CLI 运行。已发布任务使用独立且经查重的新测试样本，草稿验证发布门禁。NX 界面新增、审核、触发和回填单独验收。

## 当前接口

1. 登录：`POST /v1/auth/login`，JSON `{ "username": "{{jev_username}}", "password": "{{jev_password}}" }`。
2. 从响应提取 `access_token`，后续使用 `Authorization: Bearer {{jev_access_token}}`。`csrf_token` 不是 Bearer access token，也不能代替它。
3. 执行：`POST /g/modules/integration/executions`，Content-Type 为 `application/json`，Body 为 `{ "task_id": "<当前已发布任务ID>", "record_id": "<唯一测试RecordID>" }`。若任务明确配置业务单号定位，才用 `business_no` 替代 `record_id`。任务标识放 Body，禁止拼进 URL。
4. 查询仅保留三种明确方式：`GET /g/modules/integration/commands?command_id=<本次返回command_id>` 回查 JEV 原命令；`?task_id=<任务ID>&target_id=<金蝶内码>` 按金蝶内码读取目标；`?task_id=<任务ID>&target_number=<金蝶编码或单号>` 按金蝶编号读取目标。来源 `RecordID` 仅用于执行触发，不是查询参数。每次只选一种方式，不能混用。
5. 只读运行摘要：`GET /g/modules/integration/runs/{run_id}`。

公共网关调用需要管理员 Bearer JWT，且网关已启用并允许该来源 IP。Apifox CLI/Runner 必须运行在能访问 JEV 的主机上；本机运行用 `http://127.0.0.1:8766`，远程 Runner 的 `127.0.0.1` 指向 Runner 自己。

## 全任务清单建立规则

- 从 JEV 已认证管理接口或当前运行库的只读快照核对任务 ID、名称、发布版本、启用状态、目标类型和触发方式。
- 真实投递须先核对授权测试目标和来源隔离配置。已发布但停用的任务仅在隔离副本中启用。未发布草稿校验 HTTP 200、`success=false` 和 `details.new_dispatch_started=false`。
- 每项业务投递使用独立的新样本。同一 RecordID 再次调用仍是新的写请求；已有 kdCode 时默认更新原单。仅新建场景建议显式传 `operation=insert`。
- 源记录经目标查重确认不存在，且来源数据完整、引用有效后才执行。来源样本不足时先按已批准的隔离回归流程复制/构造，不能改正式单或仅换 RecordID。
- 为每个任务创建可独立运行的 Apifox 场景；一个任务成功后核对投递动作、目标内码/单号、字段回读、审核身份与真实金蝶状态。基础资料按目标实际操作校验；不可把不适用的审核流程算作失败或伪称审核成功。
- 首轮成功后必须使用 GET 核对，不以重复 POST 代替只读回查。写请求超时或 `unknown` 时先查命令、核对金蝶；明确业务拒绝则按实际原因修正，已保存的内码须先核实，避免误作新增。

## 逐任务记录

每个场景保存：任务 ID/名称/发布版本、来源样本身份、Apifox 场景 ID、运行报告、HTTP 状态、command_id、delivery_status、目标 FormId/内码/单号、金蝶最终状态是否已核实、关键目标字段、创建/审核身份、幂等重放结果、失败或跳过原因。密码、Apifox 访问令牌、JEV JWT、连接串及原始敏感业务数据不得放进仓库、报告或共享环境。

## Apifox 项目

- 项目 **Jev**（8953402），分支 `main`。在「接口管理」查看「身份认证」和「集成服务」，在「自动化测试 → 集成任务回归」查看每条任务的场景。
- `JEV 本机` 指向 `127.0.0.1:8766`，用于工作台同机联调。`JEV 隔离回归` 指向 `127.0.0.1:18876`，用于在本机启动隔离回归进程后执行。
- 每个场景在本地填写 `jev_username`、`jev_password`；业务场景另填 `jev_sample`，值为该任务配置的 RecordID 或业务单号。场景自行提取访问令牌。共享环境只保存环境地址。
- 已投递目标使用「14 已投递任务回查」场景。本地变量为登录参数及 `jev_command_id`、`jev_task_id`、`jev_target_id`、`jev_expected_status`。分组保存使用 `saved`，已审核业务使用 `audited`。
- 执行请求发出前，仅保留该任务所需的定位字段。原命令查询仅传 `command_id`；金蝶回读传 `task_id` 与 `target_id` 或 `target_number` 二选一。来源 RecordID 不用于命令查询。Apifox 自动带入的空参数也会触发 JEV 参数校验。

## NX主表/明细回填（响应 contract v2）

NX新增记录没有金蝶内码时不做预查询；保存NX来源记录后直接调用执行接口。响应里的 `record_id` 对应来源主表行，`kingdee_fid` 是金蝶主表内码（写入NX `kdCode`），已核验的 `kingdee_document_status` / `kingdee_document_status_name` 才能用于 `kdStatus`。投递状态 `delivery_status` 不等同目标状态。

执行和目标查询响应均为精简结构，不再返回重复的 `responseJson`；非适用字段省略。仅目标只读查询返回结构化 `target_data`（不再是 JSON 字符串）。`kingdee_entry_ids` 来源于金蝶目标元数据的分录主键和当前View顺序；不能仅凭数组序号推断NX明细行身份。逐分录回填前必须验证目标实体与稳定明细身份对应。Apifox/JEV版本切换后，NX公式应从旧的 `responseJson`/`target_data_json` 迁移到v2顶层字段。

## 全任务通用操作与响应（2026-12-18）

- [按组织重提与现场验收](development/部署核对-20261217/18-NX投递回执与现场验收.md)：单组织用 `org_code`，共享主档用 `org_codes`（2–5 个不同组织）。多组织 POST 只返回 `success`、`message`、`delivery_status`；修正后原请求重提，不传批次号或补办号。下述具体动作及身份字段针对单组织。

- [分步动作手动联调](development/JEV-INTEGRATION-SPLIT-ACTIONS-20261214.md)：在同一 POST 里分别传 `save`、`submit`、`audit`、`unaudit`，每次只写一步。首次保存后先在 NX 回填 `kdCode` 才能对原单操作。存货组不适用提交、审核和反审核。采购订单 v26 默认只保存，不能再按已审核断言。不要将审核和反审核串入无人值守的回归场景。
- 原 POST 请求不传 `operation` 等同 `auto`：组织共享主档以 JEV 分账套绑定为准；单据来源主表 `kdCode` 空或零新增，否则按原内码更新。仅新增用 `insert`，仅更新用 `update`。需要删除时，在来源仍能查询时显式传 `delete`。保留原任务选择器，不允许传目标 FID。删除成功会返回原内码，不能把它当作新内码回填。
- 执行 POST 只用本次 `success=true` 继续，`message` 仅展示；不要依据 HTTP 200、动作名称或状态文案判断成功；金蝶明确拒绝用 `failed_operation`、`error_code`、`message`、`action`。重复编号统一为 `duplicate_number`；部分完成看 `completed_operations`。执行前拒绝为 `rejected`；超时等 `unknown` 不代表写入失败，禁止自动重投。
- 独立查询只看 `kingdee_query_status=found/not_found`、`kingdee_document_exists=true/false` 及目标数据；不返回投递、回填状态。只在适用时读取审核状态和分录。HTTP 502 或 409 不代表目标不存在。按 `command_id` 才追溯某次调用，HTTP 200 表示查到了这条历史，并不说明当次投递成功。
- 详见[通用响应及原单操作回归](development/JEV-INTEGRATION-MUTATIONS-20261214.md)。本地 OpenAPI 文件更新不等于已经向远端 Apifox 项目导入；不得把 delete 示例加入无条件自动执行的场景。

2026-12-15：原 `kingdee_entry_ids` 仍只含根明细。子明细单独读取 `kingdee_subentry_ids`，每项 `parents` 从根明细到直接父行排序，按实体与内码匹配，绝不按同级 `index` 直接回填。无子行省略此字段。见[子分录示例与验收记录](development/JEV-通用报文组装器-引用维度与子分录验收-20261215.md)。
