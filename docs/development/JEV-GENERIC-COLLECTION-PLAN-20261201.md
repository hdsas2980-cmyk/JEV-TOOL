# JEV 通用采集服务方案：来源优先、分型适配、Web 管理

日期：2026-12-01｜修订：R2（替代本文件上一版数据库导向流程）
状态：R2需求基线已获用户确认，按P0–P3分阶段实施中。本文保留原设计范围，不以当前实现重定义验收；最新实施、候选与未闭合门禁见 JEV-COLLECTION-IMPLEMENTATION-20261201.md、JEV-COLLECTION-ACCEPTANCE-MATRIX-20261201.md 及 JEV-COLLECTION-CANDIDATE-ACCEPTANCE-20261202.md。原“仅评估、不改代码”是确认前的阶段边界，不再描述当前进度。

## 一、纠偏结论与边界

上一版虽然列出钉钉、MQTT、Modbus，但主线仍是“来源连接→发现结构→字段映射”，并用一个触发枚举混合批任务与长驻订阅。这不能证明支持多种来源。本版撤销该通用向导与统一读取生命周期的假设。

正确顺序：**来源类型/具体产品 → 接入协议与鉴权 → 获取机制 → 原始载荷格式 → 记录提取与语义 → 目标表写入。**

- 来源不是数据库的别名。数据库只是其中一类；统一写入数据库不代表来源都是表。
- 钉钉是有业务语义的专用 API 适配器，不让用户手工编排获取 token、分页请求和解析步骤。
- MQTT 是消息传输协议，不等于 JSON 数据格式；协议接入与载荷解码分别定义。
- 元数据驱动意味着“描述已实现、版本化的能力”，不是任意 JSON 能产生新协议。新协议/特殊鉴权仍需 Python 代码及测试。
- 全部采集参数、凭据、目标库初始化、任务与日志在 Web；GUI 仅管主机、身份、核心库与服务生命周期。
- 复用现有 UI 组件、草稿/发布机制、驱动基础，不复用集成服务的来源数据库领域模型、金蝶投递链或人工复核锁作为采集领域模型。
- JEV 完成获取、必要解码、字段提取、类型转换与持久化。业务清洗和业务规则仍由 NX 负责；不扩为通用 ETL 编程平台。
- Python 核心不变，不引入 DataX/DataLink/NiFi 的 Java 运行时。外部项目仅供架构参考。
- 现有考勤名称、后台配置、调度、历史数据与 NX 读表契约不因本方案自动改变。未来接口触发只启动已发布任务，不增加考勤导出接口。

## 二、来源盘点：必须先回答的六个问题

每个适配器实施前提交一张来源契约卡：
1. 是哪个产品/协议、什么接口或协议版本？
2. 如何连接和鉴权，凭据由谁发放、如何刷新？
3. 主动拉取、持续订阅、周期采样还是日志变更读取？
4. 收到 JSON、XML、文本、二进制、数据库行还是寄存器值？
5. 如何拆成记录，记录身份、事件时间、更新语义是什么？
6. 能否重读、续传、确认、去重？哪些失败会丢数据或重复？

下表是设计分类，不是现有支持清单：

| 来源 | 接入与鉴权 | 载荷/记录定位 | 获取与恢复语义 | 专用配置，不应出现的页面 |
|---|---|---|---|---|
| 钉钉考勤 | 平台应用凭据，经适配器获取/缓存平台 token；固定业务 API | API JSON；固定返回数组及字段契约 | 按人员/时间窗口分页拉取；窗口完成、重叠补采和稳定键更新 | 应用、授权校验、人员范围、日期；不出现源数据库/SQL/表树 |
| 通用 HTTP API（后续） | URL、方法、经审核的认证策略；复杂签名需专用适配器 | 显式选 JSON/XML/文本等已实现解码器，配置记录路径 | 页码/游标/下一页规则、终止条件、限流与重试 | 请求参数、响应样例、解析预览；不是把所有 API 都包装成钉钉 |
| MQTT（后续） | Broker、协议版本、TLS、账号或证书、Client ID | topic + payload；JSON/文本/二进制需分别指定解码契约 | 持续订阅；会话、QoS、重连、背压和消息确认 | 订阅过滤器、采样、解码；不出现 SQL/分页/数据库水位 |
| 数据库（后续） | 统一驱动、主机/端口/库、只读凭据 | 表/视图/受控查询产生的类型化行 | 全量分块或增量轮询；复合游标、快照边界；CDC 独立设计 | 本分支才显示表树、SQL、唯一键、增量字段 |
| 工业协议（后续待确认） | 暂按 Modbus 设备采样规划，具体 TCP/RTU 范围须确认 | 点位/寄存器映射、类型、字节序、单位及质量状态 | 周期采样；超时、离线、恢复；默认只读 | 设备/点位表，不套 JSON 数组或关系表发现 |

文件、Webhook 等不列入当前承诺；未来新增来源必须补齐上述契约，不靠复用名称宣称支持。

### 2.1 钉钉：固定适配器，不是通用 HTTP 配置器

本地已核对的现有实现：
- 文件：backend/src/jev_workspace/core/integrations/dingtalk/basic.py。
- _get_access_token：appkey/appsecret → /gettoken，按 expires_in 缓存并提前刷新；测试直配 token 分支是现有兼容行为，不作为新界面默认流程。
- fetch_attendance：/attendance/list，人员分批、日期窗口、offset/limit、hasMore 与 recordresult/recordResult；已有分页上限与限流退避。
- 当前实现限制单窗口最多七天、每批最多五十人。这是源码现状，不代表本轮核验了钉钉所有新旧 API 的最新平台限制；实施时须按选定 API 版本核对官方授权、限额、字段与更正语义。

未来 Web 只让用户填写应用凭据、人员范围、采集时间与计划。固定端点、token 注入、分页、响应数组路径属于适配器版本；不要求用户填写。授权测试需区分“应用凭据有效”与“有考勤/人员读取权限”。

JEV 用户登录 JWT 与钉钉平台 access_token 属于两个鉴权域：前者保护 JEV 管理接口，后者由 Python 调用钉钉；不得相互替代，不把平台 token 返回普通浏览器日志。

### 2.2 MQTT：先消息，再记录

接入和解析分两页：
- 订阅：Broker/TLS、凭据、Client ID、topic filter、协议版本、QoS、会话策略。
- 解析：限时采样 → 选择已实现的编码/解码器 → 明确单消息是一条记录还是数组 → 字段路径、事件时间、业务键与 topic 元数据。

原始字节不预设 JSON。未知二进制格式必须提供可验证协议描述/解码器；不成功解码就不能伪装成“发现字段成功”。MQTT packet ID 不作为永久业务去重键。预览采用独立客户端并明确限时、消息上限与会话策略，不能干扰生产订阅。

协议 QoS 不是目标数据库事务承诺。具体 Python 客户端的手动确认、重连会话及消息持久能力要先验证；不承诺端到端 exactly-once。QoS 0 等不可重放来源须明确丢失边界。若需要可靠入库，必须选择已验证的确认/持久接收策略；不得先确认再只存内存。

### 2.3 数据库：此分支才参考数据库同步工具

- 只读连接→表/视图或受控 SELECT→投影/过滤→全量或增量→类型预览。
- 唯一键、增量字段和分块键是不同概念，不混为一个“主键”。
- 增量轮询建议使用时间字段+唯一键复合游标，明确同时间值、迟到提交、修改旧时间值和删除的边界；重叠窗口只能缓解，不能保证捕获任意历史更新/删除。
- 分块读取不能自动等同一致性快照。需要严格快照时应明确事务隔离与来源负载；否则标识为尽力读取。
- CDC 是独立适配器/能力，含日志权限、位置与保留期，不把定时 SELECT 称为完整 CDC。
- MSSQL 2012 兼容性属于后续测试矩阵；不能以 2019 测通代替。不要照抄 DataX 的 JDBC 参数或其类型转换而损失 Python Decimal/时间精度。

## 三、来源优先的元数据：判别联合，而不是一张万能表单

以下名称是拟议内部契约，不是已存在的数据库表或 API。第一期可采用版本化配置文档与少量索引列，不要求为每一项建表。

| 对象 | 内容 | 约束 |
|---|---|---|
| adapter_definition | kind/id/version、config schema、UI schema、支持的获取/解析/恢复能力 | 绑定已安装且审核的 Python 实现；后端执行相同校验 |
| source_profile | 由 adapter 判别的专用设置、credential_ref、修订 | 钉钉应用、MQTT Broker、DB 连接各有结构；数据库字段不得成为所有来源必填 |
| acquisition | 业务接口及参数、订阅或采样规则、DB 读取规则 | 以类型限定配置，不允许 MQTT 配 SQL 水位等无效组合 |
| decoding | 编码、解析器版本、记录定位与样例结构 | DB 行不强制转成原始 JSON 再解析；固定 API 可内置且只读 |
| record_contract | 字段/类型/可空、身份键、事件时间、来源元信息、结构版本 | JSON 样例推断不等于可靠结构发现；缺失/空值/数组需确认 |
| sink_binding | 统一驱动引用、目标库/schema/表、映射、写入策略 | 与来源配置分离；目标固定为持久表不限制上游协议 |
| task_draft/release | 来源/解析/目标快照、执行策略、连接修订 | 保存与发布分开；发布不自动运行，运行绑定版本 |
| run/state | run、分区、来源专属位置、批次提交信息、错误与计数 | 游标/窗口/订阅状态保留原语义，不强转成单一数值水位 |

凭据存受保护凭据存储，任务只引用；发布快照不含明文秘密。凭据轮换独立审计，不修改历史快照中的可见密文来“假装不可变”；运行固定其使用的凭据修订及授权策略。

### 三个概念配置例子（说明结构，不可直接调用）

以下全部是拟议字段，secret:// 与连接名均为占位符。

~~~yaml
# 钉钉：用户不填 SQL、响应数组路径或取 token 的 HTTP 步骤
adapter: dingtalk.attendance@1
source: {application_ref: ding-office, credential_ref: 'secret://ding-office'}
acquisition: {kind: windowed_api, operation: attendance_records, people_scope: selected, window: previous_day}
decoding: {kind: builtin, contract: dingtalk.attendance.v1}
execution: {lifecycle: finite, invocation: schedule}
sink: {connection_ref: collection-db, table: DingDingAttendanceRecordTable, contract: preserve_existing}

# MQTT：Broker + topic 与 payload 格式是两层；与数据库来源无关
adapter: mqtt.subscription@1
source: {broker_ref: workshop, credential_ref: 'secret://workshop'}
acquisition: {kind: subscription, topics: ['factory/+/telemetry'], qos: 1}
decoding: {kind: json, records_path: '$', event_key: [deviceId, eventId]}
execution: {lifecycle: continuous, activation: explicit_start}
sink: {connection_ref: collection-db, table: DeviceTelemetry, write_mode: deduplicated_insert}

# 数据库：数据库分支独有表与复合水位
adapter: database.reader@1
source: {connection_ref: readonly-source}
acquisition: {kind: incremental_query, table: SourceRecords, cursor_fields: [modified_at, id], key_fields: [id]}
decoding: {kind: typed_rows}
execution: {lifecycle: finite, invocation: schedule}
sink: {connection_ref: collection-db, table: SourceRecordsCopy, write_mode: upsert}
~~~

这些示例不是完整配置。发布前还必须满足各适配器的必填校验，如钉钉人员清单/时区，MQTT 会话/确认/完整解码 schema，数据库时间精度/并发修改/水位重放策略。

## 四、Web 交互：相同管理壳，不同来源编辑器

一级采集服务内：**任务 / 来源配置 / 目标存储 / 执行记录**。来源配置按产品/协议分型，不以“数据库连接列表”为所有来源入口。

### 4.1 创建任务

先选择来源卡片，卡片标明“已实现/实验/未实现”；未实现只展示说明、不允许创建可运行任务。

| 来源 | 来源侧实际编辑顺序 | 有效验证反馈 |
|---|---|---|
| 钉钉 | 选择/新增应用→验证凭据和权限→人员与时间→脱敏记录预览 | 凭据、权限、接口、分页分别反馈；不展示数据库树 |
| MQTT | Broker 与 TLS→验证连接/订阅授权→topic 与会话→限时采样→解码 | 已连接不等于已订阅，已订阅但暂无消息不等于失败 |
| 数据库 | 只读连接→表/视图或查询→全量/增量规则→少量行预览 | 连接成功不等于表可读，表可读不等于增量无遗漏 |
| 工业协议 | 设备连接→只读点位→类型/字节序→采样与质量预览 | 连接、通信、解码、质量分开标识 |

**只有来源已能产出经过确认的记录结构后，才进入共用的目标表/映射编辑区。** 可以先存不完整草稿，但不能发布为可运行任务。映射预览并列显示“来源原始载荷（脱敏）/解析记录/目标行”，不只显示表字段列表。

### 4.2 共用部分

- 目标存储选择 SQLite/MSSQL/MySQL，使用统一驱动。初始化 JEV_SC 库/表需 DDL 预览、权限校验及明确确认；测试连接、预览、保存、发布均不建表。
- 标签在上、输入在下、密码可显示隐藏；紧凑布局，复杂参数折叠，固定协议细节不挤占主界面。
- 详情、预览、执行记录均有返回；只读异步结果带页面代次，迟到结果不能覆盖当前页。
- 草稿保存与发布分开。修改来源类型创建新草稿并清空不兼容字段，不自动继承旧水位。
- 钉钉/数据库有限任务显示“执行/计划/取消”；MQTT 显示“启动订阅/停止/重连状态”。不可把所有来源都显示为“立即执行一次”。
- API 触发是未来管理权限内的任务启动方式，只接收已发布任务白名单参数；不是任意 SQL、URL、topic 或凭据入口。

## 五、执行架构：统一到记录，不统一来源读取方式

~~~text
Web 管理、权限、草稿/发布、审计
       ↓ 按来源适配器校验、编译执行计划
钉钉 API 有限拉取 ─┐
数据库有限读取 ───┤
MQTT 长驻订阅 ────┼→ 来源解码/记录提取 → 记录契约校验 → 目标写入器 → JEV_SC 表
设备周期采样 ────┘                         ↓
                                   批次结果/恢复状态/指标
~~~

公共管理契约可含 validate、probe、bounded_preview、stop；discover_schema 仅在支持时提供。运行接口按有限读取、持续订阅、周期采样分型，不强迫所有来源提供 poll、分页或 ack。

“怎样运行”与“谁发起”分开：finite/continuous/sampling 是生命周期；手动、计划、受控 API 是启动方式。间隔轮询是读取策略或调度策略，不再和 subscription 混为同一个 trigger 枚举。持续任务的自动恢复必须显式启用，重启不能偷偷启动所有草稿。

记录信封建议包含 source_id、adapter_version、partition、source_position、event_time、ingested_at、record_key、schema_version、fields、quality。其中不可用项可为空；不为了统一而编造事件 ID 或水位。原始 payload 按必要性、敏感级别、大小和保留期管理，不默认无限保存全部内容。

### 5.1 持久化与恢复

- sqlite.db：配置、发布快照、执行审计与恢复状态。JEV_SC.db 或外部 JEV_SC：持久采集结果。cache.db：可重建缓存，不能作为已确认消息的唯一持久副本。
- 默认保留现有钉钉表契约；MSSQL 为 JEV_SC.dbo.DingDingAttendanceRecordTable，MySQL 无 dbo 层。新增通用任务使用明确批准的表，不覆写钉钉表。
- 复用 backend/src/jev_workspace/db_drivers.py；数据库来源与目标可用同一驱动基础，但权限、连接池和超时隔离。HTTP/MQTT/设备适配器不伪装成数据库驱动。
- 目标事务成功后才能推进持久进度；目标库与核心库不同，不宣称跨库原子事务。崩溃窗口靠可验证唯一键、幂等写入和重放恢复。
- MQTT 确认只有在目标提交或合格持久接收完成后才可推进；具体客户端若不支持所需保证，必须降低承诺或阻止启用该保证，不以 QoS 名字代替测试。
- 钉钉分页位置不一定是跨运行稳定游标；优先用已完成窗口/人员分片与重放去重恢复，不盲目从变化数据集的 offset 续跑。
- 每任务/分区受控并发、有限队列、背压、取消和退避。没有稳定键不得宣称幂等；消息被拒绝/隔离/丢弃必须计数并有显式策略。
- 外库失败不回退 SQLite。结构漂移先暂停或隔离并展示原因；删除、缩窄类型、清表不自动执行。

## 六、参考项目：分支借鉴，而不是照搬一个万能同步模型

以下为本轮实际读取的官方资料。引用只支持其对应概念，不代表 JEV 已拥有这些功能；未复制第三方代码。

| 参考 | 官方资料确认内容 | JEV 采用范围 | 不采用 |
|---|---|---|---|
| DataX | Framework + Reader/Writer；缓冲/流控；MySQLReader 的表/列/过滤、querySql、分块与类型映射 | 数据库/批量读取分支的读写分离、类型和分块设计 | Java/JDBC 运行时、直接复制参数体系、用离线模型解释所有订阅 |
| DataLink | Manager/Worker 与任务生命周期；TaskReader 的 poll/fetch/commit/rollback/close | 数据库同步的位点/生命周期参考，公共任务状态与管理执行分离 | Zookeeper 集群、Java 插件、强迫钉钉与 MQTT 采用其数据库映射模型 |
| Apache NiFi | FlowFile 分离属性与内容，Processor 处理，有限队列提供背压 | 原始载荷/来源属性/解析记录分层和受控缓冲 | 可视化 DAG 平台、全功能 ETL 引擎、脚本执行面 |
| OASIS MQTT 3.1.1 | 发布/订阅；payload 内容无关；协议消息服务质量 | 订阅与解码分开、明确消息确认边界 | 将协议 QoS 等同数据库端到端 exactly-once |

DataX 也支持非数据库来源，并不是“只支持数据库”；本方案有意限制本次借鉴范围，避免以其一种执行模型覆盖所有来源。NiFi 是本次 ETL/数据流分层参考，不是让 JEV 变成 NiFi。

官方来源：
- [DataX 架构介绍](https://github.com/alibaba/DataX/blob/master/introduction.md)
- [DataX MySQLReader](https://github.com/alibaba/DataX/blob/master/mysqlreader/doc/mysqlreader.md)
- [DataLink README](https://github.com/ucarGroup/DataLink/blob/master/README.md)
- [DataLink TaskReader](https://github.com/ucarGroup/DataLink/blob/master/dl-worker/dl-worker-api/src/main/java/com/ucar/datalink/worker/api/task/TaskReader.java)
- [Apache NiFi Overview](https://nifi.apache.org/nifi-docs/overview.html)
- [OASIS MQTT 3.1.1 标准](https://docs.oasis-open.org/mqtt/mqtt/v3.1.1/os/mqtt-v3.1.1-os.html)

参考项目的集群规模、性能宣传与历史版本不作为 JEV 选型结论。钉钉本轮依据本地实现核对，尚未完成当前平台接口文档的有效读取，故不宣称新接口兼容性已验收。

## 七、安全与迁移

- 沿用用户名密码/JWT，不改短 token，不改变 OCR/集成服务鉴权边界。
- 来源维护、凭据使用、任务发布、执行、目标 DDL 分权；Cookie 写操作继续 CSRF 校验。接口响应与预览默认脱敏，日志不写平台 token、数据库口令或个人完整记录。
- 来源地址按管理员明确批准的主机/域名与端口限制；允许合法内网采集但拦截未授权访问、重定向绕过与 DNS 重解析绕过。TLS 校验默认开启。
- 不允许运行任意 Python、eval、Shell 或随意上传插件；二进制解码与特殊签名由审核适配器提供。
- 原采集配置迁移前备份、预览、确认；保留旧表键、时间语义和 NX 查询兼容。不得静默改现有凭据或目标连接。
- 回滚是程序+匹配的核心配置/身份/采集数据快照，不让旧程序打开新结构。

## 八、后续目标与验收：先证明非数据库模型成立

以下全部为待授权实施，不因文档落地而标记完成。

| 阶段 | 产物 | 必须通过的验收 |
|---|---|---|
| P0 来源契约/交互验证 | 钉钉、MQTT、数据库三张来源契约卡；分型表单与执行接口设计；无业务写入的样例验证 | 钉钉无需 DB/SQL 配置；MQTT JSON 与未知二进制样例区分处理；DB 才有表树；不支持能力不能发布 |
| P1 钉钉 Web 首个闭环 | 应用与权限校验、人员/时间、预览、目标库初始化、草稿/发布、手动/定时及执行记录；安全迁移旧配置 | token 过期/权限不足/分页/限流/重复/更正/目标故障；旧 NX 表契约不变；SQLite/MSSQL/MySQL 写入与回滚 |
| P2 第二种生命周期 | MQTT 受控实验适配器与分型 UI，先用测试 Broker；首期仅承诺经实现的 JSON 解码 | 持续订阅不是定时 HTTP；TLS/订阅拒绝、无消息、断线、背压、受控停止、确认/事务崩溃窗口；未知二进制明确不支持 |
| P3 数据库来源 | 只读全量/增量，复合水位、分块、明确并发边界；参考 DataX/DataLink | MSSQL 2012/2019 与 MySQL 分别验证；同时间水位、重复、更新/删除边界、schema 漂移；不能拿轮询冒充 CDC |
| P4 按真实需求扩展 | 通用 HTTP 的已审计认证/解析策略、设备采样，CDC 另立评估 | 真实来源契约与测试数据齐备才启用；不一次承诺所有协议、格式或复杂转换 |

P2 先于继续扩充数据库分支，目的在于用长驻订阅证明来源模型没有再次退回表同步向导；仍需用户授权后实施，不提前开放未验证的消息能力。

每阶段共用验收：入口/返回/快速切页、凭据权限、草稿发布隔离、停止重启、幂等边界、错误可见、历史数据保全与回滚。真实钉钉→JEV_SC→NX 读取单独验收，不能用自动测试或模拟 Broker 代替真实业务验收。

## 九、本轮变更与验证边界

- 此文档整体重写，不保留上一版数据库导向通用创建流程作为有效方案。
- 同步仓库约束与用户偏好，强调来源类型/鉴权/格式/生命周期优先，防止下一轮继续套用集成向导。
- 不修改采集业务代码、GUI、运行库、配置或发布包，不打包/发布，不触发真实钉钉、数据库同步、MQTT 或设备采集。
- 文档核对与文件指纹只能证明本轮修改范围，不能当作新采集架构已实现或已回归。


## 后续授权与实施状态（2026-12-01）
用户随后已确认R2并授权持续实施。上文“本轮不改代码/待授权”描述的是方案评估轮次，不是当前实施禁令。实施进展、测试证据与未闭合门禁以 JEV-COLLECTION-IMPLEMENTATION-20261201.md 为准；历史数据迁移仍需备份、预览与操作者明确确认。
