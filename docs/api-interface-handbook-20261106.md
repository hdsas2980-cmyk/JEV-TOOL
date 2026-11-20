# JEV 工作台 API 接口手册（2026-11-06）

## 1. 统一约定

- 基础地址：同源工作台地址，例如 `http://127.0.0.1:8766`。
- 管理面鉴权：先 `POST /v1/workspace/login`，服务端设置 HttpOnly Cookie，并在后续写请求带 `X-JEV-CSRF`。
- 响应：JSON；错误至少包含 HTTP 状态和 `detail`。
- 敏感信息：密码、API Key、钉钉 Secret、连接密码不返回前端；日志不记录完整请求正文。
- 只读边界：集成预览、核查和对账不等于启用，也不创建金蝶/NX 单据。

## 2. 模块目录

| 模块 | 主菜单 | 当前主要接口 | 当前状态 |
|---|---|---|---|
| 系统设置 | API接口说明 / 管理安全 / 运行参数 | `/v1/workspace/*`、`/v1/auth/tokens` | 已实现 |
| OCR识别 | API接口 / 模板列表 / 日志 | `/v1/ocr/*` | 身份证和银行卡卡号模板已接入；PDF未纳入本轮 |
| 考勤服务 | API接口说明 / 采集日志 | `/v1/attendance/*` | 采集与缓存接口已有，实时轮询关闭 |
| 集成服务 | API接口说明 / 来源链接 / 目标链接 / 任务列表 / 任务日志 | `/v1/integration/*` | 配置与只读检查已实现，真实启用仍受业务确认约束 |
| 集成和接口说明 | 服务边界 / 接口约定 | 无 JEV 打印 API | 打印由独立程序提供，JEV 不代理、不托管 |

## 3. 调用流程

### 系统设置

1. 浏览器调用 `/v1/workspace/session` 检查已有会话。
2. 未登录时提交 `/v1/workspace/login`。
3. 读取或保存 `/v1/workspace/settings`。
4. 修改 env 后由维护人员重启唯一服务，不能在前端假装热加载。

### OCR

1. 调用方先用 `POST /v1/auth/tokens` 的 `JEV-API-KEY` 换取短期 Token。
2. 按顺序调用 `GET /v1/ocr/status`、`GET /v1/ocr/templates`。
3. 使用返回的 `template_id` 调用 `/v1/ocr/recognitions`；multipart 传入 `template_id`、原 GUI 的 `image`、`requested_side`、`reveal_sensitive`。
4. 后端继续执行原有检测、识别、字段校验和敏感字段策略，返回原 GUI 对象和字段；模板规则附加在 `processing` 和字段校验中。
5. 模板详情上传样本只对既有身份证/银行卡模板进行位置捕捉与参数校正，禁止通过识别接口上传样本、创建模板或伪称重新训练模型。 银行卡模板调用时会保留原图并依次尝试色阶、CLAHE、自适应阈值和对比度锐化候选；身份证模板不进入该银行卡专用预处理链。
6. `/v1/ocr/logs` 与 `/v1/ocr/template-logs` 分别追踪接口调用和模板校正。

### 考勤

1. 手动或定时任务触发同步接口。
2. 后端调用钉钉并写入本地缓存。
3. 前端轮询 `/v1/attendance/jobs/{job_id}`。
4. 通过 `/v1/attendance/logs` 查询采集结果；实时轮询暂不启用。

### 集成

1. 连接目录发现来源表/字段和目标字段。
2. 保存完整任务配置。
3. 先调用 `/validate`，再执行只读 `/preview`、`/inspection` 或可选 `/reconciliation`。
4. NX/对账规则等确认项未完成时，禁止预检或启用。

### 独立打印程序

1. JEV 不提供 `/v1/print/*`，相关路径返回 404。
2. 模板、PDF 生成、作业队列、打印机、重试、日志和数据由独立打印程序负责。
3. 独立程序自行定义地址和鉴权，不复用 JEV 管理员 Cookie 或 `JEV-API-KEY`。
4. 若未来需要联动，必须先确认模板/数据/设备/幂等键、受理/排队/完成/失败状态以及故障隔离契约；未批准前不得在 JEV 中增加代理或子进程。

## 4. 版本与验证边界

本手册描述当前工作台实现。独立打印程序不属于 JEV API；其接口必须以该程序自己的正式说明为准，不能从 JEV 页面文字推断。静态代码、单元测试和浏览器视觉验收分开记录。


## 2026-11-09 修订：集成来源筛选由任务配置决定

- 第三步“筛选条件”是来源资格判断的唯一业务入口。当前 YP 任务按用户要求配置 `来源表.ReportStatus = 1`；这是这些任务的数据，不是执行器规则。
- 换库、换表、换字段或改变允许状态，只需在任务中调整表达式并重新保存、检查、启用。服务端不因 MMV/IO/WMWH 等表名自动要求 ReportStatus、dStatus、kdStatus 字段。
- 原任务的模板范围与归档/投递状态条件保留为可见表达式，与新的状态条件共同生效。禁止静默取消旧筛选。
- NX 触发接口只传 `task_id` 和 `record_id`；`request_id`、`idempotency_key`、任务版本由 JEV 内部生成/读取，调用方不能覆盖筛选或伪造来源状态。
- 预览和实际投递使用同一份任务配置与表达式解释器。记录不匹配时返回 `409 / source_filter_not_matched`，不创建目标单据。
- 来源键、版本、筛选和映射依赖字段在组装前后及目标检查后进行一致性复查。任务停用/版本冲突、幂等、防重复写入等系统保护不随筛选条件移除。
- 不再支持隐藏的 `target_options.integration_guard` 作为业务条件；旧任务须将其条件迁移到第三步后重新保存，否则明确阻断，不会忽略。

## 2026-11-13 修订：NX 状态查询不要求保存 command_id

- 触发接口仍只接收 `task_id + record_id`。
- NX/Apifox 默认使用 `GET /v1/nx/integration/commands?task_id=...&record_id=...` 查询该业务身份最新的 JEV 命令及金蝶实时状态。
- 查询直接读取历史 outbox，不重新读取来源、不校验或触发当前任务；任务停用、改版或删除后历史仍可查询。
- 同一业务键有多条历史时默认返回最新一条，同时返回 `history_count`、`has_previous_commands`。
- `command_id` 保留为精确技术追踪号，仅在核对某次旧执行时使用；`kingdee_fid`、`kingdee_bill_no` 仍为结果/辅助标识，不作为主查询键。

## 2026-11-20 修订：来源 RecordID 与稳定键分离，补齐目标分阶段回填

- `record_id` 与 `source_record_id` 始终返回 NX 调用时传入的主表 `RecordID`；不能再被任务配置的稳定唯一键覆盖。
- `source_document_id` 单独返回 JEV 解析后的稳定唯一键，例如计量组可返回 `uGroupID`。历史查询仍只使用 `task_id + 原始 record_id`。
- 外部响应新增目标对象、FormId、工作流，以及 Save/Submit/Audit/Push 分阶段状态；这些字段用于 NX 后续联动和审计，不代表 NX 已持久化回写。
- 实时金蝶事实仍只认 `kingdee_status_verified=true` 时的 `kingdee_document_status`；分阶段状态和 `delivery_status` 不能冒充审核状态。

