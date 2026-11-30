# NX → JEV 的 MSSQL 存储过程封装评估

> 最新决策（2026-11-30）：用户暂时放弃存储过程调用JEV方案；不启用OLE/CLR、不创建存储过程、不改JU_VER、不替换NX外部接口。下文仅保留历史可行性分析。短Token同样暂缓，v0.3.6保持当前JWT实现。

日期：2026-11-30。性质：可行性评估，未部署存储过程、未启用 SQL Server 扩展能力、未执行真实业务投递。

## 2026-11-30 用户澄清后的当前结论（优先于下文原评估）

用户明确：存储过程必须替代 NX 外部接口，直接发起现有 JEV HTTP 请求；请求表/队列不能代替这一要求。此前“优先队列”的建议不作为本次实施方案。

### A. 短令牌不再限定JWT

建议用户名/密码登录后签发 **32字符的opaque随机访问令牌**，由24随机字节做无填充Base64URL编码，192位随机熵。不是截取JWT、不是密码MD5，也不复用csrf_token。保持 `/v1/auth/login`、`access_token` 响应字段和 `Authorization: Bearer` 调用方式。

服务端保存令牌哈希及账户、范围、过期时间、撤销信息，客户端不再携带这些声明。登录限流、到期拒绝、退出/密码重置撤销、网关角色隔离、Cookie CSRF继续保留。服务端状态存储应依附本机认证域，不能因业务数据库切换导致登录失效或绕过；跨进程、重启和恢复后的撤销一致性列入实施测试。旧JWT过渡期的接受期限需明确，不能默认永久并存。

官方案例：Django REST framework TokenAuthentication 为随机令牌，官方模型的 `secrets.token_hex(20)` 生成40字符；认证文档明确允许将Header关键字改为Bearer。此为随机令牌路线的案例，不照搬其默认令牌生命周期。OWASP建议CSPRNG、高熵、服务端保存单向校验值及HTTPS；本方案采用192位随机值。

### B. JU_VER共享缓存

用户确认JU_VER是NX公共表，可无参数提数，最差每模板一条无条件表间公式即可读取。按用户提供的平台能力，本轮不再把“能否共享Token”列为前置疑问；未自行连接NX库检查表结构，也不改JU_VER。

建议按固定行/实例绑定保存Token、ExpiresAt、UpdatedAt；同一JEV实例/账号仅一个刷新者，原子更新Token和到期时间。若JU_VER不止一行，无参数提数仍需确认结果唯一，不能随机取行。保留VARCHAR(128)等扩展空间，不将数据库字段严格锁死为32字符。共享表可读不等于秘密可公开，原始Token是可用凭据，不应让无关普通用户、页面或日志读取；不得在公共表存管理员密码。最好后续限制为集成专用账号/权限范围；当前实现集成接口需要管理员范围，网关专用账号不能替代。

### C. 存储过程能否直接调用JEV

**技术上能。** Windows SQL Server可通过 `sp_OACreate` 创建 `MSXML2.ServerXMLHTTP.6.0`，用 `sp_OAMethod` 调用 `open`、`setRequestHeader`、`send`，设置Bearer和Content-Type，并读取HTTP状态和responseText。2012/2019公共实现可走此路径，不依赖SQL2025的REST过程，也不要求2016引入的JSON内建函数。

直接流程：NX传参数 → 受限存储过程 → HTTP POST `/v1/nx/integration/external-executions` → 现有JEV `trigger_task` → 现有金蝶逻辑。Body仅 `task_id`、`record_id`，或使用当前接口允许的Query方式，不能两种混用。程序源码已核对，未执行真实投递。

存储过程的对外接口草案（未创建）：

```sql
EXEC dbo.JEV_ExecuteIntegration
    @TaskId = N'<现有任务ID>',
    @RecordId = N'<当前记录ID>';
-- 内部读取唯一绑定Token、固定JEV地址；返回http_status及response_json。
```

由NX先登录和缓存令牌，过程读取共享令牌后发HTTP，可避免在SQL2012里解析登录JSON。业务请求构造仍须正确JSON转义/UTF-8编码（或正确URL编码），不能直接拼接未验证的输入。若NX需要标量结果列而不能读取JSON，需另行验证解析/映射；这不否定过程触发能力，但不能宣称端到端结果回写已完成。

条件与限制：
- SQL主机有MSXML6组件、允许OLE且具备执行权限；SQL服务账户能访问JEV。若不同机器，127.0.0.1指向SQL所在机器，必须改为JEV可达地址。
- 不给NX账号sysadmin或任意COM调用权限；仅开放固定URL/操作的封装过程，受控模块授权需要单独验证。不能允许任意URL、Header或SQL由模板传入。
- OLE进入SQL进程有资源和稳定性风险；必须设置超时、检查每个HRESULT、清理COM对象。禁止关闭TLS证书验证作为常规方案。
- NX业务事务提交后再调用；不能从触发器/未提交事务内等JEV回读同一记录，避免锁等待与不一致。
- SQL调用同步只表示等待JEV HTTP响应；JEV现有200/202/409语义原样保留，202不等于金蝶成功。超时或结果未知不自动重投。
- 如果不允许OLE且不接受CLR等出站组件，这台SQL2012/2019实例就不能用本方案直接发HTTP，应作废“存储过程替代外部接口”，而不是悄悄切成队列。

### D. 本机只读核查结果与下一验证门槛

2026-11-30通过Windows集成认证只读查询本机SQL实例：版本15.0.2000.5（SQL2019）、Enterprise Edition；`Ole Automation Procedures=0`，`clr enabled=0`，`clr strict security=1`。未改配置、未授权、未创建过程、未调用COM或业务接口。

因此：资料层面“能直接触发”已确认；本机当前默认状态“直接运行即成功”没有确认，且OLE目前关闭。实际验证应先在明确批准的隔离实例/窗口启用受控能力，再验证健康GET、无效Bearer401、有效Bearer只读响应、受控合成执行参数透传，最后由用户做真实金蝶投递。SQL2012须独立实际引擎验收，不能用SQL2019兼容级别替代。

### 本轮新增官方依据

- Django REST framework认证文档：https://www.django-rest-framework.org/api-guide/authentication/
- Django REST framework官方模型：https://github.com/encode/django-rest-framework/blob/master/rest_framework/authtoken/models.py
- OWASP会话管理：https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html
- Microsoft sp_OACreate：https://learn.microsoft.com/en-us/sql/relational-databases/system-stored-procedures/sp-oacreate-transact-sql?view=sql-server-ver17
- Microsoft sp_OAMethod：https://learn.microsoft.com/en-us/sql/relational-databases/system-stored-procedures/sp-oamethod-transact-sql?view=sql-server-ver17
- Microsoft ServerXMLHTTP接口：https://learn.microsoft.com/en-us/previous-versions/windows/desktop/ms762278(v=vs.85)
- Microsoft ServerXMLHTTP直接调用示例：https://learn.microsoft.com/en-us/previous-versions/windows/desktop/ms766431(v=vs.85)

以下为前轮评估保留记录，其中关于NX共享能力尚待确认和队列优先的建议已被本节替代。

---

## 原评估结论（历史）

可行，但要区分“每个模板只调用一个存储过程”和“存储过程同步发 HTTP 并等待金蝶完成”两种诉求。

- 推荐先减少重复配置：若 NX 支持公共动作/子流程及共享参数，将 JEV 登录和调用封装一次，模板仅传 task_id、record_id 或查询条件。NX 是否支持跨模板复用及共享 Token 尚需实机确认，不能由支持 Header 推断。
- 若确定以 MSSQL 存储过程作为统一入口，推荐“SQL 薄入口 + 请求/结果表 + 现有 JEV Python 核心消费”。兼容 SQL Server 2012/2019，不让数据库引擎承担 HTTP、TLS、JSON 解析或金蝶业务逻辑，也不维护第二套 C# 业务服务。
- 若要求调用结束立即返回金蝶结果，可以用受控 OLE 或 SQL CLR 同步封装，但依赖服务器扩展、权限和网络，故障/事务阻塞风险更大，不作为默认交付路线。
- 无论哪条路线，都不需要每个模板永久保存一组 JWT，更不需要每次业务请求都重新登录。JWT 是可在有效期内复用的访问令牌；刷新、并发和撤销由公共调用层负责。

## 1. 为什么不是直接写一个纯 T-SQL HTTP 函数

根据 Microsoft 官方文档（2026-11-30 查阅）：

| 能力 | MSSQL 2012 | MSSQL 2019 | 设计影响 |
|---|---|---|---|
| 普通存储过程、表、事务、锁 | 可用 | 可用 | 可承载参数校验、入队、结果查询 |
| 内建 JSON 功能 | 不具备 2016 引入的 JSON 功能 | 具备；OPENJSON 需相应兼容级别 | 面向 2012 的公共脚本不依赖 JSON_VALUE / OPENJSON / FOR JSON |
| sys.sp_invoke_external_rest_endpoint | 不可作为该版本内建方案 | 不可作为该版本内建方案 | 微软该过程当前适用范围列出 SQL Server 2025 和相关云服务，不覆盖 2012/2019 |
| OLE Automation | Windows 上需显式启用和权限核验 | 同样需要 | 新实例默认关闭，不能由模板安装脚本偷偷开启 |
| SQL CLR 外部访问 | 需 CLR 与程序集部署 | 2017 起默认 strict security 引入额外签名/信任要求 | 增加 CLR 程序集与 DBA 维护，不符合优先保持 Python 核心的方向 |

“支持 SQL Server 2012”不表示 JEV 数据库驱动必须退化到 2012 年的客户端。数据库客户端、Windows、TLS、证书和 SQL Server 补丁应按实际环境验证；生产加密连接不可用忽略证书的方式假装兼容。

## 2. 方案比较

| 方案 | 模板改造量 | 同步结果 | 2012/2019 公共实现 | 建议 |
|---|---|---|---|---|
| NX 公共接口动作/子流程 | 模板传业务键 | 可保持现有行为 | 不依赖数据库新功能 | 若 NX 支持，优先；本轮未核实该能力 |
| T-SQL + OLE HTTP | 模板调用过程 | 可以，但等待网络/业务完成 | 可设计，需 Windows COM/TLS/DBA 验证 | 仅限必须同步且明确接受风险 |
| SQL CLR HTTP | 模板调用过程 | 可以 | 需适配 CLR 安全和程序集部署 | 技术可行，但增加程序集维护，不推荐首选 |
| SQL 请求/结果表 + JEV Python 消费 | 模板调用过程 | 异步受理、再查结果 | 最容易保持 2012 公共 SQL 子集 | 推荐的存储过程封装路线 |

OLE 同步方案还必须补齐：固定目标 URL 白名单、超时、所有路径销毁 COM 对象、HTTP 状态处理、JSON 转义、2012 的可靠 JSON 解析、密钥权限与审计、响应长度、事务外调用、并发限流。不能用字符串截取 access_token 或把报文拼接当成完整解析器。不得启用 xp_cmdshell、关闭 CLR strict security 或设 TRUSTWORTHY ON 作为默认安装步骤。

## 3. 推荐的数据库入口设计（未实施）

示意接口如下；这些名字仅是评估草案，不是当前已存在的过程：

```sql
-- 提交一次业务请求，返回 request_id 和 accepted 等标量列。
EXEC jev.SubmitRequest
    @action = N'execute',
    @task_id = N'<JEV task id>',
    @record_id = N'<NX record id>',
    @client_request_id = N'<调用方稳定的请求标识>';

-- 读取已受理请求的处理状态；不要等同于金蝶实时状态。
EXEC jev.GetRequest @request_id = N'<返回的 request id>';
```

查询金蝶实时状态可使用相同入口的受限 action=target_query，参数严格选用 task_id+target_id 或 task_id+target_number；任务历史则用 history_query 和 task_id+record_id。过程绝不接受任意 URL、HTTP Header、SQL 或脚本。

模板之间唯一变化应是 task_id 和当前记录身份。不需要按供应商、计量单位、仓库等各复制一份登录和 HTTP 过程。task_id 对应关系可放在 NX 模板配置或受权限保护的绑定表，而不是硬编码在多份过程内。

建议共享桥接表结构与授权要点：

- Request：请求 ID、调用方、受限 action、task_id、record_id/target_id/target_number、参数指纹、状态、租约、attempt、command_id、创建/更新时间。
- Result：明确的业务列，例如 delivery_status、kingdee_fid、kingdee_document_status、kingdee_query_status、error_code/error_message，以及原始 response_json NVARCHAR(MAX)。2012 直接读标量，不在 SQL 中解析 JSON。
- NX 数据库账号只拥有允许过程的 EXECUTE 权限，不拥有业务队列表的任意 UPDATE、身份表读取或 DDL 权限。
- JEV 消费账号只拥有特定队列表/过程权限。任务与调用方白名单必须明确，不允许“能写表即能投递任意任务”。
- 桥接数据属于集成模块专用配置/工作队列，不能塞进 JEV_SC 考勤表，也不能修改冻结的考勤需求。
- 采用数据库可信连接或专用最小权限账户，这是另一种显式授权的调用入口，不是匿名绕过 JWT。需要单独设计和验收传输权限，默认关闭。

### 事务与失败语义

1. NX 若需要“数据提交才触发”，可以在业务事务内原子写入请求；过程不发网络请求，不在事务内等待 JEV。
2. JEV 只有在业务事务提交后才消费可见请求。短事务认领租约，提交后再执行业务；不持有 SQL 行锁等待金蝶。
3. client_request_id 和调用方组成唯一键；相同键和参数重放返回同一请求，不同参数必须冲突。不能用时间戳制造每次都不同的重试请求。
4. 状态区分 accepted、processing、completed、failed、unknown_manual_review；unknown 不自动重投。超时/租约过期先查询已保存的 command_id，必要时进入人工核对。
5. 金蝶状态读取与投递历史分开，不能把 submitted/accepted 当成金蝶实时已审核，也不能据此永久锁 NX 表单。
6. NX 读取结果需轮询或公共查询动作。不能以数据库 WAITFOR 长时间占用调用连接伪装同步。
7. 重试仅针对确认未发生副作用的失败。网络超时、502 或进程中断不能直接重发执行请求。

这是至少一次投递条件下的可核对协议，不宣称跨 SQL/JEV/金蝶实现分布式 exactly-once。

## 4. 如果保留 HTTP，登录应如何复用

公共调用层保存：JEV base URL、用户名、受保护的密码、access_token、expires_at。模板不保存密码和 JWT 副本。

- 第一次调用/Token 即将到期时登录一次；同一账号和同一 JEV 实例共享缓存。
- 有效期内重用 Bearer；提前少量时间刷新，防止时钟/网络边界到期。
- 并发刷新用单一刷新者或锁，避免几十模板同时登录触发限流。
- 仅明确的认证 401 可重新登录并有限重试；403 是权限问题，429 应退避，连接超时不得重投。
- 不能把 GUI 的管理员密码当默认嵌入模板的长期秘密。目前 JEV 集成调用需要管理员范围，未提供独立 integration-only 账户；正式桥接应先设计最小权限服务账户/任务范围，不复用仅限网关的账户。
- 传入 SQL 的 Token 字段若不得不用，至少应预留充分长度（如 NVARCHAR(4096)），不能按 csrf_token 的32字符建字段。更佳是不让 Token 经过模板和业务表。
- API 的 GET 状态查询参数仍为 Query，POST 执行参数仍为 JSON；存储过程封装不能改变 JEV 的业务接口契约。

## 5. 落地前验收门槛

- 确认 NX 是否已有可复用公共动作、异步受理和结果刷新方式；先解决接口重复配置，不先引入数据库扩展。
- MSSQL 2012 与 2019 分别进行真实引擎验收，不用2019兼容级别110冒充真实2012环境。
- 参数长度、Unicode、引号、超大 RecordID（字符串）、并发、重复请求、权限越界、服务重启、断网、过期/撤销、目标失败和结果未知全部覆盖。
- 不修改 NX 原始业务数据，不自动 Save/Submit/Audit，先隔离合成任务通过，再由用户进行真实业务闭环。
- 先验收接口授权边界与备份/回滚，再部署 SQL 对象；仅本评估不代表同意启用 OLE、CLR 或创建工作队列。

## 6. 官方依据

以下为本轮实际读取的 Microsoft 官方页面，不采用博客脚本作为部署依据：

1. Microsoft Learn — sys.sp_invoke_external_rest_endpoint (Transact-SQL)：
   https://learn.microsoft.com/en-us/sql/relational-databases/system-stored-procedures/sp-invoke-external-rest-endpoint-transact-sql?view=sql-server-ver17
2. Microsoft Learn — JSON data in SQL Server：
   https://learn.microsoft.com/en-us/sql/relational-databases/json/json-data-sql-server?view=sql-server-ver17
3. Microsoft Learn — Server configuration: Ole Automation Procedures：
   https://learn.microsoft.com/en-us/sql/database-engine/configure-windows/ole-automation-procedures-server-configuration-option?view=sql-server-ver17
4. Microsoft Learn — Server configuration: clr strict security：
   https://learn.microsoft.com/en-us/sql/database-engine/configure-windows/clr-strict-security?view=sql-server-ver17

页面核对日期不等于这两种 SQL Server 版本已现场验收。本轮未启用任何相关扩展、未在业务库执行本文示意过程。
