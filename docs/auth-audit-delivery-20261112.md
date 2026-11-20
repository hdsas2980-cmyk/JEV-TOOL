# 双模式令牌与金蝶动作链交付说明（2026-11-12）

## 本轮范围

本轮交付两项变更：

1. 外部调用同时支持查询参数和 Bearer 请求头：
   - `access_token=<token>`
   - `Authorization: Bearer <token>`
2. 集成任务目录新增“保存 → 提交 → 审核”动作链。既有任务不会在读取配置时被隐式改写；需要通过显式迁移或编辑保存后才会产生新版本。

## 令牌边界

换取短期令牌仍使用：

```http
POST /v1/auth/tokens
JEV-API-KEY: <长期接口密钥>
```

换取后的短期令牌可用于外部运行时接口，例如 OCR 状态、OCR 模板目录、NX 外部触发和命令查询。两种传递方式等价：

```http
Authorization: Bearer <token>
```

或：

```text
?access_token=<token>
```

同时传入时两者必须相同；重复、冲突、空值或不支持的认证方案会返回 401。短期令牌不会获得工作台管理会话权限，任务、来源目录、配置和模板维护仍需管理 Cookie + CSRF。服务重启后应重新换取短期令牌。

NX 是否实际能够在事件链发送 `Authorization: Bearer` 仍需用 NX 做真实链路测试。本机安装目录的静态检查发现 NX 组件包含 Header/Bearer 相关请求能力，但这不是事件链已验证的证据。

## 动作链

普通业务对象目录支持：

- 保存
- 保存 → 提交
- 保存 → 提交 → 审核

采购入库保留其必要的 Push 前置动作，并支持完整保存、提交、审核链。JEV 会逐步记录每个动作；后续动作失败时返回失败步骤，不伪装为成功。

物料组是明确例外：当前目标侧使用分组保存接口，分组内码不能当作物料单据 ID 进行提交或审核，因此目录仍仅提供“保存”。在目标侧确认存在独立的分组提交/审核接口前，不会把它错误升级为单据审核链。

历史 outbox 成功命令不会自动重投，也不会因为本次目录升级而补执行审核。新任务或显式编辑保存后的任务才使用所选动作链。

## 当前验收证据

- `jev-idcard` 全量回归：1249 passed。
- `Jev-workspace/backend` 全量回归：198 passed。
- `Jev-workspace/frontend` 回归：50 passed。
- 真实 NX → JEV → 金蝶写入与审核尚未完成，不能将本地测试视为业务验收通过。

## NX 联调步骤

1. 启动服务后先调用换 Token接口，服务重启后不要复用旧 Token。
2. 用同一个 Token 分别测试 Query 和 Bearer 两种请求方式访问 OCR 状态/模板目录。
3. 用 `task_id + record_id` 调用固定外部触发接口，不由调用方传 `request_id` 或 `idempotency_key`：

```http
POST /v1/nx/integration/external-executions
Authorization: Bearer <token>
Content-Type: application/json

{"task_id":"<任务ID>","record_id":"<NX RecordID>"}
```

4. 查询返回的 `command_id`，确认 `delivery_status`、`kingdee_fid` 与金蝶单据状态查询字段分层展示。
5. 在 NX 事件链中依次观察保存、提交、审核是否均被触发；若 NX 不能发送 Bearer，则改用 Query 令牌方式完成联调，并记录 NX 实际支持的认证模式。

## 未完成项

- NX 外部接口事件链实际发出 Bearer 的能力待用户现场测试。
- 各金蝶目标对象在真实测试账套上的提交、审核链仍需用新的 NX RecordID 逐项验证；本轮未重投用户已有成功供应商命令。

## 当前运行交付结果

- 当前服务：`http://127.0.0.1:8766/`。
- 当前运行目录：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261112-230828\jev-workspace`。
- 实际数据库任务共12个，11个显式升级为“保存 → 提交 → 审核”，每个配置版本 +1。
- 物料组保留 Save，版本不变；原因是当前适配器使用分组目录保存接口，不可把分组内码交给物料审核接口。尚未验证目标侧存在独立分组提交/审核能力。
- 迁移前已备份数据库；逐项对比确认只改了 `target_actions` 和 `version`，其他设置、来源/目标连接、筛选、映射、启停状态和历史 outbox 不变；考勤本地数据库也已继承，没有启动额外采集。
- 新包实际运行冒烟37项全部通过：Query / Bearer / 同Token双传、OCR状态及模板目录、Token时钟、无Token/冲突Token拒绝、管理边界隔离和现有命令查询。
- 现有供应商命令用 Query 和 Bearer 查询均为 HTTP200，实时金蝶状态均返回已核实。此操作为只读查询，没有补执行审核。
- 浏览器已刷新新前端，核验任务列表、供应商动作链已选中 Save → Submit → Audit、物料组仅 Save 且有不适用提交/审核说明。仅打开并关闭编辑器，没有保存额外改动。

### 已迁移任务

|任务|原动作链|新动作链|版本|
|---|---|---|---|
|供应商（YP）|Save → Submit|Save → Submit → Audit|17 → 18|
|物料（YP）|Save → Submit|Save → Submit → Audit|22 → 23|
|采购订单（YP）|Save → Submit|Save → Submit → Audit|18 → 19|
|采购入库（YP）|Save → Submit|Save → Submit → Audit|19 → 20|
|采购退货（YP）|Save → Submit|Save → Submit → Audit|18 → 19|
|领料（RTID106，其他出库）|Save → Submit|Save → Submit → Audit|19 → 20|
|生产退料（RTID223，其他入库）|Save → Submit|Save → Submit → Audit|20 → 21|
|YP→hf-yp 仓库同步|Save|Save → Submit → Audit|8 → 9|
|YP→hf-yp 单位同步|Save|Save → Submit → Audit|7 → 8|
|Apifox联调测试-供应商|Save → Submit|Save → Submit → Audit|13 → 14|
|YP→hf-yp 计量组同步|Save|Save → Submit → Audit|5 → 6|

### 本机 NX 安装组件证据

已静态检查 `D:\Program Files\NxCells\client` 内的 `NxCellsDesigner.exe`、`NX.Common.Utility.dll` 和 `RestSharp.dll`：发现 `RequestParamType`、`Header`、`RestRequest`、`OAuth2AuthorizationRequestHeaderAuthenticator` 以及 `Bearer {0}` 字串。

边界：本次只是二进制 ASCII/UTF-16 字串及文件哈希检查，未反编译调用方法体，不足以证明 NX 外部接口编辑器一定能配置 Authorization，也不代表真实 NX 事件已发送成功。最终以用户下一步 NX 联调为准。

### 证据文件

- 迁移与数据未变检查：`E:\jev狗头军师\Jev-workspace\artifacts\auth-audit-20261112\action-migration.json`。
- 新包HTTP冒烟：`E:\jev狗头军师\Jev-workspace\artifacts\auth-audit-20261112\runtime-smoke.json`。
- 最终验证摘要：`E:\jev狗头军师\Jev-workspace\artifacts\auth-audit-20261112\delivery-verification.json`。
- NX静态检查：`E:\jev狗头军师\Jev-workspace\artifacts\auth-audit-20261112\nx-dll-static-inspection.json`。

### 下一步实际联调

服务已重启，本轮之前的短期Token应重新换取。已启用的 `apifox-test-supplier-20261107` 已升级为版本14及完整审核链；其他任务保持原停用状态。先使用新的NX供应商RecordID验证完整链，再逐项启用和测试其他任务，不重投既有成功命令来隐式补审核。
