# NX 继承服务接口测试说明（两参数版）

> 适用范围：NX 事件链调用 JEV 外部集成服务。本文不要求 NX 生成追踪号、幂等键或任务版本，也不使用动态 URL。

## 一、当前有效接口

| 顺序 | 方法 | 固定地址 | 用途 |
|---|---|---|---|
| 1 | `POST` | `/v1/auth/tokens` | 用 `JEV-API-KEY` 换取短期 Token |
| 2 | `POST` | `/v1/nx/integration/external-executions` | 传 `task_id + record_id` 触发 JEV 任务 |
| 3 | `GET` | `/v1/nx/integration/commands?task_id=...&record_id=...` | 按业务键查询最新命令和金蝶实时状态 |

禁止配置：

```text
/v1/nx/integration/tasks/{task_id}/external-executions
/v1/nx/integration/commands/{command_id}
```

## 二、换 Token

```http
POST <JEV_API_ROOT>/v1/auth/tokens
JEV-API-KEY: <JEV_API_KEY>
```

请求体为空。NX 保存短期 Token，并在过期或收到 `401 invalid_access_token` 时重新换取一次；不要用管理 Cookie 调用外部接口。

## 三、固定触发接口

```http
POST <JEV_API_ROOT>/v1/nx/integration/external-executions
?access_token=<access_token>
Content-Type: application/json
```

唯一有效业务请求体：

```json
{
  "task_id": "<JEV任务ID>",
  "record_id": "<NX主表RecordID>"
}
```

调用方不能生成或传入：

```text
request_id
idempotency_key
expected_task_version
business_no
金蝶账号、完整报文、金蝶状态
```

JEV 自动生成内部 `request_id`，自动读取任务版本并在执行前后检查，自动按任务、来源身份、完整报文和目标端点建立幂等指纹。调用方不需要维护第二套幂等协议，也不必固化 `command_id` 才能继续查询。

`record_id` 必须是 NX 当前单据主表的真实 `RecordID` 字符串。不要把金蝶 FID 或业务单号填入该字段。

## 四、固定查询接口

默认查询最新历史：

```http
GET <JEV_API_ROOT>/v1/nx/integration/commands
?task_id=<JEV任务ID>&record_id=<NX主表RecordID>&access_token=<access_token>
```

该查询只读取 JEV 已保存的 outbox，不读取或执行当前任务。任务停用、改版或删除后仍可查已有历史。若同一业务键存在多条历史，返回最新一条，并给出 `history_count` 和 `has_previous_commands`。

精确追溯某一旧命令时：

```http
GET <JEV_API_ROOT>/v1/nx/integration/commands
?command_id=<JEV命令ID>&access_token=<access_token>
```

两种参数必须二选一，禁止混用或缺项。

## 五、响应字段与 NX 回写边界

触发和命令查询都返回分层字段：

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
  "kingdee_status_verified": true,
  "kingdee_document_exists": true,
  "kingdee_query_status": "verified",
  "kingdee_status_checked_at": "2026-11-12T00:00:00Z",
  "nx_writeback_persisted": false
}
```

### 5.1 字段语义

- `delivery_status` 是 JEV 执行状态，不是金蝶状态。`submitted` 只表示 JEV 执行过提交动作，不能证明金蝶当前仍是已审核。
- `kingdee_fid` 是金蝶目标对象内码；业务单据通常是 FID。`kingdee_bill_no` 是单号，不能替代内码。
- `kingdee_document_status` 只有在 JEV 使用命令原目标账套和 FID 实时查询成功时才返回；显示名称来自金蝶当前账套元数据。
- `kingdee_status_verified=false`、`query_failed`、`not_found` 等情况下，NX 不得用 `delivery_status` 补写金蝶状态。
- `nx_writeback_persisted=false` 表示 JEV 不直接持久化 NX 业务字段；如需保存响应，由 NX 自己决定保存辅助字段。
- `lookup_mode=task_record` 表示按业务键返回最新历史；`history_count>1` 时用 `command_id` 精确查看旧执行。

### 5.2 推荐 NX 处理方式

NX 可以只保留现有 `task_id + record_id`，不新增 JEV 命令字段。若审计要求精确追溯旧执行，可选保存：

```text
responseJson、command_id、kingdee_fid、kingdee_bill_no、kingdee_query_status
```

NX 不应把以下任何值作为自身审核状态：

```text
delivery_status
JEV 的 saved/submitted/completed
```

NX 单据是否可编辑、是否审核、是否锁定，必须由 NX 自身规则和金蝶实时状态决定。JEV 投递成功不能固化 NX 单据。

## 六、失败处理

| HTTP/状态 | 处理 |
|---|---|
| `401` | 重新换 Token 一次，再重试当前事件；不要无限重试。 |
| `422` | 请求字段不符合契约，检查是否误传了 `request_id`、`idempotency_key`、任务版本或 URL 中间参数。 |
| `409` | 任务停用、来源筛选不匹配、配置变化、目标已存在/报文变化或其他业务门禁；停止自动重试，保留消息给维护人员。 |
| `unknown` | 金蝶结果不确定；先按 `task_id + record_id` 查询最新历史并核查金蝶，不换新参数重投。 |
| `query_failed` | 只读状态查询失败；保持状态未核实，不能用投递状态补空。 |

## 七、NX 外部接口配置

- URL 固定为 `/v1/nx/integration/external-executions`。
- Query 使用 `access_token={access_token}`，Header 仅保留 `Content-Type: application/json`。
- Body 只映射两项：

| JSON 键 | NX 来源 |
|---|---|
| `task_id` | 该业务模板绑定的 JEV 任务固定值 |
| `record_id` | 当前 NX 单据主表 `RecordID` |

不要在 NX 侧绑定 JEV 任务版本，也不要重新拼接完整金蝶单据。

## 八、最小验收清单

1. 换 Token 成功。
2. 不带管理 Cookie，使用 Query `access_token` 调用固定触发地址。
3. Body 只有 `task_id + record_id`，服务接受；加入旧参数时服务明确 `422`。
4. 停用任务不会调用金蝶，返回明确 `409`。
5. 触发响应能区分 `delivery_status` 和 `kingdee_fid`。
6. 使用 `task_id + record_id` 查询能返回最新命令和实时 `kingdee_document_status`；任务停用或删除后历史仍可查。
7. 查询失败时 `kingdee_status_verified=false` 且状态为空。
8. 同一任务和来源报文重复调用不重复创建；来源报文变化不静默覆盖既有目标。
9. 同一业务键存在多条历史时默认返回最新命令，并通过 `history_count` 提示；`command_id` 可精确查询旧执行。

> 本文只定义接口契约和联调方法；真实 NX 事件链创建、测试库样本和金蝶 Save/Submit 结果仍需在现场环境验收。
