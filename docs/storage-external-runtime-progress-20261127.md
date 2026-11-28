# JEV MSSQL / MySQL运行仓储阶段报告（2026-11-27）

## 本轮已落地

- 本机MSSQL默认实例确认运行在`127.0.0.1:14333`；建立专用隔离库`JEV_MSSQL_ACCEPTANCE`和最小验收账号，未连接NX、金蝶或其他业务库。
- 使用`D:\mysql\MySQLServer8.0\mysql-8.0.44-winx64`安装独立Windows服务`MySQL80JEV`，监听本机`3306`。数据目录为`D:\mysql\JEV-MySQL80\data`，未覆盖原`MySQLServer8.0`数据目录。
- MySQL启用`require_secure_transport`，使用独立CA及带`localhost/127.0.0.1/::1` SAN的服务证书；JEV目标配置新增TLS CA路径。
- Schema合同升级到v3：14张业务表加1张内部sequence表；修正MySQL复合索引长度、应用分配sequence误渲染为IDENTITY/AUTO_INCREMENT的问题。
- Attendance、Gateway、Kingdee三仓储增加MSSQL/MySQL运行连接适配；保留显式外部配置要求，不允许缺少目标配置时静默回退SQLite。
- 修正实库暴露的问题：Kingdee outbox遗漏`performance_json`、MSSQL嵌套事务未真正提交、MySQL日志保留子查询限制、MSSQL/MySQL分页和日志统计方言差异。
- 增加停服迁移与原子切换：先创建SQLite备份，只接受专用空目标库，创建目标schema，复制14表，重置identity/sequence，逐表核对行数和内容指纹，最后才写入`JEV_STORAGE_ENGINE`。
- GUI数据管理页已接入“迁移并切换运行数据库”，仅在SQLite双库布局且目标为MSSQL/MySQL时启用，并保留明确的破坏性操作确认。
- 外部数据库原生备份与恢复已完成：MSSQL使用COPY_ONLY+CHECKSUM备份并实际恢复，MySQL使用single-transaction逻辑备份并实际恢复；自动备份会按当前运行引擎分派。
- 安全回退已完成：无漂移时可直接切回保留SQLite；存在外部新增写入时，先反向迁移14张业务表到暂存SQLite，核对逐表行数、内容指纹、完整性和sequence高水位后再原子替换，最后一步才修改`jev.env`。
- Gateway生产数据源已新增MySQL，要求显式TLS CA、禁用`local_infile`并对只读查询设置只读事务；SQL Server与MySQL真实只读数据源均完成连接、目录、字段、搜索、参数化查询和敏感信息隐藏验收。

## 实库证据

机器证据：`artifacts/storage-external-20261127/acceptance-summary.json`

备份恢复证据：`artifacts/storage-external-20261127/backup-restore-summary.json`

安全回退证据：`artifacts/storage-external-20261127/rollback-acceptance-summary.json`

Gateway外部数据源证据：`artifacts/storage-external-20261127/gateway-external-sources-summary.json`

MSSQL和MySQL均通过：

- 15/15目标表与完整列合同；4个sequence计数器初始化。
- 中文、NULL、`DECIMAL(18,4)`、日期参数往返。
- 事务失败整批回滚。
- Attendance人员、记录、任务写读与分页。
- Gateway对象、日志、保留清理和统计查询。
- Kingdee设置、trigger claim、运行/租约、readonly task、outbox。
- 三个运行仓储类直接连接实库回归。
- 20并发sequence分配唯一且连续。
- SQLite→MSSQL与SQLite→MySQL的隔离临时安装迁移均完成14表、6行样本、内容指纹核对和运行引擎切换；迁移根目录随后删除，未保留含密码测试文件。

## 最终候选与回归

- 最终联调候选：`backend/dist/release-20261127-160441/jev-workspace`，unsigned，不切换正式8766。
- 后端：777/777通过，1条既有Starlette/httpx弃用warning。
- 前端：219/219通过；ESLint与Vite生产构建通过。
- WPF控制合同：62/62通过；WPF主项目使用固定.NET 10 SDK构建成功，0警告、0错误。
- 来源hash：`7026b35c34e4438cc69df4751700ae0892f37b0d7333812c29ad16b44e367190`。
- 候选不可变内容hash：`b08e3cb20008f9848fb2f3105db7eb2d9cdb7fcef27f34d2eac8a4baeb99369e`；713个受管文件运行前后无缺失、无漂移。

## 冻结EXE、GUI与浏览器闭合结果

- `artifacts/gateway-g7-final-20261127/candidate-external-runtime-summary.json`证明MSSQL/MySQL均从旧三库布局自动升级到14表统一合同，迁移预检无阻断，冻结EXE复制14表/88行后成功启动。
- 双引擎均恢复12个集成配置任务和12个集成执行任务；状态、日志、readonly入口、考勤、Gateway工作区及实际`/g/`的401/200/429与日志检查通过，停止重启后配置和日志仍存在。
- MSSQL备份核验为`sqlserver-copy-only-checksum`，MySQL为`mysqldump-header-and-checksum`；两者均在外部新增运行数据后执行14表反向迁移并安全回退SQLite。
- 实机回退首次发现SQL Server `BIT`返回`bool`而SQLite保存`0/1`导致指纹误判；已统一摘要规范化并增加回归，`backend/tests/test_data_management.py`现为25/25通过。
- GUI实机确认只绑定当前安装，不提供候选切换；服务、系统参数、OCR、考勤、接口、网关、登录与部署、数据管理均读取同一个`jev.env`。管理员密码、部署模式、开发免登录、JEV-API-KEY、MSSQL/MySQL/SQLite、MySQL TLS CA、mysqldump、自动备份均可查可改；未出现伴随黑色命令框。
- 浏览器实机确认数据源未保存前连接测试、接口分组管理、DATABASE EXPLORER搜索、当前`WMMG`表的`id/code/name/amount`补全、动态条件、结果映射、缓存TTL和失败告警配置均可见可操作；1280宽度下目录与参数区均为240px，高级页在800x600使用内部滚动而不溢出页面。
- 最终候选已重置为统一SQLite、服务停止；`final-runtime-cleanliness-160441.json`确认8766/8876/8879/8897/8898/8899均无JEV监听且无JEV/GUI进程，`final-storage-cleanliness-160441.json`确认临时MSSQL/MySQL数据库、登录和用户均已删除。MSSQL/MySQL服务保留运行。

## 保留边界

1. S05保留为27项分母中的唯一未覆盖项：JEV定位为单机个人工具集，不建设集群或第二套独立管理服务。
2. 正式8766未切换，候选仍是unsigned联调版本。
3. 真实Apifox/NX→JEV→金蝶Save/Submit/Audit由用户后续执行，不计入本轮自动验收，也不能由历史记录替代。
