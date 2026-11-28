# JEV Gateway G7 与外部数据库闭合验证（2026-11-27）

## 目标与边界

- 权威源码：`E:\jev狗头军师\Jev-workspace`。
- 使用本机专用隔离库验证MSSQL/MySQL，不连接NX、金蝶、正式考勤或其他业务库。
- 密码只通过进程临时环境变量传入，不写入源码、报告、候选元数据或机器验收JSON。
- 本报告记录专项实库、最终候选、冻结EXE、GUI/浏览器、漂移与停服闭合结果。
- 真实Apifox/NX→JEV→金蝶Save/Submit/Audit由用户随后执行，本轮不代跑。

## 已完成能力

### 统一运行仓储

- Attendance、Gateway、Kingdee/集成任务的14张业务表均支持SQLite、MSSQL、MySQL统一连接、schema和DML适配。
- MSSQL/MySQL各完成15/15表合同、中文/NULL/decimal/date往返、事务回滚、运行仓储直连和20并发sequence。
- SQLite迁移到双外部引擎均完成14表逐表行数和内容指纹核对，目标配置缺失时不静默回退SQLite。

### 备份、恢复与安全回退

- MSSQL完成COPY_ONLY+CHECKSUM备份及实际恢复。
- MySQL完成single-transaction逻辑备份及实际恢复。
- 自动备份按当前运行引擎分派。
- 回退前先创建外部原生备份；存在新增写入时反向迁移14表并核对行数、指纹、SQLite完整性和sequence高水位，确认后才原子替换并修改`jev.env`。

### Gateway D01/D02/S01/S03

- D01：SQL Server/MySQL真实只读账号完成连接测试、目录搜索、字段目录和参数化查询；密码不出现在管理响应中。
- D02：MySQL成为第二种生产数据源，要求TLS CA、禁用`local_infile`、只读查询使用只读事务。
- S01：使用结构化动态条件和显式SQL插入标记，字段、操作符和SQL片段不能由HTTP请求提供；可选空值跳过，数组仅用于IN/NOT IN。
- S03：实现显式字段映射、有界只读响应缓存和有界连续失败告警，不执行任意插件或脚本。

## 机器证据

| 证据 | 结论 |
|---|---|
| `artifacts/storage-external-20261127/acceptance-summary.json` | 双引擎schema、DML、事务、三仓储和并发sequence通过 |
| `artifacts/storage-external-20261127/backup-restore-summary.json` | 双引擎实际备份恢复、14表行数一致 |
| `artifacts/storage-external-20261127/rollback-acceptance-summary.json` | 双引擎反向迁移、安全回退和新增写入保留通过 |
| `artifacts/storage-external-20261127/gateway-external-sources-summary.json` | SQL Server/MySQL真实只读数据源验收通过 |
| `artifacts/gateway-g7-final-20261127/candidate-external-runtime-summary.json` | 160441冻结EXE双引擎迁移、运行、重启、原生备份和反向回退通过 |
| `artifacts/gateway-g7-final-20261127/mssql-gateway-runtime.json` | MSSQL下实际`/g/`、401/200/429、日志、任务清单与隔离检查通过 |
| `artifacts/gateway-g7-final-20261127/mysql-gateway-runtime.json` | MySQL下实际`/g/`、401/200/429、日志、任务清单与隔离检查通过 |
| `artifacts/gateway-g7-final-20261127/post-runtime-drift-160441.json` | 713个受管不可变文件运行后无缺失、无漂移 |
| `artifacts/gateway-g7-final-20261127/post-runtime-source-state-160441.json` | 267项来源文件hash与构建时一致 |
| `artifacts/gateway-g7-final-20261127/final-runtime-cleanliness-160441.json` | 候选stopped，6个JEV端口无监听，无JEV/GUI进程 |
| `artifacts/gateway-g7-final-20261127/final-storage-cleanliness-160441.json` | 双引擎临时数据库、登录和用户均已清理 |

## 最终候选回归

- 候选：`release-20261127-160441`，unsigned联调包，正式8766未切换。
- 后端：777/777通过，1条既有Starlette/httpx弃用warning。
- 前端：219/219通过；ESLint与Vite生产构建通过。
- Launcher合同：62/62通过。
- WPF Release：0警告、0错误；使用`C:\Users\Administrator\.dotnet\dotnet.exe`中的.NET SDK 10.0.404。
- 来源hash：`7026b35c34e4438cc69df4751700ae0892f37b0d7333812c29ad16b44e367190`。
- 内容hash：`b08e3cb20008f9848fb2f3105db7eb2d9cdb7fcef27f34d2eac8a4baeb99369e`；713个受管文件运行后无漂移。

## DBAPI覆盖结论

- 已覆盖：26/27（96.3%）。
- 部分覆盖：0/27。
- 未覆盖：S05 1/27（3.7%）。
- S05为明确产品边界：JEV是单机个人工具集，不建设集群或第二套独立管理服务；该项仍保留在分母中。

## 最终候选验收结果

1. 旧布局整理会自动升级旧仓储缺少的表/列并通过14表合同；迁移入口在连接目标库前再次fail-closed预检。
2. MSSQL/MySQL各复制14表/88行，冻结EXE恢复12个配置任务和12个执行任务；实际HTTP、Gateway日志、考勤和集成入口在重启前后保持一致。
3. MSSQL/MySQL原生备份均有明确核验标识，外部运行新增数据后均通过14表反向迁移回退SQLite。
4. GUI确认设置与WEB同源于候选`jev.env`，数据管理、迁移/回退、自动备份、登录部署、JEV-API-KEY和数据库驱动入口完整；GUI仅管理当前安装，无候选版本切换，无黑色命令框。
5. 浏览器确认连接测试、分组管理、目录搜索、当前表字段补全、高级结构化能力和小屏内部滚动；截图见`web-gateway-editor-160441.png`、`web-sql-completion-160441.png`、`web-gateway-advanced-small-160441.png`。
6. 来源hash与构建时一致，713个不可变候选文件无漂移；最终服务为stopped，验收端口无监听，临时数据库/用户已删除。

## 仍保留的人工业务验收

- 正式8766未切换。
- 真实Apifox→JEV→金蝶和NX→JEV→金蝶Save/Submit/Audit由用户执行；本轮没有连接或写入真实NX、金蝶、考勤业务库。
