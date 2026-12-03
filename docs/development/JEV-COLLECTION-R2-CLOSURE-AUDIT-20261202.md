# R2收口审计与真实验收入口（2026-12-02）

权威源码：E:\jev狗头军师\Jev-workspace。最新候选：release-20261202-105357；旧冻结回退节点：release-20261202-101812（数据兼容要求见末节）。结论：**完整目标尚未证明完成**。以下核对以原R2要求为准，不用测试数重定义范围，不把后续P4无界扩大为当前承诺。

## 1. 按原要求核对

| R2要求 | 现场依据 | 判断 |
|---|---|---|
| 来源类型/协议/鉴权/获取/格式/语义优先 | collection/contracts.py、catalog.py；Web分型编辑器；source-confirmation与preview | 三种来源已实现，不是统一数据库向导；真实来源授权仍另验 |
| Python核心，全Web采集，GUI不管采集 | Python collection包；launcher三主导航与collection-gui-removed回归 | 本机工程验证通过，未引入Java |
| 来源确认、三列预览、不完整草稿 | source_confirmation.py、dingtalk/mqtt/database_preview.py、checkpoints.py；既有浏览器与090223打包重启报告 | 已实现；钉钉固定结构确认不等于真实样例/权限 |
| 保存/发布/执行/计划分开 | repository/service/api；最终13组Runtime | 已验证，不自动运行草稿或旧发布 |
| 有限读取与持续订阅分型 | service.py、mqtt.py、contracts.Execution；MQTT本机Mosquitto回归 | 已实现；生产Broker会话/ACL另验 |
| 钉钉token、分页、限流、错误、取消、重放更正 | core/integrations/dingtalk/basic.py/errors.py；recovery/cancellation/service/store测试 | 合成transport+真实隔离存储回归通过；真实钉钉/NX未验 |
| 配置/缓存/采集存储隔离和NX表契约 | collection_store.COLUMNS（19列）、db_drivers；候选15+1表保全 | 本机已验；新增只读SQL已在2019隔离库通过，NX真实读取尚无证据 |
| 提交后推进水位/ACK，受控并发/队列/背压 | database_job.py、mqtt.py；真实MQTT与外库、崩溃实验既有证据 | 本机支持有界场景；不推导端到端exactly-once/断电保证 |
| 全量/增量、复合游标、类型/结构漂移 | database_reader/source/job、external测试 | MSSQL2019/MySQL8已验；2012实机未验；无唯一索引视图/任意SQL/CDC未开放 |
| 来源地址和TLS、凭据脱敏/轮换、CSRF | Broker/DatabaseConnection明确IP校验；credentials、security、API路由 | 原MSSQL证书缺口已在105357补齐并完成新包正负例验收；见JEV-COLLECTION-MSSQL-TLS-20261202.md。不把固定IP称任意域名支持 |
| 来源维护/使用/发布/执行/DDL分权 | collection/principals.py、authorization.py、execution_authority.py与Web账户管理 | 49条路由默认拒绝、计划/运行主体及Web已实施，1623/391/142回归通过；最终包接口/重启/Web已验，真实账号授权仍由管理员明确 |
| 旧配置备份、预览、确认、接管、匹配回滚 | legacy.py/ownership.py；配对恢复测试及HANDOVER文档 | 隔离流程已验，正式迁移未授权执行；不是跨模块分布式同一时点灾备 |
| 入口/返回/快速切页、错误可见 | GUI导航回归、Web既有证据、090223最终宽窄屏/返回/重进/刷新 | 当前已执行场景通过；真实托盘/Windows开机验收仍独立 |
| 阶段候选、源码固定、历史保全、回滚记录 | SOURCE-STATE、两个审计报告、源码快照、候选验收最新附录 | 最新105357已固定、未发布；旧101812及更早节点保留，兼容回退见末节 |
| HTTP/设备/Modbus/CDC | R2 P4后续按真实契约 | 未实现，非本次P0–P3可用能力，不在UI伪装可运行 |

## 2. 本轮增加的可执行交接材料

- JEV-COLLECTION-LIVE-ACCEPTANCE-20261202.md：输入最小集、钉钉新建与旧交接两条路径、读表核对、MQTT/2012门禁、回退步骤。
- JEV-COLLECTION-LIVE-ACCEPTANCE-RECORD.template.json：12项真实门禁均为not_run；模板本身不构成验收结果。
- validation/collection_nx_readonly_acceptance_mssql.sql：默认NULL拒绝，明确namespace及毫秒半开区间，聚合/结构只读，不返回个人明细。
- validation/collection_readonly_sql_validation.py：仅显式配置下创建随机库，SELECT-only用户执行查询、拒绝写入、保持数据并清理随机库；不访问业务JEV_SC。

本轮未修改产品构建输入，未打新候选。candidate-live-handoff-audit.json再次确认090223源码hash与整包793文件一致、旧库逻辑内容保全、版本仓去重待处理0。新SQL本机2019验证独立于产品1513/370/142测试数，不混加进旧构建报告。

## 3. 尚不能自行闭合的项目

1. 真实钉钉应用/权限、批准的人员日期范围和目标写入确认，以及NX的结果核对。
2. 真实生产MQTT批准的地址/主题/ACL/会话策略和可断线维护窗口。
3. MSSQL2012实例和隔离测试权限，不能用2019或兼容级别110代替。
4. 正式旧配置迁移与回退须操作者预览、确认、配对备份；不能因历史“持续推进”就静默迁移。
5. 细粒度分权机制与Web已实施；实际账号及对象授权仍由管理员明确，不能自动建立真实账号。
6. 真实Windows开机需要安排重启/登录窗口，本线程禁止擅自退出Codex或重启主机；托盘验收需确认精确JEV窗口而非系统通用退出控件。

目前不存在这些业务门禁已通过的可核实证据，不能mark complete。若无新的批准环境/真实数据/权限主体，继续重复构建或合成测试不能推进这些门禁；应保留候选和证据，等待必要输入而非制造新的“已完成”节点。

## 4. 09:22宿主保护复核与真实托盘预检

- 本轮仅只读检查进程、Windows Application事件及自动化窗口枚举；未启动或停止JEV，未向任何桌面窗口发出输入，未关闭Codex/浏览器，未改注册表或重启主机。
- 补足此前只按codex名称检查的证据范围：本机桌面宿主为安装路径下的ChatGPT.exe，主进程PID13428，启动于2026-12-01 16:53:18+08:00；同时记录其子进程及codex.exe。不能由当前进程存在反推历史从未发生窗口关闭或会话中断。
- 近48小时Application事件1000/1001/1002（上限500）返回NoMatchingEventsFound；不是发现并排除了全部退出原因。尚无足够证据确定用户所述退出的根因。
- sky.list_windows未返回任务栏/通知区域窗口，list_apps也未提供可用Explorer目标。因此真实托盘右键测试标记not_run，未凭猜测坐标/句柄操作退出，也未把已有ExitLifecycle自动回归当作真实托盘证明。
- 现场JEV/Mosquitto进程0，8766/18941/18942监听0。证据：backend/dist/evidence/collection-20261202/host-preservation-tray-preflight.json。
- 产品源码与候选未修改，不重复构建；继续保留090223推荐候选及080837回滚节点。真实托盘验收需可准确定位的通知区域或操作者完成；开机验收仍需单独安排登录/重启窗口，禁止为测试自行重启。


## 5. 收口复核更正：权限机制仍有本机可执行工作

本轮重新对照R2第七节，确认“来源维护、凭据使用、任务发布、执行、目标DDL分权”不是只能等待真实环境的项目。不能以尚未提供人员名单为由将该实现整体阻塞。已开始默认拒绝的权限机制，详见JEV-COLLECTION-AUTHORIZATION-BOUNDARY-20261202.md最新实施段。

基础账户/对象授权/JWT衔接已有代码和隔离测试；生产路由、计划主体和Web尚未接通，不算分权验收通过。原090223候选不变，源码与旧候选出现预期差异，后续须完整回归和新候选，不沿用旧包测试数证明新改动。长期目标保持active，不标blocked或complete；真实钉钉/NX/2012/生产迁移等外部门禁仍保留。


## 2026-12-02 10:18 分权Web接入复验进展

本条覆盖前述“runtime尚未注册/Web未接入”的阶段状态：采集账户现已接入同一JWT身份服务及Web前置登录；管理员账户管理、按对象过滤、操作权限、仅采集导航、未保存保护和撤权回登录已经隔离浏览器验收。完整后端1623通过（0失败/skip，含本机MSSQL2019、MySQL8、Mosquitto），前端391、GUI142通过。源代码464项输入已固定，旧090223包不变；新候选仍在构建验收，不能提前称正式交付。详细交互证据见JEV-COLLECTION-AUTHORIZATION-BOUNDARY-20261202.md，操作说明见JEV-COLLECTION-ACCOUNT-OPERATIONS-20261202.md。真实业务与Windows托盘/开机门禁不变，不自动迁移或发布。


## 2026-12-02 10:27 分权候选验收收尾

release-20261202-101812已完成完整构建（1623后端/391前端/142GUI）、新包分权与重启验证、既有采集打包回归、最终包Web桌面/390px表单/返回验收及前后793文件hash审计。原核心15表118行、采集1表0行保全；未自动创建真实账号、未迁移正式库、未发布。旧090223复核保留，但新授权元数据要求兼容程序/配对数据回滚，不允许直接使用旧程序。详细固定hash、证据和未完成门禁见JEV-COLLECTION-CANDIDATE-ACCEPTANCE-20261202.md最新附录；账户使用见JEV-COLLECTION-ACCOUNT-OPERATIONS-20261202.md。现场JEV/验收端口已清空，Codex/ChatGPT原进程仍在；退出根因未确认。长期目标继续保留真实业务门禁，不标complete。


## 2026-12-02 11:04 MSSQL TLS补齐最终状态

原R2证书校验缺口已补齐并形成release-20261202-105357候选。1649后端/403前端/142GUI完整构建通过，新包来源/目标错误CA、错名、缺CA拒绝，正例及重启成功；Web参数/错误/返回验收通过。仅采集显式策略升级，不静默改变其他模块连接策略。793文件前后校验、原15表118行核心/1表0行采集数据保全，旧101812不变但不含TLS修复。写入tls_contract后受管回退须支持collection_verified_mssql_tls_v1。证据和hash见JEV-COLLECTION-CANDIDATE-ACCEPTANCE-20261202.md最新附录及JEV-COLLECTION-MSSQL-TLS-20261202.md；真实业务和2012/生产证书/迁移/开机门禁不变，不标长期目标完成，不替换正式安装，不发布远程。最终JEV/验收端口清空，未关闭Codex或浏览器。

## 2026-12-02 11:30 授权审计运维缺口收口

105357阶段记录的审计容量限制现已补齐：管理员Web显式预览/归档、同库原子事务、分页历史/返回、无权限/令牌漂移、跨连接竞争和SQLite/MSSQL/MySQL失败回滚均验证。新候选release-20261202-111917：后端1673/前端410/GUI142，包内12组新门禁+13组既有采集回归，前后hash和业务库保全通过。旧105357不变但不含归档能力；已归档metadata回退需兼容能力或配对归档前数据。详情见JEV-COLLECTION-PRINCIPAL-AUDIT-20261202.md和候选验收最新附录。

本机本轮工程项已收口，真实钉钉/NX/生产MQTT/MSSQL2012/正式迁移/托盘/开机等12项仍not_run，长期目标保持active，不把模拟或本机SQL结果冒充真实验收。源码/候选/进程证据在principal-audit目录；未自动发布、切换生产或关闭Codex。

## 2026-12-02 11:57 正式钉钉执行链补齐

此前预览禁止跳转不等于执行链也禁止。实际Resources工厂现只为通用采集注入固定端点/禁止重定向/禁隐式代理/有界响应传输，旧考勤默认不变。新增50项回归，候选114244完整1723/410/142、包内14+13组、冻结模块代码对照、Web诊断/返回及包数据保全通过。原111917保留未改。完整要求证据和真实条件见JEV-COLLECTION-GOAL-AUDIT-20261202.md及当前候选附录。

当前剩余明确门禁需要真实环境或操作者授权：R2 P3指定SQL Server2012（本机只有15.0.2000.5），实际钉钉/NX范围、生产MQTT、正式配对迁移恢复、Windows托盘/登录窗口。这些条件连续多个阶段未变化；不能继续以重复候选或额外非必要功能替代。保留全目标，未完成，不自动发布或关闭宿主应用。
