# 集成服务 Apifox 逐项联调流程（2026-11-12 两参数版）

> 本文只描述当前有效接口。工作台管理面与 NX/Apifox 外部调用面分开；不要把换 Token 后的请求按接口目录盲目串行调用。

## 0. 先确认边界

- **管理面**：来源/目标目录、任务配置、校验、预览、核查。使用浏览器管理员会话 Cookie 和 CSRF。
- **外部调用面**：NX 或 Apifox 模拟 NX。先用 `JEV-API-KEY` 换短期 Token，再将原始 `access_token` 放入 Query，或使用 `Authorization: Bearer <access_token>` Header 调用固定 URL 的任务触发和命令查询。
- 短期 Token **不能**读取 `/v1/integration/sources`；该接口要求管理会话。收到“没有登录”表示权限边界正确，不是换 Token 失败。
- 外部接口只接收两个业务参数：`task_id + record_id`。`request_id`、`idempotency_key`、任务版本均由 JEV 内部生成/读取，调用方不传。
- 外部接口禁止把任务 ID 或命令 ID 拼在 URL 中间。禁止使用 `/v1/nx/integration/tasks/{task_id}/external-executions`。

## 1. 有效外部接口及调用顺序

### 1.1 换取短期 Token

```http
POST {{jev_base_url}}/v1/auth/tokens
JEV-API-KEY: {{jev_api_key}}
```

请求体为空。响应中的 `access_token` 仅用于运行期调用；不要把长期 Key 写入 NX 业务表。

### 1.2 触发任务：固定 URL + 两个参数

```http
POST {{jev_base_url}}/v1/nx/integration/external-executions
?access_token={{access_token}}
Content-Type: application/json
```

```json
{
  "task_id": "{{task_id}}",
  "record_id": "{{record_id}}"
}
```

字段规则：

| 字段 | 说明 |
|---|---|
| `task_id` | JEV 已保存的任务标识。JEV 按任务读取来源、筛选条件、映射、目标连接和动作链。 |
| `record_id` | NX 当前单据主表真实 `RecordID`，按字符串传递，避免大整数精度丢失。不是金蝶 FID、业务单号或模板编号。 |

以下字段是**无效外部参数**，不要传：`request_id`、`idempotency_key`、`expected_task_version`、`business_no`、金蝶账号、完整目标报文、状态字段。未知字段或 Body/Query 混传会返回 `422`，不会启动投递。

JEV 在服务端自动完成：

1. 生成 `request_id`，用于内部追踪；
2. 读取当前已启用任务版本并在执行前后核验；
3. 读取来源并执行任务自身筛选表达式；
4. 按完整来源报文和任务/目标身份建立幂等指纹；同一来源版本重复调用不会重复创建；
5. 记录命令与原目标账套快照，再调用金蝶。

### 1.3 查询命令：默认使用业务键

```http
GET {{jev_base_url}}/v1/nx/integration/commands?task_id={{task_id}}&record_id={{record_id}}&access_token={{access_token}}
```

NX/Apifox 默认继续使用触发时的 `task_id + record_id`。JEV 直接从历史 outbox 中返回该业务身份最新的命令，不重新读取来源、不校验当前任务、不触发投递；因此任务停用、改版或删除后，已有历史仍可查询。

需要精确查看某次旧执行时，可改用：

```http
GET {{jev_base_url}}/v1/nx/integration/commands?command_id={{command_id}}&access_token={{access_token}}
```

两种查询参数必须二选一。`command_id` 仍是 JEV 精确技术追踪号，但 NX 不必为了下一轮状态查询而固化它。

## 2. `/commands` 返回字段如何理解

### 2.1 两层状态必须分开

| 返回字段 | 来源 | 能否作为 NX 审核/锁定依据 |
|---|---|---|
| `delivery_status` | JEV 投递链，例如 `received/sending/saved/submitted/unknown` | **不能**。它只说明 JEV 曾经执行到哪一步。 |
| `kingdee_document_status` | 使用命令原目标账套、表单和内码实时查询金蝶 `FDocumentStatus` | 只有 `kingdee_status_verified=true` 时才可作为金蝶状态事实。 |
| `kingdee_document_status_name` | 当前目标账套元数据中枚举值的显示名称 | 仅是实时状态的显示文本。 |
| `kingdee_status_verified` | 本次查询是否核实到真实金蝶状态 | `false` 时状态字段为空，禁止用 `delivery_status` 补空。 |
| `kingdee_query_status` | `verified/not_found/query_failed/pending_identity/binding_unavailable/status_unavailable` | 用于判断本次核查是否成功。 |
| `lookup_mode` | `task_record` 或 `command_id` | 表示本次按业务键查询最新历史，还是按技术追踪号精确查询。 |
| `history_count` | 同一 `task_id + record_id` 的历史命令数量 | 大于 1 时默认响应仍为最新一条；旧执行用 `command_id` 精确追溯。 |
| `kingdee_save_status` / `kingdee_submit_status` / `kingdee_audit_status` / `kingdee_push_status` | 本命令各目标操作的持久化执行结果 | 仅用于定位执行到哪一步；不能替代实时 `kingdee_document_status`。 |

### 2.2 FID、单号和 NX RecordID

- `kingdee_fid`：金蝶目标对象的内码。业务单据通常对应金蝶表单的 `FID`；主数据使用对应目录的内码字段，但不应把所有对象都硬称为 FID。
- `kingdee_bill_no`：金蝶业务单号；基础资料可能表现为编码或为空，不能代替 FID 做精确状态查询。
- `record_id` / `source_record_id`：NX 调用时传入的来源主表 `RecordID`，响应与后续 `task_id + record_id` 查询必须保持原值。
- `source_document_id`：JEV 按任务配置解析出的稳定来源唯一键。大多数任务可能与 `RecordID` 相同；计量组等任务可为 `uGroupID`，不能反向覆盖 `record_id`。
- `target_type` / `target_form_id` / `target_workflow`：本命令实际绑定的目标对象、FormId 和最高动作，用于 NX 后续选择性回填与审计，不允许由 NX 请求覆盖。

### 2.3 NX 回写原则

返回 `nx_writeback_persisted=false`，表示 JEV 不直接改 NX 数据。NX 可不保存 `command_id`，后续仍用 `task_id + record_id` 查询最新历史；如业务审计需要精确追溯旧执行，可选择保存 `responseJson` 或 `command_id`。

- 不得把 `delivery_status=submitted` 写成 NX 审核状态；
- 不得因为 JEV 投递成功就锁定、审核或固化 NX 单据；
- `kingdee_status_verified=false` 或查询失败时，状态必须保持空/未核实；
- 业务是否允许编辑、提交、审核由 NX 自身规则和金蝶真实状态共同决定。

## 3. Apifox 最小测试顺序

1. `POST /v1/auth/tokens`，保存短期 `access_token`。
2. `POST /v1/nx/integration/external-executions`，Body 只放 `task_id` 和 `record_id`。
3. 记录响应中的 `command_id`、`delivery_status`、`kingdee_fid`、`kingdee_query_status`，用于本次联调证据。
4. `GET /v1/nx/integration/commands?task_id=...&record_id=...`，读取最新命令及实时金蝶状态。
5. 若 `history_count>1` 且需核查旧执行，再用对应 `command_id` 精确查询。
6. 若命令状态为 `unknown` 或查询失败，不要通过换新参数重复投递；先按业务键查询最新历史并人工核查金蝶。
7. 使用同一 `task_id + record_id` 重复调用，确认完整来源报文未变化时不会新建第二条金蝶记录；若来源报文已变化，JEV 应明确返回阻断，而不是静默覆盖已存在对象。

### 3.1 停用任务的预期

当前任务停用时，触发应返回明确的 `409` 业务门禁错误，不会调用金蝶。不要为了通过接口测试自行启用任务；启用属于用户确认后的业务操作。

### 3.2 管理面接口不要混入外部流程

以下接口需要管理会话，不是 Apifox 模拟 NX 的第二步：

```text
/v1/integration/sources
/v1/integration/targets
/v1/integration/tasks
/v1/integration/tasks/{id}/preview
/v1/integration/tasks/{id}/inspection
/v1/integration/tasks/validate
```

## 4. 联调记录格式

```text
流程：外部 1.1 / 1.2 / 1.3
请求：成功/失败
HTTP：200/202/4xx/5xx
关键响应：lookup_mode、history_count、command_id、delivery_status、kingdee_fid、kingdee_query_status、kingdee_document_status、kingdee_status_verified
现象：……
完整响应：脱敏后粘贴
```

> 当前本地 8766 实例是否已换成最新构建包，必须以部署后的接口实测为准；源码测试通过不等于运行实例已更新。
