# NX 外部接口回写配置（2026-11-12 修订）

> 本文替代 2026-11-04 版本中要求 NX 传 `request_id`、`idempotency_key`、`expected_task_version`、`business_no`，以及把顶层 `status` 写入 `kdStatus` 的旧方案。旧方案不再作为有效配置依据。

## 1. 外部接口固定地址

```http
POST <JEV_API_ROOT>/v1/auth/tokens
JEV-API-KEY: <JEV_API_KEY>

POST <JEV_API_ROOT>/v1/nx/integration/external-executions
?access_token=<access_token>
Content-Type: application/json

GET <JEV_API_ROOT>/v1/nx/integration/commands?task_id=<task_id>&record_id=<record_id>
?access_token=<access_token>
```

禁止使用路径中间拼接参数：

```text
/v1/nx/integration/tasks/{task_id}/external-executions
/v1/nx/integration/commands/{command_id}
```

## 2. NX 只传两个业务参数

触发 Body 必须严格为：

```json
{
  "task_id": "<JEV任务ID>",
  "record_id": "<NX主表RecordID>"
}
```

`task_id` 绑定任务；`record_id` 取 NX 当前单据主表真实 RecordID，必须按字符串传递。以下字段由 JEV 内部处理，NX 不得传入：

```text
request_id
idempotency_key
expected_task_version
business_no
金蝶账号、金蝶状态、完整金蝶报文
```

JEV 自动生成内部追踪号，读取任务当前版本，在目标写入前后重新核对任务状态，并根据任务、来源身份、完整报文和目标端点建立幂等指纹。未知字段或 Body/Query 混传会返回 `422`。

## 3. 返回值分层

示例：

```json
{
  "task_id": "task-po",
  "record_id": "4567",
  "lookup_mode": "task_record",
  "history_count": 1,
  "has_previous_commands": false,
  "command_id": "kdx-...",
  "request_id": "nxreq-...",
  "delivery_status": "submitted",
  "deduplicated": false,
  "kingdee_fid": "9001",
  "kingdee_bill_no": "PO-9001",
  "kingdee_document_status": "C",
  "kingdee_document_status_name": "已审核",
  "kingdee_forbid_status": null,
  "kingdee_status_verified": true,
  "kingdee_document_exists": true,
  "kingdee_query_status": "verified",
  "kingdee_query_error_code": null,
  "kingdee_status_checked_at": "2026-11-12T00:00:00Z",
  "nx_writeback_persisted": false,
  "responseJson": "..."
}
```

- `delivery_status` 仅表示 JEV 执行进度，例如 `saved`、`submitted`、`unknown`；不是金蝶当前单据状态。
- `kingdee_fid` 是金蝶目标对象内码，业务单据通常是 FID；`kingdee_bill_no` 是单号，两者不能互换。
- `kingdee_document_status` 是按命令原目标账套、表单和 FID 实时读取的 `FDocumentStatus`；显示名称来自该账套元数据。
- `kingdee_status_verified=true` 才表示本次状态已核实。查询失败、未找到、无状态字段时，状态为空，不以 `delivery_status` 补值。
- `nx_writeback_persisted=false` 表示 JEV 不直接修改 NX 业务表。NX 可以保存 `responseJson`、`command_id`、`kingdee_fid` 等辅助信息，但不能把 JEV 投递状态写为 NX 审核状态，也不能据此锁定 NX 单据。
- 默认按 `task_id + record_id` 返回最新历史；查询不重新读取或触发当前任务。任务停用、改版或删除后已有历史仍可查。
- `command_id` 只用于精确追溯某一次旧执行。NX 不必固化该字段；当 `history_count>1` 时，可按需要保存并使用旧命令号。

## 4. NX 事件链配置

| JSON 键 | NX 来源 |
|---|---|
| `task_id` | 当前业务模板绑定的 JEV 任务固定值 |
| `record_id` | 当前 NX 单据主表 `RecordID` |

NX 不需要保存任务版本、不需要维护幂等键，也不能将金蝶状态伪造到请求中。核实状态时直接使用原 `task_id + record_id` 查询最新历史；查询失败保留未核实状态。需要追溯旧执行时才使用 `command_id`。

## 5. 现场验收边界

1. 先用 Apifox 完成换 Token、两参数触发、按 `task_id + record_id` 查询。
2. 触发停用任务时应 `409` 且不调用金蝶。
3. 加入任一旧参数应 `422`，确保旧接口配置不会继续生效。
4. 同一任务和来源报文重复调用不新建第二条金蝶记录；来源报文变化不得静默覆盖既有目标。
5. 金蝶状态从审核中变为已审核后再次查询，`kingdee_document_status` 应变化，而 `delivery_status` 保持历史投递事实。
6. NX 保存和锁定规则必须由 NX 自身业务规则决定；JEV 不以投递成功替 NX 审核或锁定。
7. 任务停用或删除后，已产生的 outbox 历史仍可按业务键查询；查询本身不得触发新的金蝶写入。

`ReportStatus=1`、来源业务过滤、NX 事件链创建和真实金蝶 Save/Submit 仍属于现场任务配置与联调验收，不由本接口契约硬编码。


## 2026-12-10 响应契约 v2

NX新增主记录没有金蝶内码时，无需先查目标：保存NX来源行后直接调用JEV投递，响应的 kingdee_fid 写入该行 kdCode；只有 kingdee_status_verified=true 时，才使用 kingdee_document_status / kingdee_document_status_name 回填状态。投递响应通过JEV原命令绑定做只读目标核验，投递状态和金蝶状态分别判断。

查询和投递响应现在使用 contract_version=2：删除重复的 responseJson，非适用字段不再返回null；目标查询的完整View从字符串 target_data_json 改为JSON对象 target_data。NX应以顶层 kingdee_fid / 状态字段作常规回填，不必解析完整目标模型。

金蝶分录内码由目标元数据的EntryPkFieldName识别，输出到 kingdee_entry_ids（实体名、内码、目标View顺序）及 target_data 原生明细。逐行写回NX前必须验证稳定的来源明细键与金蝶分录的对应规则；序号仅是观察顺序，不是跨系统身份契约。

这是NX响应形状的破坏性升级：现有引用 responseJson 或 target_data_json 的公式必须切换到新顶层字段/结构化 target_data 后再使用。旧的JWT仍通过Bearer鉴权；本次没有改变认证方式。

2026-12-15：原 `kingdee_entry_ids` 仍只含根明细。子明细单独读取 `kingdee_subentry_ids`，每项 `parents` 从根明细到直接父行排序，按实体与内码匹配，绝不按同级 `index` 直接回填。无子行省略此字段。见[子分录示例与验收记录](development/JEV-通用报文组装器-引用维度与子分录验收-20261215.md)。
