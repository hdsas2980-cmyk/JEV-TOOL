# JEV业务仓储DML方言基础验收（2026-11-27）

## 本轮目标与结论

本轮目标是先建立JEV自身业务仓储的DML方言接口，以SQLite为唯一可执行引擎完成最小接入和行为等价回归，同时为MSSQL/MySQL生成不联网的SQL、事务、生成键和迁移重置计划，并明确证明失败事务回滚、外部计划不可执行、模块不能隐式回退SQLite。

结论：**DML计划基础和网关仓储SQLite最小接入已完成，外部运行库切换仍未开放。** 当前不是MSSQL/MySQL仓储适配完成版，也没有连接、建表或写入任何外部数据库。

## 源码实现

### 统一DML计划接口

新增：

- `E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\storage_dml.py`
- `E:\jev狗头军师\Jev-workspace\backend\tests\test_storage_dml.py`
- `E:\jev狗头军师\Jev-workspace\scripts\storage_dml_acceptance.py`

`StorageDmlDialect`当前覆盖：

1. SQLite、MSSQL、MySQL的标识符引用和DB-API占位符；值始终保留在参数序列，不插入SQL文本。
2. 有界插入、批量插入计划、更新和删除；空WHERE的更新/删除直接拒绝。
3. 普通冲突、忽略冲突和冲突更新；MSSQL使用显式UPDATE/IF分支，不做字符串级SQL替换。
4. 显式排序分页；SQLite/MySQL参数顺序为limit、offset，MSSQL为offset、limit。
5. SQLite `RETURNING`、MSSQL `OUTPUT INSERTED`、MySQL `lastrowid`生成键策略。
6. SQLite `BEGIN IMMEDIATE`、MSSQL `BEGIN TRANSACTION`、MySQL `START TRANSACTION`事务计划。
7. MSSQL `IDENTITY_INSERT`/`DBCC CHECKIDENT`、MySQL `AUTO_INCREMENT`、SQLite `sqlite_sequence`生成值复制与高水位重置计划。
8. 三引擎唯一冲突分类，不导入或连接外部驱动。
9. `execute_sqlite_plan`只允许SQLite执行；任一语句失败都会调用rollback，MSSQL/MySQL计划在接触连接对象前即被拒绝。

### SQLite最小接入

`GatewayStore`构造时显式核对仓储引擎，目前只允许`sqlite`。网关对象的更新、插入和删除已通过同一DML接口生成参数化语句；既有表结构、序列高水位、事务边界、错误输出和接口契约未改变。

本轮没有一次性重写网关所有查询，也没有改写Kingdee和Attendance仓储。该范围用于先证明接口可落地且不破坏现有SQLite行为，后续仍需逐仓储接入。

### 禁止部分切换和隐式回退

新增的运行路由计划固定返回：

- 外部目标未满足全部仓储适配时，`selected_engine=null`；
- `fallback_engine`始终为`null`，不会把缺失适配的模块静默写回SQLite；
- 即使模拟三个仓储均声明支持MSSQL，仍受`external-switch-disabled`阻断；
- `GatewayStore(..., engine="mysql")`会在创建数据库文件前失败。

`data-status`和`data-preflight`已包含该机器可读路由结果。原有`repository-adapters`阻断继续保留，因为当前只完成通用计划和网关SQLite最小接入，不等于三个仓储的MSSQL/MySQL运行适配。

## 回归结果

| 项目 | 结果 |
| --- | --- |
| DML新增专项 | 24 passed |
| 存储、数据管理及全部网关专项 | 263 passed，1 warning |
| 后端全量 | 727 passed，1 warning |
| 前端 | 213 passed；ESLint和Vite生产构建通过 |
| WPF控制合同 | 62 cases passed；未启动服务 |
| 静态检查 | 新增/改动Python文件Ruff通过 |

唯一Python warning仍是既有Starlette TestClient/httpx弃用提示。本轮单独调用系统.NET 9会因项目目标为.NET 10而失败，随后使用已安装的`C:\Users\Administrator\.dotnet\dotnet.exe`（SDK 10.0.404）完成62项控制合同；编译保留既有1个CS8600可空性warning。

## 候选与冻结运行验收

候选：

`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-073746\jev-workspace`

身份与包核对：

- Source hash：`a4903f034554cb51bc2a20c64cdd344627d5de2a561249253349a73f3dd494f5`
- Content hash：`cdd9f15fa14399a0e15846caa7d8455266fa5309823e11ed5853e86ad8da7d04`
- 当前252项源码快照与候选Source hash一致。
- `SHA256SUMS.json`共728项，728/728通过。
- 去重版本仓登记709个不可变文件。
- 候选为未签名development联调包，没有切换正式8766。

冻结EXE在独立复制的SQLite双库上分别执行MSSQL和MySQL迁移预检：

| 核对项 | MSSQL | MySQL |
| --- | --- | --- |
| 源表合同 | 14/14，通过 | 14/14，通过 |
| 运行引擎选择 | null | null |
| 隐式SQLite回退 | null | null |
| 外部迁移可执行 | false | false |
| 切换可用 | false | false |
| 外部连接/写入 | 未发生 | 未发生 |

候选本身的`data-status`显示运行引擎和目标均为SQLite，网关SQLite接入已列出，外部DML执行为false。候选服务状态为stopped；最终核对8766、8879、8892、8893无监听。

机器证据：

`E:\jev狗头军师\Jev-workspace\artifacts\storage-dml-20261127\acceptance-summary.json`

该目录同时保存当前源码快照、完整MSSQL/MySQL预检结果及预检使用的隔离SQLite副本。来源候选数据库未修改。

## 未完成边界

1. Kingdee、Attendance尚未接入统一SQLite DML接口；Gateway也仅完成对象写路径的最小接入。
2. 通用MSSQL/MySQL SQL计划不等于具体仓储已经实现；复杂查询、JSON表达式、锁语义、租约、序列分配和日志聚合仍需逐仓储改造。
3. 没有授权专用空MSSQL/MySQL数据库，因此未执行真实DDL、DML、并发、隔离级别、排序规则、内容指纹、切换或回退演练。
4. 正式8766、真实NX/金蝶/考勤业务验收和外部数据库原生备份仍不在本轮完成范围。

## 下一目标

下一阶段不开放切换按钮，按风险从低到高继续：

1. 将Attendance仓储接入SQLite方言，覆盖人员/记录upsert、游标分页、批量状态更新和双连接事务边界；完成行为等价回归。
2. 为Attendance生成MSSQL/MySQL仓储级计划，使用模拟连接核对SQL、参数顺序、commit/rollback和唯一冲突，不连接真实数据库。
3. 再处理Kingdee仓储的幂等claim、租约、sequence、预览事务和readonly task事务；每个事务族单独迁移和回归。
4. 三仓储均完成后增加逐表内容指纹、生成值重置及全仓储同引擎门禁；在取得授权空库前仍保持外部运行路由为null。
