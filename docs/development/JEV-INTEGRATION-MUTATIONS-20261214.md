# NX → JEV → 金蝶：全部集成任务的新增、更新、删除与查询

2026-12-14 · 实施与回归记录。本文件取代此前仅针对存货组的响应说明。所有任务共用请求、响应和命令追踪；只有目标主键、分录实体、状态及实际操作协议因对象不同而不同。

> 补充：[单步操作与 NX 手动联调](JEV-INTEGRATION-SPLIT-ACTIONS-20261214.md)。显式 `save` 和仅 Save 的任务更新均不自动反审核；`submit`、`audit`、`unaudit` 各自只执行一个动作。下文的原单更新链仅描述原有默认工作流，并非单步操作。

## 1. NX 如何调用

沿用 `POST /g/modules/integration/executions` 和管理员 Bearer JWT。任务必须已发布、启用，使用绑定的来源和目标；不另设解锁页面、历史命令防重锁或新的目标身份向导。现有管理员执行权限包含原单变更，**部署前要确认调用方及当前账套的内码归属**。不能把现有新增调用当作只新增的权限隔离。纯新增程序应显式发 `insert`。

按任务第一步配置，仅传 `record_id`（来源主表 RecordID）或 `business_no`（来源业务编号）之一。业务号以当前来源为准。支持 JSON 或 Query，不能混用。调用方不传金蝶内码、账套、SQL 或自定义动作链。

```json
{"task_id":"{{task_id}}","record_id":"{{record_id}}"}
```

```json
{"task_id":"{{task_id}}","business_no":"{{business_no}}","operation":"delete"}
```

| operation | 主表 kdCode 空、零 | 主表 kdCode 有有效内码 |
|---|---|---|
| 省略或 `auto` | 新增 | 更新原记录 |
| `insert` | 新增 | 返回 `source_already_bound`，不另建 |
| `update` | 返回 `source_identity_missing` | 只更新原记录 |
| `delete` | 返回 `source_identity_missing` | 只删除原记录 |

- 新增不用先查目标。`kdCode` 是 NX 主表自身内码，不是 `kdCode2`、父组、关联表或明细内码。缺列与值空不同；自动模式缺列时提示检查来源结构。非法内码不解析成批量操作。配置的来源过滤继续生效。
- 更新/删除先按任务当前绑定、对象、内码读取金蝶。`kdStatus` 是最近回填的快照，是否反审核以金蝶当前状态为准。找不到原单不转新增；查不到状态不能说记录不存在。切换账套时必须先核对 NX 内码是否仍指向本账套原记录，不按同编号自动认领。
- NX 删除事件必须在主表仍可定位、符合任务筛选时调用。删除不依赖 Save 字段、无关明细或单位计算；过滤如引用关联表仍要保留必要的关系。收到 `deleted` 且确认目标不存在后，再在 NX 本地删除或清理绑定。失败或结果未确认保留内码，不能据此清空来源。
- 仅修改 NX 数据不会自动调用 JEV。一次性金蝶 → NX 初始化不参与日常同步；NX 负责发起事件、判断响应、回填 `kdCode`、`kdStatus`、`kdEntryID`。JEV 不回写来源业务表。

## 2. 目标操作

| 目标 | 更新 | 删除 |
|---|---|---|
| 审核状态 C | UnAudit → 带原内码 Save → 按发布动作 Submit / Audit | UnAudit → Delete |
| 审核中 B | 不代做撤销提交 | ExecuteOperation (CancelAssign) → Delete；单独撤回用 `withdraw`，不删除 |
| 其他状态 | 不盲目反审核，按原内码 Save，后续沿用发布动作 | 直接请求 Delete，由金蝶判断当前状态是否允许 |
| 分组 | GroupSave 带 GroupPkId，父组仍是独立业务字段 | GroupDelete 使用 FormId、GroupFieldKey、GroupPkIds，不向物料表单发送普通 Delete |

对象主键使用当前金蝶元数据 `PkFieldName`。明细按实体 Key 及 `EntryPkFieldName` 核对 `kdEntryID` 是否属于原单，不匹配或重复引用时返回字段、行号与原因，反审核尚未发生。空分录内码代表新增，`IsDeleteEntry=false` 保留本次未提供的旧行。**此次不做按缺行自动删行**。NX 必须保存已有明细的分录内码，不要按数组下标、物料编码或数量推断身份。若来源明细全部丢失已绑定内码却再次提交，空内码将被视为新行。

更新不应重复下推造新单，保存回执须与原内码一致。不自动删除关联下游、撤销业务关闭或代替目标审批。不同 API 调用不是一个跨系统事务；反审核成功后保存失败不等于回滚。目标状态可能在读写之间变化，以后续明确回执为准。

## 3. 通用响应（contract_version=2）

| 场景 | HTTP | 调用方判断 |
|---|---:|---|
| 新增或更新成功 | 200 | `operation=insert/update`；`delivery_status=saved/submitted/audited` 取决于任务动作。`kingdee_fid` 是目标内码，`kingdee_bill_no` 是编码或单号。 |
| 编码或单号重复 | 409 | `delivery_status=failed`、`failed_operation=save`、`error_code=duplicate_number`。保留金蝶原话；新增重复不返回可认领的内码。 |
| 其他业务拒绝 | 409 | `failed_operation` 指向实际步骤，`error_message` 是金蝶原因；`message` 是完整提示，`action` 为处理建议。失败前已有步骤返回 `completed_operations`。 |
| 删除成功 | 200 | `operation=delete`、`delivery_status=deleted`，返回原内码用于核对，不是要回填的新内码。 |
| 执行前拒绝 | 409 | `delivery_status=rejected`，`error_code`、`message`、`details.stage/field/action`（适用时），`details.new_dispatch_started=false`。输入不合法为 422。 |
| 写请求超时或结果无法核实 | 409 | `delivery_status=unknown`，报告实际步骤、错误码及已完成动作。按 `command_id` 只读核对，不自动重发；不能当作此次一定没写入。 |
| 查询目标存在 | 200 | `kingdee_query_status=found`、`kingdee_document_exists=true`，返回目标身份及结构化 `target_data`。 |
| 查询目标不存在 | 200 | `kingdee_query_status=not_found`、`kingdee_document_exists=false`，回显查询值，不构造空数据。 |
| 查询失败或匹配多条 | 502 / 409 | 不等于目标不存在。多条时改用内码，连接或目标协议异常先恢复读取。 |

`GET /g/modules/integration/commands` 只传 `command_id` 是原命令追溯，返回原动作与执行结果，能定位时另读当前目标状态；原命令成功与目标现在仍存在是两件事。只传 `task_id + target_id` 或 `task_id + target_number` 是独立查询，**不返回投递、命令、NX 回填状态**。所有任务按相同字段判断，不再有存货组专属错误码。只在有真实值时返回 `kingdee_document_status` 和名称，状态已核实才用于 `kdStatus`。无审核流程不补假状态。分录有值才返回 `kingdee_entry_ids`。

实际故障示例（省略标识）：

```json
{"operation":"update","delivery_status":"failed","completed_operations":["unaudit"],"failed_operation":"save","error_code":"kingdee_save_failed","error_message":"字段“采购员”是必填项","kingdee_document_status":"D","kingdee_document_status_name":"重新审核","kingdee_status_verified":true,"message":"已完成反审核；金蝶保存失败：字段“采购员”是必填项 请按金蝶提示修正来源或目标资料。"}
```

## 4. 本轮验收边界

- 使用运行库的内存副本、隔离 JWT、应用内 HTTP 网关和真实目标。读取 YP 的真实记录和关联查询结果，测试编号、名称、主从内码回填只在测试进程内替换。写操作限制在本轮唯一编号和回读确认的 FID。未启动 NX 界面事件，未改用户任务、YP 或线上配置。不是由 Apifox 客户端发起。
- 11 个启用类型全部核对主表 `kdCode`，5 类业务单据核对明细 `kdEntryID`。当前 11 项的删除读取只需主表和原筛选。14 个受控目标类型均有通用响应自动化断言，不代表 14 类均已实际投递。
- 分组：真实 GroupSave 新增、原内码改名、GroupDelete、查无记录。供应商、仓库、物料、计量单位、计量单位组、采购订单：真实新增、提交、审核、反审核、原内码更新、再提交审核、反审核删除。单位组关联生成的基本单位另查已不存在。
- 采购订单取已知两条可用物料做隔离样本。已核对同一原单两条分录数量变更、内码不变；另一场保留未提供的旧行、修改一行、新增一行，读回三条。采购员错误另测：反审核已成功，保存拒绝，回读 D，命令追溯一致；随后按当前状态删除，未再反审核。
- 采购入库、采购退货、生产领料、生产退料：为避免库存及下游应付影响，仅在内存任务副本中将链路设为 Save，真实新增、更新、删除并回读。YP 本次 IO 查询仅有 RTID 181，后三种使用入库样本的内存变体，替换模板、方向数量、日期和适用的部门编码。**不代表四类正式审核及冲销已验收**。
- 首轮删除误用保存参数目录已修复；两条初测部门无效被金蝶明确拒绝，换为目标组织有效部门后完成。网关连续测试曾出现一次 429 只读限流，无目标写入；按独立场次重新执行。真实重复号分别覆盖分组、仓库、采购订单三种目标拒绝措辞，均复测为 `duplicate_number`。
- 本地证据 `backend/dist/evidence/crud-1214/`：`live.jsonl` 保留过程与失败，`audit.json` 按测试对象汇总，`source-check.json` 记录只读字段检查与独立分组协议探测清理。20 个网关测试对象和 1 个直接协议探测对象均按内码和编号复核不存在。真实 NX 事件、来源回填、跨账套身份迁移、生产权限与下游业务限制未验收。

## 5. 候选交付

- `release-20261214-112947`（0.3.14 私有联调候选）。Web 567 通过；后端 2659 通过、87 跳过；Electron 75 通过。网关 JSON 非法 operation 已核实返回 422，指明 `body.operation` 和四个可用值，不再称为网关配置错误。真实来源空内码、模板过滤不匹配和参数错误六项未写入场景见 `no-write-cases.json`。
- 来源 `release-20261212-171958`。打包配置 22 项逐项一致，另对 14 条任务配置（11 启用、2 挂起）和 17 条命令关键身份进行摘要比对。核对 732 个构建输入文件、打包运行时模块和前端资源。证据 `backend/dist/evidence/builds/release-20261214-112947/crud-delivery.json` 及 `full-output.log`。
- 未切换在用实例、未向远端发布。真实目标测试使用本次源码隔离服务，不把打包验证当成新候选的真机启动、NX 界面事件或完整业务验收。
