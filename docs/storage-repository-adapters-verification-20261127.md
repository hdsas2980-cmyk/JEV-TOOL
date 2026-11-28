# JEV三仓储SQLite接入与外部计划验收（2026-11-27）

## 目标与结论

本轮继续完成Attendance、Kingdee、Gateway三类业务仓储的SQLite统一DML接口接入，并为MSSQL/MySQL建立不联网、不可执行的仓储级SQL与事务计划。目标是先证明现有SQLite行为等价、失败整批回滚、三仓储不能分裂运行，再保留外部实库验收门槛。

结论：**三类仓储的SQLite运行路径均已接入统一DML计划层，MSSQL/MySQL仓储级离线计划已覆盖主要写入、分页、claim、租约、sequence、日志保留和只读任务事务族；外部运行适配、真实DDL/DML和切换仍未开放。**

这不是MSSQL/MySQL可运行版本。`repository-adapters`阻断继续保留，运行引擎仍固定为SQLite，任何外部目标的`selected_engine`与`fallback_engine`均为`null`。

## 已完成范围

### 通用DML层

- SQLite、MSSQL、MySQL的参数占位符、标识符、插入、批量插入、有界更新/删除、`IN`更新、冲突忽略、冲突更新、分页及生成键计划。
- 三引擎事务、sequence/identity/AUTO_INCREMENT重置计划和唯一冲突分类。
- 只有SQLite计划可执行；MSSQL/MySQL在接触连接对象前拒绝。
- SQLite计划中任一语句失败均rollback，不留下前半批写入。
- 全仓储运行路由不允许部分模块切换或静默回退SQLite。

### Attendance仓储

- 人员和考勤记录upsert、游标分页、NX状态批量更新。
- 同步任务创建、更新、读取和最近任务查询。
- 保留`first_seen_at`，重复采集不覆盖既有NX导入状态。
- 保持核心库与缓存库既有双连接边界；外部引擎在创建文件前拒绝。

### Kingdee仓储

- SQLite `UPDATE RETURNING`、MSSQL `UPDATE OUTPUT INSERTED`、MySQL `LAST_INSERT_ID`序列分配计划。
- setting普通插入/upsert、trigger claim/key、integration run/evidence、outbox插入和更新。
- preview lease创建、续租、所有权核对、完成和过期恢复。
- preparation冻结/读取及readonly task重复请求、活跃任务、claim、cancel、list、belongs事务族。
- 保留原有`BEGIN IMMEDIATE`事务边界；归档配置继续使用普通INSERT，冲突时整体回滚。
- outbox写入失败时sequence高水位同步回滚。

### Gateway仓储

- gateway_objects更新、插入、删除。
- gateway_logs插入、merge更新和2000条保留清理。
- MSSQL `TOP`及SQLite/MySQL `LIMIT`保留计划。
- 日志保留清理失败时日志插入整体回滚。

## 当前回归

| 项目 | 结果 |
| --- | --- |
| Python静态检查 | Ruff通过 |
| 后端全量 | 751 passed，1个既有Starlette/httpx弃用warning |
| 前端 | 213 passed；ESLint和Vite生产构建通过 |
| WPF控制合同 | 62 cases passed；未启动服务；保留既有CS8600 warning |

此前第一次后端全量出现的唯一失败是配置归档错误使用upsert，已恢复普通INSERT并重新运行完整全量；本报告只采用修复后的751项结果。

## 外部数据库边界

当前MSSQL/MySQL内容仅为离线SQL/事务计划和模拟行为核对：

- 未连接任何MSSQL、MySQL、NX、金蝶或考勤业务库。
- 未执行外部建表、迁移、写入、并发、隔离级别、排序规则或回退演练。
- `APPROVED_REPOSITORY_ENGINES`不得加入外部引擎。
- `repository_adapters_pending`继续列出Attendance、Gateway、Kingdee，表示真实运行适配和实库验收尚未完成。
- 未获得授权专用空库前，GUI和后端的外部切换总闸保持关闭。

## 候选验收

候选：

`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-080707\jev-workspace`

候选结果：

- Source hash：`74a09b24740d3c8f0b2fee595a917d5442bc969d6f7c44e7404acbac8bceccd5`，当前258项源码快照与候选一致。
- Content hash：`b9fe824adf2e1d8483c7b636f0f31eb537b62d55375aa695ba6543c5f057704b`。
- `SHA256SUMS.json`共728项，728/728通过；去重版本仓登记709项。
- `data-status`显示`engine=sqlite`、统一双库布局、外部切换关闭、外部DML执行关闭。
- SQLite仓储适配清单为Attendance、Gateway、Kingdee；三仓储均列出SQLite/MSSQL/MySQL离线计划。
- MSSQL和MySQL冻结预检均为14/14表，`selected_engine=null`、`fallback_engine=null`、迁移及切换均为false。
- `repository-adapters`、目标schema核验和停服独占锁阻断均保留。
- 候选服务为stopped，验收过程未启动服务、未连接外部数据库。

机器证据：

`E:\jev狗头军师\Jev-workspace\artifacts\storage-repository-adapters-20261127\acceptance-summary.json`

验收脚本不会启动JEV服务，不连接外部数据库，也不会重写候选身份。

## 后续阶段

1. 取得明确授权的空MSSQL/MySQL实例后，先核验DDL、权限、字符集/排序规则、服务器版本和驱动事务行为。
2. 按Attendance、Gateway、Kingdee逐仓储执行真实DML及失败回滚回归，但不允许部分仓储切换。
3. 完成逐表数量、内容指纹、生成值高水位、并发claim/租约和停服独占锁验收。
4. 三仓储同引擎实库回归全部通过后，才设计原子运行配置切换与有新写入情况下的回退方案。
