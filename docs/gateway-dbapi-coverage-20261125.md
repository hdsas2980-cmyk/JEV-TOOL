# JEV 网关 DBAPI 能力覆盖复核（2026-11-27，G7与外部数据库更新）

## 当前结论

**已覆盖26/27（96.3%），部分覆盖0/27（0%），未覆盖1/27（3.7%）。剩余未覆盖项仅S05，属于明确的单机产品范围决策，不是待补代码缺陷。**

权威源码：E:\jev狗头军师\Jev-workspace。最终联调候选为`release-20261127-160441`；双外部引擎冻结EXE、GUI/浏览器、漂移和停服验收已完成，正式8766未切换。

本轮新增闭合D01、D02、S01、S03。SQL Server与MySQL真实只读数据源完成连接、元数据、搜索、字段、参数化查询、中文/decimal/date往返和密码隐藏验收；MySQL成为第二种生产数据源并强制TLS CA。动态SQL采用显式`/*JEV_WHERE*/`或`/*JEV_AND*/`标记、字段/操作符白名单和参数绑定，不移植任意XML/脚本。插件能力以JEV原生有界方案替代：显式结果字段映射、只读HTTP响应缓存（TTL最多300秒、256项/16MB）和连续失败本地告警（阈值最多20、最多100条、可确认）。最终回归为后端777、前端219、Launcher合同62，WPF Release构建0警告0错误。详细专项证据见`docs/gateway-g7-external-storage-verification-20261127.md`。

15:59历史停服复核原文保留在E:\jev狗头军师\Jev-workspace\artifacts\gateway-g5-launcher-20261125\coverage-before-g5.md；不把历史候选的运行状态当成当前承诺。

## 计数规则（沿用，不更换分母）

1. 原路线图27项按项等权，未穷举DBAPI全产品；不是代码行覆盖率、工时完成率或生产验收率。
2. 已覆盖只指该行约定日常操作和所列边界有JEV原生实现与证据，不意味着所有协议/文件/插件/部署形态等价。
3. 部分覆盖不折半计入已完成；明确不做也保留未覆盖，不能靠剔除S05把比例抬高。
4. D01/D02必须由真实外部数据库只读账号验收；本轮已在隔离SQL Server/MySQL库完成，SQLite与mock不作为替代证据。
5. 旧项的边界不因后续批次增量而自动扩大，例如A04下载文件系统落点、DBAPI文件兼容、任意复杂SQL语义均未新增宣称。

## 27项逐项状态

证据路径相对E:\jev狗头军师\Jev-workspace，外部DBAPI源码路径保持原值。

| ID | 能力 | 当前状态 | 行内验收范围与保留缺口 | 证据入口 |
|---|---|---|---|---|
| E01 | SQL高亮、当前行、括号匹配 | 已覆盖 | CodeMirror SQL编辑器已实现；沿用已验收视觉。 | frontend/src/gateway/sql-editor.js |
| E02 | 关键字、表/字段、别名提示 | 已覆盖 | 选定数据源元数据和常见别名补全；不是任意复杂SQL语义解析器。 | frontend/src/gateway/sql-support.js |
| E03 | SQL格式化 | 已覆盖 | MSSQL/SQLite格式化、绑定参数保护、撤销；不执行SQL。 | frontend/src/gateway/sql-format.js |
| E04 | 展开、运行、解析参数 | 已覆盖 | 原工作区闭环及快捷键保留；执行不会静默补测试参数。 | frontend/src/gateway/workspace.js |
| E05 | 表字段目录、搜索与插入 | 已覆盖 | 目录搜索、标识符安全插入、按需加载及失败降级。 | frontend/src/gateway/metadata-cache.js |
| E06 | 编辑历史、查找替换、配对 | 已覆盖 | 编辑器历史、撤销重做、查找替换及配对已验证。 | frontend/src/gateway/sql-editor.js |
| A01 | API创建、编辑、详情、上下线、删除 | 已覆盖 | JEV原生接口生命周期可用；并非复制DBAPI页面。 | frontend/src/gateway/workspace.js |
| A02 | 接口搜索、分组和状态筛选 | 已覆盖 | 名称/路径/说明、分组/状态、分页。 | frontend/src/gateway/model.js |
| A03 | 选中接口导出配置 | 已覆盖 | 选择范围及全量导出，JEV配置格式，不含连接凭证。 | frontend/src/gateway/model.js |
| A04 | 批量可读接口文档 | 已覆盖 | Markdown/HTML及Python/cURL示例；下载文件系统落点未实证，不计入本行验收。 | frontend/src/gateway/g3.js |
| A05 | 配置导入 | 已覆盖 | JEV格式、显式源/组映射、预检、原子提交、默认下线；不支持直接导入DBAPI原始文件。 | backend/src/jev_workspace/gateway/service.py |
| A06 | 分组维护 | 已覆盖 | 创建、编辑、删除及引用保护；不包含DBAPI独立分组文件导入导出。 | backend/src/jev_workspace/gateway/api.py |
| P01 | 参数类型、说明、自动识别、默认值 | 已覆盖 | date专用类型、日期控件/默认值、严格YYYY-MM-DD、闰年/缺省/null及类型绑定已通过。SQL Server仅适配层单元验证，真实库仍由D01单列。 | backend/tests/test_gateway_g5.py |
| P02 | JSON及表单请求 | 已覆盖 | GET query、POST JSON和URL编码表单可用；UTF-8/重复键/混合参数/格式不匹配/超限防线通过。不含multipart、文件、嵌套对象；G6-2增补四类平铺数组，GET/表单采用单键JSON编码。 | artifacts/gateway-g5-launcher-20261125/actual-exe-runtime.json |
| P03 | 数组/复杂参数 | 已覆盖 | DBAPI已核实的string/bigint/double/date四类平铺数组已完成配置/默认值/绑定/三协议/调试/导入/文档闭环；1～100项、共享500元素/900绑定，仅IN/NOT IN。无任意嵌套对象、XML模板或DBAPI线协议等价承诺。 | docs/gateway-g6-2-verification-20261126.md |
| R01 | 测试参数格式化、结果表格 | 已覆盖 | 测试JSON格式化和表格/JSON结果展示；支持既有单查询及显式同源多结果分页签。 | frontend/src/gateway/workspace.js |
| R02 | 已上线HTTP接口授权调用 | 已覆盖 | 隔离实际EXE验证401/200/422及生成示例调用；不等价于真实业务数据库验收。 | artifacts/gateway-g3-20261125/exe-verification.json |
| D01 | 数据源管理、连接测试、元数据 | 已覆盖 | SQL Server与MySQL真实隔离库完成连接测试、表搜索、字段目录和参数化只读查询；管理响应不返回密码，写入开关保持关闭。 | artifacts/storage-external-20261127/gateway-external-sources-summary.json |
| D02 | 多种生产数据库 | 已覆盖 | SQL Server与MySQL均为生产数据源；MySQL要求TLS CA、禁用`local_infile`并使用只读事务。SQLite仍仅作为开发沙箱/本地存储。 | backend/src/jev_workspace/gateway/database.py |
| T01 | 应用授权、调用凭证 | 已覆盖 | 应用分组授权、凭证轮换/撤销；采用JEV凭证合同，不承诺DBAPI令牌协议兼容。 | backend/src/jev_workspace/gateway/service.py |
| L01 | 日志过滤、检索、分页 | 已覆盖 | 服务端路径/状态/调用方/时间等筛选与分页；只含已持久化的最近2000条记录。 | backend/src/jev_workspace/gateway/storage.py |
| L02 | 趋势及聚合监控 | 已覆盖 | 小时趋势、状态聚合、应用/API/耗时/直连IP Top5可用；HTTP与SQL调试分开。路由内有界审计显示失败/丢弃/延迟，保留2000条；不宣称网络层全量监控。 | artifacts/gateway-g5-launcher-20261125/browser-rankings.txt |
| S01 | if/foreach/where/trim动态SQL | 已覆盖 | JEV原生结构化动态条件：SQL显式放置唯一WHERE/AND标记，字段与操作符来自保存配置白名单，HTTP仅提供绑定值；支持可选条件和IN/NOT IN数组，不执行XML、表达式或任意脚本。 | backend/src/jev_workspace/gateway/sql.py |
| S02 | 多SQL、多结果集与事务 | 已覆盖 | 显式开启同源1～8条只读查询，各集独立展示，共享行数/2MB/执行预算，失败无部分结果；保留同源受控DML事务及单查询响应。写入默认关闭，不承诺跨查询快照或真实SQL Server硬实时超时。 | docs/gateway-g6-1-verification-20261126.md |
| S03 | 转换、缓存、告警插件 | 已覆盖 | 采用JEV原生有界替代：单查询显式字段选择/重命名；仅上线只读HTTP缓存，TTL 0～300秒、最多256项/16MB、配置变更清空；连续失败达到0～20阈值生成最多100条本地告警并可确认。不执行外部插件、Python、JavaScript或回调。 | backend/src/jev_workspace/gateway/native_features.py |
| S04 | 防火墙和管理用户 | 已覆盖 | `/g/`支持默认关闭的直连IPv4/IPv6/CIDR允许/拒绝策略，deny优先且不信任代理头；应用支持单实例原子限流、429/Retry-After、有限桶容量和重启重置。继续复用JEV管理登录，不增加第二账号体系，不宣称代理链或集群一致性。 | docs/gateway-g6-3-verification-20261127.md |
| S05 | 集群及独立管理服务 | 未覆盖 | 明确不属于当前个人/单机工具集目标，不为对齐DBAPI引入多服务部署。 | docs/gateway-dbapi-roadmap-20261125.md |

## G5新增证据

证据根：E:\jev狗头军师\Jev-workspace\artifacts\gateway-g5-launcher-20261125。

- build-rc3.txt：前端163、后端532通过（1条既有warning）；这是测试用例数，不是27项分母。
- actual-exe-runtime.json：日期、表单编码与边界、8次HTTP→8条审计、真实IP和四类排行。
- browser-editor.png、browser-date.png、browser-rankings.png：现有视觉内新增控件及真实结果；保存日期默认值后接口按既定规则下线。
- browser-preview-logs.txt：管理SQL调试单独筛出1条，不混入8条HTTP。
- actual-exe-isolation.json：关闭/损坏网关时核心与集成仍可用；生产登录鉴权未放松。
- coverage.json：机器可读27项清单；原16/27基线保留previous字段。

## G6-1新增证据

证据根：E:\jev狗头军师\Jev-workspace\artifacts\gateway-g6-final-20261126。
- backend-tests.txt / frontend-tests.txt / frontend-build.txt / launcher-tests.txt：580 / 174 / 构建通过 / 56。
- actual-exe-runtime.json / actual-exe-timeout-and-recovery.json：多结果、旧响应、共享预算、10.028秒SQLite超时504且无部分结果，随后正常请求恢复。
- browser-*.txt/png：高级开关、结果标签/键盘/JSON、截断与空集区分、失败清旧结果、保存下线和回填。
- actual-exe-prepare.json / actual-exe-guards.json：空数据兼容回退；多查询配置存在时旧版本拒绝；端口、revision、env与文件集合漂移拒绝。
- actual-exe-isolation.json：关闭/损坏网关不影响核心和集成，正式模式管理登录仍有效。
- preservation-after.json / final-inputs.json / final-runtime.json：14个既有文件hash保持、当前输入匹配RC2、GUI绑定不变、全部停服。

## G6-2新增证据

证据根：E:\jev狗头军师\Jev-workspace\artifacts\gateway-g6-2-20261126。
- build.txt / backend-tests.txt / frontend-tests.txt / launcher-tests.txt：649 / 207 / 56；lint/build通过。
- runtime-results.json / actual-exe-timeout-and-recovery.json：四类数组×GET/JSON/form，显式边界、默认值、注入不执行；共享绑定预算与10.021秒超时恢复。
- browser-checks.json / browser-*.txt/png：类型/默认值/错误位置/日期/解析/多结果/保存下线与回填/真实表单调用。
- generated-example-result.txt / generated-curl-result.json：直接运行生成示例，真实返回两结果集共3行。
- actual-exe-guards.json / actual-exe-isolation.json：数组旧版本拒绝、端口/配置/文件集合漂移和模块隔离。
- final-inputs.json / preservation-after.json / final-runtime.json：225项源码匹配、27文件不变、95.16%复用、全部停服。

## G7与外部数据库新增证据

- `artifacts/storage-external-20261127/acceptance-summary.json`：MSSQL/MySQL各15/15表、14张业务表、三仓储真实连接、事务回滚和20并发sequence。
- `artifacts/storage-external-20261127/backup-restore-summary.json`：双引擎原生备份、校验和实际恢复，14表行数一致。
- `artifacts/storage-external-20261127/rollback-acceptance-summary.json`：双引擎自动备份、安全反向迁移和外部新增写入保留。
- `artifacts/storage-external-20261127/gateway-external-sources-summary.json`：SQL Server/MySQL真实只读数据源连接、目录、字段、参数查询和敏感信息隐藏。
- `artifacts/gateway-g7-final-20261127/candidate-external-runtime-summary.json`：160441冻结EXE在MSSQL/MySQL下完成旧库升级、14表/88行迁移、12个配置任务与12个执行任务恢复、重启持久化、原生备份和反向回退。
- `artifacts/gateway-g7-final-20261127/post-runtime-drift-160441.json`：713个候选不可变文件无缺失、无漂移；来源267项hash一致。
- `artifacts/gateway-g7-final-20261127/web-gateway-editor-160441.png`、`web-sql-completion-160441.png`、`web-gateway-advanced-small-160441.png`：目录/参数240px对齐、WMMG当前表字段补全和800x600内部滚动。
- 后端777、前端219、Launcher合同62；WPF Release构建0警告0错误。

## 仍未完成与边界

- 未覆盖仅S05：明确不建设集群和第二套独立管理服务，仍保留在27项分母中。
- 26/27是能力清单覆盖率，不是正式8766切换或真实金蝶业务写入验收率；候选与技术验收已闭合，但正式8766仍未切换。
- 真实Apifox/NX→JEV→金蝶Save/Submit/Audit由用户后续执行；本轮不代跑，也不把历史成功记录当作本轮业务闭环。
- L02仍保留完整性边界：最近2000条已持久化记录，审计队列有限，故障/丢弃可见；不宣传无限期、网络层或代理链全量监控。

后续目标与授权边界见E:\jev狗头军师\Jev-workspace\docs\gateway-dbapi-roadmap-20261125.md。G6-3详细证据见E:\jev狗头军师\Jev-workspace\docs\gateway-g6-3-verification-20261127.md；本轮专项证据见E:\jev狗头军师\Jev-workspace\docs\gateway-g7-external-storage-verification-20261127.md。
