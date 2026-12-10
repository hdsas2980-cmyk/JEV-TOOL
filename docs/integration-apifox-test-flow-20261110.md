# JEV 集成任务 Apifox 回归流程（2026-12-10）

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
- 真实投递须先核对授权测试目标和来源隔离配置。已发布但停用的任务仅在隔离副本中启用。未发布草稿校验 HTTP 409 和 `new_dispatch_started=false`。
- 每项业务投递使用独立的新样本。旧回归 RecordID 再跑只会验证幂等去重，不能算该任务的新业务回归。
- 源记录经目标查重确认不存在，且来源数据完整、引用有效后才执行。来源样本不足时先按已批准的隔离回归流程复制/构造，不能改正式单或仅换 RecordID。
- 为每个任务创建可独立运行的 Apifox 场景；一个任务成功后核对投递动作、目标内码/单号、字段回读、审核身份与真实金蝶状态。基础资料按目标实际操作校验；不可把不适用的审核流程算作失败或伪称审核成功。
- 完成首轮成功后，可使用完全相同来源记录做一次幂等重放；需证明未新增目标写入。发生 `unknown`、超时、409、人工核对提示或状态查询失败时，立即停止该样本，先查询原命令并核对金蝶，禁止改 ID 重投。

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
