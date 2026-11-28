# JEV网关G6-3与集成任务列表交付验收（2026-11-27）

## 结论

G6-3已完成隔离实现与验收，固定27项DBAPI对照口径中的S04由部分覆盖调整为已覆盖，当前为22/27（81.5%）。同时补齐了此前未完成的“集成服务→任务列表”真实EXE和浏览器交付验证。

本轮没有切换正式8766，没有连接真实SQL Server、NX或金蝶业务库，也没有把历史任务成功记录当成真实业务写入验收。最终交付仍是未签名development候选，不是正式生产发布。

## 最终候选身份

- 候选：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-141020\jev-workspace`
- Release ID：`release-20261127-141020`
- Source hash：`a1ef35010ee73d3e1d1208ad010d6cf1e1eba6b4e101d08155b06caecae64421`
- Content hash：`0365376583eedcd71a578f97901917464921cb19a9a0ddc397937bb7114456ab`
- 能力声明：`date_parameters`、`form_requests`、`http_audit_rankings`、`multiple_queries`、`array_parameters`、`gateway_access_policy`
- `SHA256SUMS.json`：730/730通过；去重版本仓登记709项。
- SQLite：`quick_check=ok`；候选任务配置12项。

最终候选本体未作为运行数据目录。真实运行验收使用独立的`artifacts/gateway-g6-3-20261127/final-runtime-root`，运行前后重新核对最终候选730项hash均无漂移。

## G6-3实现边界

### 访问策略

- 默认关闭；启用时至少填写一个allow或deny范围。
- 支持IPv4、IPv6和CIDR规范化、去重。
- deny优先于allow。
- 仅使用TCP直连对端IP，不信任`Forwarded`或`X-Forwarded-For`。
- 启用策略且无法识别直连IP时fail-closed。
- 只保护`/g/`公共调用，不影响管理员登录和其他JEV工具。

### 应用限流

- 应用级单实例令牌桶，进程内锁保证原子计数。
- 有效应用鉴权后立即计数，参数错误等有效凭证失败请求也计数。
- 无效凭证不创建桶；最多保留512个有效应用桶。
- 超限返回429和`Retry-After`。
- 服务重启后窗口重置；明确不宣称跨实例/集群一致性。

### 发布、备份与凭据

- 发布能力增加`gateway_access_policy`。
- 数据中存在非空访问策略或`rate_limit_per_minute>0`时，旧候选的选择、回退、启动均拒绝。
- 默认关闭且空allow/deny、应用不限流时，不无故要求新能力。
- 网关API导出只含接口定义，不导出访问策略、应用凭证、连接密码或secret digest。
- 访问策略和应用限流配置由JEV完整数据库备份覆盖。

## 自动化回归

| 项目 | 结果 |
| --- | --- |
| G6-3访问与发布兼容专项 | 48 passed，1个既有Starlette/httpx弃用warning |
| 网关全专项组合 | 215 passed，1个既有warning |
| 后端全量 | 762 passed，1个既有warning |
| 前端 | 215 passed；ESLint与Vite生产构建通过 |
| WPF启动器 | 62 cases passed；未启动服务；保留既有CS8600 warning |
| Ruff | 本轮改动Python与验收脚本通过 |

## 集成任务列表真实交付

### 数据事实

- `artifacts/launcher-data-20261126/installed-final/sqlite.db`当前任务配置为0项。
- 为验证真实非空列表，使用只读受控快照`artifacts/task-snapshot-20261120-092054/sqlite.db`中的12项任务；来源文件hash写入`artifacts/gateway-g6-3-20261127/source-input-hashes.json`。
- 该快照只用于隔离候选交付验证，不代表2026-11-27正式生产任务现状，也未授权切换8766。

### API与浏览器结果

- `/v1/integration/tasks`返回`total=12`，与SQLite中`integration-config:%`数量一致。
- 12项均核对`id`、`name`、`source_entities`、`target_type`、`target_actions`、`status`、`version`。
- 浏览器任务列表显示12项、7列表头、每项编辑/启停/日志/复制/删除入口；刷新后仍为12项。
- 独立0任务数据根显示真实空态“暂无集成任务”，不是前端假数据。
- 任务列表、访问策略、应用授权页面均无浏览器warning/error。

## 实际EXE与HTTP结果

- 首轮视觉验收候选：`release-20261127-140112`，与最终候选source hash相同；其运行目录只作为验收数据，不作为最终发布包。
- 最终干净候选：`release-20261127-141020`；EXE从最终候选读取，数据根独立。
- 真实调用结果：`200、200、429`；429含`Retry-After`。
- 伪造`Forwarded`与`X-Forwarded-For`未改变直连IP判定。
- HTTP日志包含200、401、429，未写入凭证或SQL正文。
- 导出结果不含访问策略CIDR或应用凭证。

## 机器证据

证据根：`E:\jev狗头军师\Jev-workspace\artifacts\gateway-g6-3-20261127`

- `source-task-inventory.json`：12项来源任务清单。
- `runtime-acceptance.json`：首轮EXE API验收。
- `final-runtime-acceptance.json`：最终候选EXE API验收。
- `final-browser-summary.json`：最终候选任务列表和访问策略浏览器摘要。
- `browser-integration-task-list.png`：12项任务列表。
- `browser-integration-task-empty.png`：0项真实空态。
- `browser-gateway-access-policy.png`：访问策略页面。
- `browser-gateway-app-rate-limit.png`：应用限流状态页面。
- `final-candidate-pre-runtime.json`：最终候选运行前hash、SQLite和任务数核对。
- `final-stop-and-drift.json`：运行后730项hash无漂移及端口停服结果。

## 停服与剩余边界

最终核对8766、8879、8884、8885、8886、8887、8888、8892、8893、8894、8895、8896均无监听。正式8766未启动、未切换。

当前仍未闭合：

1. D01真实SQL Server只读账号验收，需用户提供或批准专用测试连接。
2. D02额外生产数据库运行适配；统一驱动/DML计划不等于MSSQL/MySQL实库可运行。
3. S01安全动态条件、S03转换/缓存/告警的JEV原生需求合同。
4. S05集群/独立管理服务明确不属于当前个人单机工具集目标。
5. 真实NX→JEV→金蝶Save/Submit/Audit及业务确认仍需独立授权和业务环境，不由本轮任务列表展示替代。
