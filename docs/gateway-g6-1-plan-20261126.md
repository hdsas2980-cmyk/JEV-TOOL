> 2026-11-26 用户变更：GUI候选/多版本管理方案已撤销。GUI最新职责以 `E:\jev狗头军师\Jev-workspace\docs\launcher-service-console-plan-20261126.md` 为准；以下保留历史合同与证据，不作为继续实施多候选GUI的授权。

# G6-1 同源多查询执行合同（2026-11-26）

## 目标与边界
- 权威源码：E:\jev狗头军师\Jev-workspace；基线 G5 release-20261125-171947，19/27。
- 本批只闭合 S02，验收后目标20/27（74.1%）；不扩展G6-2数组参数或G6-3访问策略。
- Python业务后端、已有DBAPI风格交互、网关模块隔离不变；WPF仍只作启动控制薄壳。
- 不启动正式8766，不连接真实业务数据库；本次收尾使用独立 gateway-g6-final profile / 8887 临时验收（保留既有gateway-g6-qa / 8886与GUI绑定），结束停服。保留 gateway-qa 和全部历史候选。

## 前端先行合同
参考 D:\wwwroot\APIServer\DBAPI\dbapi-ui\src\components\api\common\SqlCode.vue 的同源多SQL与结果区域；不移植Java、XML脚本或复杂多编辑器状态。
1. 单查询默认；高级配置显式“同源多查询”，在现有SQL编辑器用分号分隔1～8条SELECT/查询CTE。
2. 写入模式不能启用多查询；保留原同源多DML事务行为。
3. 原结果区增加结果1…8分页签、每集行数/截断标记、总行数及总耗时；JSON可见完整结果集。
4. 保留高亮、补全、格式化、测试参数、保存后下线、导入映射/默认下线、文档导出。失败清空旧成功显示，不展示部分成功。

## Python协议与预算
- 新增 multiple_queries=false 配置；仅显式true时接受多条只读查询。
- 单查询返回键保持 columns/rows/row_count/truncated/committed，新增模式返回 result_sets（含index、columns、rows、row_count、truncated）、总row_count/truncated/committed；trace_id/duration_ms由原服务层补齐。
- 参数在各条SQL独立绑定；同一个源/连接依序执行，禁止混合DML、DDL、外部过程与动态片段。
- max_rows为所有结果集共享的返回行数上限，依SQL顺序分配；后续查询即使预算耗尽也执行并检查错误，只保留元数据及截断状态，不伪造空成功。
- 结果JSON共同2,000,000字节预算（含列名/结果集元数据，预留服务元信息空间），超限整体413。
- 同一次请求10秒执行预算（连接、查询、取数、转换）；每条/每次取数前后查总deadline，不重置。SQLite进度回调中断；SQL Server保留既有固定驱动timeout，不能按每条修改FreeTDS全局timeout影响其他模块。
- SQL Server当前阻塞调用不能保证精确10秒强杀；超预算不得再执行下一条或返回成功，外层HTTP12秒等待、后台名额占用直至驱动结束仍保持。不将此声称为真实SQL Server硬实时验收。
- 不承诺跨查询快照隔离、不增加写入权限、不返回任何失败前的部分结果。

## 候选与降级
- manifest/build identity显式声明 multiple_queries；启动/切换/回退只读扫描所有接口（包括未上线），拒绝不具备此能力的目标。
- 候选兼容切换/回退仅由开发验收脚本经本批控制器执行，不属于GUI功能。GUI当前单安装绑定不变；禁止用历史控制器绕过新能力保护。
- 构建沿用哈希固定、去重版本仓/同卷硬链接、profile隔离和端口身份校验。构建中不修改固定输入。不得编辑共享payload/object。

## 阶段验收（未完成不能提前打勾）
- [x] 实现：模型/解析/执行、结果分页签、文档与导入导出、语义降级守卫。
- [x] 单元/集成：1/8/9条、共享/缺失参数、只读限制、空集、总行/字节/时间预算、后段失败、单查询合同、DML事务回归。
- [x] 全量前后端与启动器测试；构建、版本仓校验、源文件漂移复核。
- [x] 实际候选EXE：HTTP/预览、导入导出、日志、隔离失败；浏览器高级开关/结果分页签/JSON/保存回填。
- [x] 开发控制合同：新profile兼容回退和不兼容拒绝，无业务配置漂移；GUI单安装绑定及原profile不变。
- [x] 全部临时服务停止，8766不变；更新覆盖矩阵和验收证据。

证据目录：E:\jev狗头军师\Jev-workspace\artifacts\gateway-g6-1-20261126。
超时设计依据：Python sqlite3官方set_progress_handler说明；pymssql官方Connection timeout说明（已于2026-11-26核对，FreeTDS超时为进程级）。

开工核对：2026-11-26未发现JEV进程或8766/8879/8884/8885监听。8884仍分配给旧gateway-qa，因此本批显式选择未分配且空闲的8886，不改变旧profile。
官方依据源码：`https://raw.githubusercontent.com/pymssql/pymssql/master/docs/ref/pymssql.rst`（timeout警告段）。

## 2026-11-26 恢复推进
先闭合G6-1最终RC2（release-20261126-075758），不复制新包、不改旧profile、不变更GUI绑定。新证据目录：E:\jev狗头军师\Jev-workspace\artifacts\gateway-g6-final-20261126。既有RC1结果仅为中间证据；最后以本轮完整回归、EXE、浏览器和停服证据决定是否计入20/27。

最终验收完成：`E:\jev狗头军师\Jev-workspace\docs\gateway-g6-1-verification-20261126.md`。S02计入已覆盖，20/27；下一批G6-2未实施，不预计入。
