# JEV工作台正式后端（生产交付推进中）

## 边界和当前验收口径

这是独立 Web 项目，不是 Tk 页面搬迁。业务对象、来源只读计划、表达式、安全触发和金蝶动作链已经迁入 `src/jev_workspace/core`；运行、测试和打包不读取相邻旧工程，不创建 GUI，也不自动种入演示任务。

本目录提供同源管理API和NX业务API。前端由另一任务维护。**接口回归通过不代表GUI齐平、NX真实保存触发或金蝶Save→Submit生产验收通过**。完整可视化、差异对比/回执/计划、设置维护、真实数据闭环和发布守护仍需逐项验收。

## 本机启动（只运行一个进程）

在PowerShell运行：

```powershell
& 'E:\jev狗头军师\Jev-workspace\backend\start-local.ps1'
```

- 地址：`http://127.0.0.1:8766/`；脚本固定使用 `development` 配置和本机回环监听，仍要求用户名/密码登录，不开放局域网端口。
- 生产配置使用 `jev.env.production.example`，必须保持 `JEV_DEPLOYMENT_PROFILE=production`；开发与生产均无免登录旁路；开发模板为 `jev.env.development.example`，不得作为生产介质。
- 正式前端直接以同源ES模块提供，不需要为了启动而安装Vite。
- 本地隔离运行目录：`E:\jev狗头军师\Jev-workspace\backend\.runtime`。
- 初次启动生成主机配置、核心库、缓存库、独立采集记录库与`.auth`。通过GUI或本机`auth-reset`设置初始密码；没有默认共享密码。秘密不从HTTP返回、不写入日志。
- 该目录的同一服务持有进程锁。重复启动会拒绝，不杀死或复用未知进程；退出等待已接受采集结束后关闭数据库。
- 启动脚本前台持有唯一服务；不要同时反复执行，也不要把此开发脚本误称为已经安装的Windows守护服务。

独立部署时只需安装本后端包，运行 `jev-workspace --root <部署目录> --host 0.0.0.0 --port 8766`。部署目录同级维护env与SQLite，前端默认位于 `<部署目录>/frontend`，也可在启动前指定 `JEV_FRONTEND_DIR`。进程应为单worker，禁止reload和多worker；JWT及撤销记录跨重启验证；过期或重置后重新登录。服务端不信任转发头，不启用CORS。

**Windows守护必须使用与原GUI凭据相同的Windows账户**，DPAPI密文不能默认由LocalSystem/其他账户直接解密。正式上线须配置防火墙白名单、HTTPS/反向代理及对应cookie安全设置；直接HTTP局域网启动不是完整安全验收。

## 发布包交互式服务管理（Windows）

在发布包根目录双击 `Jev.Launcher.exe`。它是唯一面向用户的启动入口，加载本地打包的 Electron 界面（`resources` 及相邻依赖），提供启动、停止、重启、状态、工作台、系统设置、数据管理、日志和托盘能力。`Runtime\jev-runtime.exe` 是由主程序无黑框调用的内部Python服务组件，不是用户入口。新包不发布VBS或用户服务CMD/PowerShell入口；仅保留管理员ACL工具 `Set-JevProductionAcl.ps1`。

- 服务后台启动，不弹出第二个服务窗口；重复打开根启动器只恢复已有控制台窗口，不创建第二个GUI或重复启动服务。关闭控制台不会默认停止后台服务。
- 启动先检查部署锁和端口；端口被其他程序占用时拒绝启动，不更换端口、不杀占用程序。
- 使用部署目录、PID、进程创建时间、实际EXE路径共同核验实例，防止PID过期/复用造成误操作。状态文件 `.jev-service.json` 只含本机进程信息，不含口令、API密钥或令牌。
- 停止优先通过同一Windows账户可访问的本机命名事件请求Uvicorn正常退出，等待已接受请求/采集和SQLite连接关闭；跨发布目录也可按端口发现并控制已核验的JEV实例。不提供远程HTTP关机接口，不按进程名批量结束。菜单中的强制结束必须明确确认PID，并再次核验创建时间和EXE路径。
- 停止超过三十秒仍未退出时明确提示等待，不强杀、不启动替代实例。重启必须等旧进程完全退出才启动新进程。
- 日志写入 `.logs/service.log`，达到 10 MiB 后自动轮转并最多保留 5 个备份。修改 `jev.env` 后选择重启即可应用；重启后需要重新登录/获取NX短期令牌。
- 旧版服务未生成受管状态时，脚本会识别仍持有部署锁并提示未纳管，不会误报已停止，也不会双开。新包管理旧包时按端口发现后仍会核验PID、创建时间、EXE路径和状态文件。升级程序时应先正常停止旧版服务。
- 这是便携包的本机进程管理入口，**不等于已经安装Windows系统服务、开机自启或崩溃自动拉起**。这些策略需部署时另行配置；DPAPI仍要求使用原凭据所属Windows账户。

生产目录落位后，管理员必须运行 `Set-JevProductionAcl.ps1 -Root <发布目录> -ServiceAccount <实际服务账号>`。脚本会停止继承上级目录的宽泛写权限，并仅保留 Administrators、SYSTEM 和指定服务账号的写权限；`-AuditOnly` 可复核 EXE、env 和两个 SQLite 文件。脚本不会自动猜测服务账号，也不会对缺少发布标识文件或磁盘根目录执行修改。

维护自动化如确需绕过桌面主程序，可调用内部组件：`Runtime\jev-runtime.exe --control start|stop|restart|status`，加 `--control-json` 返回不含秘密的结构化状态。该路径仅用于维护、测试和未来无桌面部署，不作为Windows用户启动入口。

## 为什么保留 `Runtime\_internal`

当前发布物是包含Python运行时的目录式EXE包，不是依赖外部Python的纯静态网页。`Runtime\_internal` 存放Python动态库、SQLite/MSSQL驱动、OCR模型与ONNX运行库、OpenCV/NumPy图像计算等依赖；`GUI` 存放.NET桌面运行时和主程序托管程序集。两者都属于运行依赖，不能删除或单独移动。独立依赖目录允许版本仓对未变化文件做硬链接去重，避免单文件打包在每个候选中重复占用空间。

打包显式排除Tkinter、CustomTkinter、PyQt/PySide及旧桌面入口，并检查实际归档和文件；审计结果写入包内 `RUNTIME-CONTENTS.json`。配置、业务数据库和前端入口不放在 `Runtime\_internal`：`jev.env`、`sqlite.db`、`cache.db`、`frontend` 均位于安装根目录；本机管理状态/日志也保存在安装根目录的隐藏文件/目录。目录名 `_internal` 表示运行依赖隔离，不表示GUI残留。

## 导入既有真实任务（必须显式选择，禁止覆盖）

先停本工作台服务，再从明确选定的既有数据库执行只读 SQLite backup，不使用文件粗拷贝或覆盖现有库：

```powershell
$env:PYTHONPATH = 'E:\jev狗头军师\Jev-workspace\backend\src'
& '.\.venv\Scripts\python.exe' -m jev_workspace --root 'E:\jev狗头军师\Jev-workspace\backend\.runtime' --import-database 'D:\backup\selected-jev-snapshot.sqlite.db'
```

目标库必须尚不存在；否则拒绝。要换测试快照，先停止服务并人工另存整个旧运行目录，不提供一键覆盖。原库只读，导入前后做完整性检查。任务保留原模型/版本/状态，调拨盘点仍按挂起规则过滤。导入不会复制GUI的环境凭据；调用方必须改用用户名/密码登录并携带Bearer JWT；身份文件不随通用包分发。每次启动工作台强制任务绑定写入策略，不允许绕过归档/kdStatus保护。

## 管理鉴权

### 用户名/密码与 JWT（2026-11-30 架构迁移）

首次安装通过 GUI「账户与部署」设置用户名和密码。默认用户名为 `admin`，没有共享默认密码。修改或忘记密码使用本机重置操作；密码不可查询原文。新密码为12～256字符，确认后旧 JWT 立即失效。主机身份保存于运行根目录 `.auth/identity.json`：Argon2密码哈希、签名密钥、撤销记录；Windows密钥由当前账户DPAPI保护。不要提交、公开分发或跨机器直接复制该目录。

`POST /v1/auth/login`，JSON `{"username":"admin","password":"自己的密码"}`，取得 `access_token`、`token_type=bearer`、`expires_in`。随后模块请求统一携带 `Authorization: Bearer <access_token>`。默认有效期28800秒（8小时），可由GUI调整 `JEV_JWT_TTL_SECONDS`（300～86400）；到期重新登录，不提供refresh token。`/v1/workspace/login`是相同实现的别名，也必须填写用户名。

旧 API-Key 换 Token、URL `access_token`、开发免登录均废除；旧 `/v1/auth/tokens` 仅返回410迁移说明。已有旧管理员哈希/口令首次启动迁入本机身份文件，旧主机配置项退出；升级前必须完整备份旧数据与配置，不用旧运行时直接打开已迁移目录。

Web令牌只留在内存；HttpOnly、SameSite=Strict的 `jev_jwt` Cookie用于同源刷新恢复。Cookie认证的写操作仍要求 `X-JEV-CSRF`，Bearer请求无需重复Cookie鉴权；跨站Origin仍拒绝。生产跨主机访问必须通过HTTPS，并开启Secure Cookie。不得把密码/JWT写入localStorage、URL或日志。

| 方法与路径 | 请求 | 返回 |
|---|---|---|
| GET `/v1/workspace/status` | 无 | 最小服务健康信息；不泄露凭据 |
| GET `/v1/workspace/session` | 同源Cookie或Bearer | 登录状态及当前JWT/CSRF；未配置账户提示首次设置 |
| POST `/v1/auth/login` | JSON `{username,password}` | JWT与到期时长；管理员设置HttpOnly Cookie |
| POST `/v1/auth/logout` | Bearer，或Cookie + CSRF | 持久撤销当前JWT并清Cookie |

网关应用使用 `gateway:<应用ID>` 用户名与独立应用密码登录。获得的JWT仅用于已授权网关分组，仍受IP规则和限流约束，不能访问管理、OCR、集成接口。旧应用需先设置密码；不再签发静态应用凭据。网关“非私有”API也要求JWT，私有标志用于附加分组授权。

## OCR真实契约

### GET `/v1/ocr/status`

返回 `status:idle|ready`、`engine`、`model_status:lazy_load|warmed_up`、`persist_uploads:false`。idle不是故障，表示尚未加载模型；ready也不是证件真实性担保。

### GET `/v1/ocr/templates`

返回固定的 `身份证识别模板` 和 `银行卡卡号识别模板`。模板由原有识别逻辑预置，初始置信度基线为90%以上；样本不会创建模板。

### POST `/v1/ocr/recognitions`

调用流程固定为：

1. `POST /v1/auth/login`，提交用户名/密码取得JWT，后续均携带Bearer请求头；
2. `GET /v1/ocr/status`，确认服务状态；
3. `GET /v1/ocr/templates`，取得 `template_id`；
4. 使用 **multipart/form-data** 调用识别接口。

除新增的模板选择字段外，仍保持原GUI输入与输出契约：

| 字段 | 类型/默认 | 说明 |
|---|---|---|
| template_id | 文本，必填 | 选择已维护的身份证或银行卡模板；不是样本上传入口 |
| image | 文件，必填 | 图片，复用原图像字节/像素/格式限制 |
| requested_side | auto（默认）/front/back | 自动/正面/反面 |
| reveal_sensitive | 布尔，默认false | 调用方显式选择是否展示完整敏感值 |

浏览器传 `FormData` 时**不要手写Content-Type**，由浏览器附加boundary。管理面使用JWT；同源Cookie写操作额外校验CSRF。NX/Apifox统一使用 `Authorization: Bearer <JWT>`，不接受Query Token。

样本上传仅允许在模板管理端对已有模板执行，用于补充位置捕捉和校正参数，不改变基础OCR模型，也不通过识别接口训练或创建模板。

响应直接使用原 `RecognitionResponse`，无假识别结果：

```text
request_id, status, side, authenticity, review_required,
sensitive_data_revealed,
fields: {字段名: {value, confidence, valid, warnings}},
image_quality: {score,width,height,warnings},
raw_ocr_lines: [], warnings, processing,
completion: {required_fields,missing_fields,complete,eligible_for_nx}
```

成功响应只表示本次识别执行完毕；必须同时呈现review_required/warnings/completion，不能只凭HTTP成功宣称可写入NX。图片和识别结果不持久化；后端不提供伪造的历史识别记录。识别异常可能为415/422/429/503，并含 `error/detail/message/details`。

## 考勤管理契约（2026-11-30 冻结）

考勤负责钉钉应用参数、人员/记录采集任务、定时调度和持久入库。默认独立 `JEV_SC.db` 保存记录，`cache.db`只保留人员及兼容缓存。GUI可初始化并切换到 SQL Server `JEV_SC.dbo.DingDingAttendanceRecordTable` 或 MySQL `JEV_SC.DingDingAttendanceRecordTable`。目标写入失败则任务失败，不回退其他库。NX直接读表清洗；JEV不投递NX、不提供外部考勤接口或业务导入导出。以下是管理员JWT保护的内部管理接口；Cookie写请求仍校验CSRF。查询不会隐式采集。

| 方法与路径 | 请求字段 | 返回 |
|---|---|---|
| GET `/v1/attendance/overview`、`/collection-status` | 无 | status/last_sync/pending_count/stats/scheduler/latest_jobs |
| GET `/v1/attendance/logs` | limit=100(1..500) | 核心库采集任务与管理日志 |
| GET `/v1/attendance/people` | query: limit=100(1..500), cursor?, include_inactive=false, updated_since? | `{items,next_cursor}` |
| GET `/v1/attendance/records` | query: work_date_from?,work_date_to?(YYYY-MM-DD),ding_userid?,limit=100(1..500),cursor? | `{items,next_cursor}` |
| POST `/v1/attendance/sync/people` | 无body | **HTTP 202** + job |
| POST `/v1/attendance/sync/records` | JSON见下文 | **HTTP 202** + job |
| GET `/v1/attendance/jobs/{job_id}` | 路径job_id | job；不存在返回404 |

采集记录body：

```json
{"work_date_from":"2026-11-01","work_date_to":"2026-11-03","ding_userids":["真实钉钉userid"]}
```

`ding_userids`可省略，省略时按已缓存的有效人员采集；人员缓存为空会明确失败。时间起止必须正向，单次不超过31天，内部仍按旧服务窗口分批。不能用RecordID或NX工号冒充ding_userid。

job准确字段：

```text
job_id, kind:people|records,
status:queued|running|completed|failed,
params:对象, result:对象,
error_code, error_message,
created_at, updated_at, finished_at
```

前端必须轮询GET job，直到completed/failed才通知终态。failed展示error_message，不能只展示不存在的error字段。result仅展示collected/cached/skipped采集摘要，不含NX投递结果。stats为people/records/jobs本地计数，pending_count仅是两种采集最新任务的活动概览，不是总队列长度。

## 集成管理路由（原IntegrationConfig）

| 方法与路径 | 语义 |
|---|---|
| GET `/v1/integration/tasks` | `{items,total}`，排除业务挂起任务 |
| POST `/v1/integration/tasks` | body为完整原模型；新建任务强制保存为停用状态，不能直接启用 |
| GET `/v1/integration/tasks/{id}` | 完整原IntegrationConfig |
| PUT `/v1/integration/tasks/{id}` | 保存完整草稿；ID一致；CAS草稿 revision；不增加发布版本或替换运行版本 |
| POST `/v1/integration/tasks/{id}/publish` | `{expected_version,expected_revision}`；校验后发布，保存与发布分开 |
| POST `/v1/integration/tasks/validate` | body原模型；`{valid,errors,scope?,target_written:false}`，结构校验不是生产写入通过 |
| POST `/v1/integration/tasks/{id}/status` | `{status:enabled|disabled,expected_version:整数}`；显式启用检查来源/目标绑定/确认项/定位规则 |
| POST `/v1/integration/tasks/{id}/preview` | `{record_key?:文本,document_limit?:1..100,row_limit?:1..2000}`；只读真实来源预览，不写金蝶 |
| GET `/v1/integration/tasks/{id}/inspection` | 返回既有任务的只读核查范围说明；不读取来源或目标 |
| POST `/v1/integration/tasks/{id}/inspection` | `{confirm_readonly:true}`；执行既有目标只读核查，不写来源、目标或NX |
| POST `/v1/integration/tasks/{id}/reconciliation` | `{fields,keys,detail_fields?,detail_keys?}`；按已保存映射执行双读只读对账，不写业务 |
| GET `/v1/integration/tasks/{id}/readonly-runs?limit=` | 读取该任务已有只读运行记录 |
| GET `/v1/integration/tasks/{id}/readonly-plan` | 读取只读计划状态，不启动计划 |

| GET `/v1/integration/sources` | `{items,total}`；仅password_saved，不含明文或密文 |
| GET `/v1/integration/sources/{id}` | 单个脱敏来源 |
| PUT `/v1/integration/sources/{id}` | `{config,password,expected_revision?,confirm_rebind?}`；首次/改定位必须提供密码 |
| GET `/v1/integration/sources/{id}/usage` | 引用任务、未闭合命令及允许操作状态 |
| DELETE `/v1/integration/sources/{id}?expected_revision=` | 无引用/未闭合命令才删除配置并归档 |
| POST `/v1/integration/sources/discover-databases` | `{config,password}`；真实读取来源库目录 |
| GET `/v1/integration/sources/{id}/tables` | `{items}`，真实表/视图 |
| GET `/v1/integration/sources/{id}/columns?schema=dbo&table=表名` | `{items,key_candidates}` |
| GET `/v1/integration/targets` | `{items,total}`，脱敏 |
| GET `/v1/integration/targets/{id}` | 单个脱敏目标 |
| PUT `/v1/integration/targets/{id}` | `{config,password,expected_revision?,confirm_rebind?}`；config含id/name/system/base_url/account_id/username |
| GET `/v1/integration/targets/{id}/usage` | 引用任务、未闭合命令及允许操作状态 |
| DELETE `/v1/integration/targets/{id}?expected_revision=` | 无引用/未闭合命令才删除配置并归档 |
| POST `/v1/integration/targets/discover-accounts` | `{base_url,system:kingdee}`，按地址读取账套，不能手写ID绕过目录 |
| POST `/v1/integration/targets/test` | `{config,password}`，真实登录验证，不写单据 |
| GET `/v1/integration/targets/{id}/organizations` | `{items}`，绑定账套的真实组织目录 |
| GET `/v1/integration/catalog` | `{types,functions,variables}`，原适配器元数据 |
| POST `/v1/integration/expressions/parse` | `{expression:文本}` -> `{node,expression}`，原表达式语法，不是任意SQL执行 |

来源/目标列表提供查看、修改和删除。修改定位需携带 connection_revision 作为 expected_revision，明确 confirm_rebind、重填密码，且引用任务已停用、无未闭合命令；不自动修改或发布任务。删除要求无草稿/发布/映射引用及未闭合命令，并保存配置恢复快照；不删除业务数据。task/source/target变更与真实投递共用现有串行锁。`production_return`仍是任务模型code，按已确认route_review选择 `STK_Miscellaneous` 其他入库路径，不能把该任务改成简单生产或丢失业务路径。

## NX模块契约（登录链路已升级）

- POST `/v1/auth/login`：用户名/密码换JWT，所有后续请求使用Bearer。旧Key换令牌接口返回410。
- GET `/v1/auth/token-clock`：Bearer JWT；只返回时间元信息，不重新签发。
- POST `/v1/nx/id-cards/recognitions`：原NX图片JSON接口，不与浏览器管理上传混淆。
- 考勤不属于对外契约；旧 NX 考勤接口已撤除，网关应用JWT不能调用内部采集管理。
- POST **固定URL** `/v1/nx/integration/external-executions`：task_id/request_id/idempotency_key/expected_task_version和任务绑定的唯一定位字段传body，不把动态task_id放在NX URL中间。
- NX返回只保留status，不新增kd_status；NX自行映射到kdStatus；Jev不直接更新NX业务表。

只开放既有安全任务触发，不挂载旧review页面/旧原始金蝶报文写入接口；长期Key导出路径在此工作台始终404。IO归档、kdStatus、ReportStatus、部门/制单编码、幂等/未知结果等原安全门禁仍由领域服务校验，不因前端换代而放宽。手动或定时不代替NX主动触发验收。

## 测试与交付

```powershell
Set-Location 'E:\jev狗头军师\Jev-workspace\backend'
& '.\.venv\Scripts\python.exe' -m pytest -q
```

测试使用隔离临时SQLite和环境，未向真实金蝶写入、未操作NX客户端。检查factory无副作用、管理/NX鉴权隔离、CSRF与跨站、错误不回显密码、版本冲突、密码保留、原数据持久重开、空缓存查询、缺钉钉凭据异步失败、OCR拒绝非图片、敏感静态文件不暴露、SQLite只读导入和跨进程唯一性。

**仍未达生产交付：** GUI齐平可视化流程和联调验收、真实OCR样本与远程考勤、NX新单据→Jev→金蝶真实闭环、生产HTTPS/守护安装/备份回滚演练。不得将上述接口测试结论替代这些业务验收。


## GUI与Web配置归属

GUI独占主机地址、端口、部署模式、JWT有效期、账户重置、核心数据库/备份和采集存储连接。`jev.env`保存主机固定参数，`.auth`保存身份材料，不通过Web编辑。接口参数菜单、API-Key、开发免登录配置已撤除。

Web GET/PUT `/v1/workspace/settings`仅管理模块参数，存入核心数据库；PUT须携带 `expected_revision` 和 `values`。冲突返回409，未知项拒绝，密码空值保留。GUI修改采集目标必须先停止服务、测试连接、显式初始化库表再保存；换主机/端口/账号/引擎需重新输入密码。初始化不切换配置，保存后重启生效。

采集默认表19列：钉钉 `/attendance/list`原始字段14列及 `recordKey/sourceNamespace/collectedAt/updatedAt/payloadJson`。时间戳保留毫秒BIGINT，未知字段保留JSON，不做考勤清洗。原始id或recordId结合来源空间幂等更新。历史缓存可通过GUI显式迁入，原数据保留；切换到外库前应迁移所需历史。

## 本次真实快照联调说明（2026-11-04）

最新GUI发布库导入后，8个任务和4个连接读取正常；该库为发布脱敏配置，4连接均未保存密码，8任务仍带pending_confirmations且停用。因此结构预检和连接能力被如实阻断，不代表已配置生产数据链。未移除业务门禁，也未使用历史单据试图补出成功结论。前端应显示准确原因，由现有正式配置/新单据测试逐步闭合。

## 生成可运行的Windows联调候选包

运行 `backend/build-windows.ps1`，使用当前已有打包依赖，不安装新依赖。默认复制 `jev.env.production.example`；所有候选均要求登录，旧 `-DevAutoLogin` 参数明确拒绝。构建前回归；内部headless运行时入口检查；复制正式前端与明确选择的既有任务快照，运行时位于 `Runtime`，`sqlite.db`、`cache.db` 和 `jev.env` 位于安装根目录。构建目录按时间戳新建，禁止覆盖既有包。根目录生成版本资源、CycloneDX SBOM、精确运行依赖锁、全文件SHA-256清单和签名状态。正式签名使用 `-CodeSigningThumbprint`、`-TimestampUrl` 和 `-RequireSignature`；门禁会在构建前校验证书和时间戳参数，并对内部运行时、根主程序和ACL工具逐一签名、复核签名者及时间戳。**包内DELIVERY-STATE.json标识为联调候选，不等于GUI齐平或生产验收**。不随包携带管理员密码；其他继承配置应由受控升级流程核验。打包不会启动第二个常驻服务。


## NX 继承服务测试说明

完整的固定接口地址、令牌时钟、触发 Body、响应回写和 NX 外部接口配置步骤见：`docs/nx-inheritance-service-test.md`。文档中的 `<JEV_API_ROOT>` 需替换为现场实际服务地址；不使用动态任务 URL，不携带真实密钥示例。

### LAN 与 JWT v2（2026-11-30 后续候选）

GUI“系统设置”的外部访问开关直接保存 JEV_HOST：关闭为 127.0.0.1，开启为 0.0.0.0，可在监听地址限定具体网卡；开发模式仅允许回环，启用外部访问需确认生产模式。保存并重启生效，不自动修改防火墙，不关闭 JWT。0.0.0.0 是监听地址，不是 NX 要调用的地址；NX 使用 JEV 主机实际 LAN IP 和端口。生产传输需要 HTTPS 和可信网段访问控制。

新设置的管理员/网关密码至少8字符、最多256字符，必须含 ASCII 大写、小写、数字和符号；既有口令仍可登录。JWT v2 保持 HS256、iss/aud、iat/nbf/exp、jti、身份/账户版本，使用 v=2 和 av 表示格式及账户版本。角色和网关应用范围从已验证签名的 sub 对应当前账户取得；CSRF 从服务端签名密钥及 jti 派生。不截断签名、不缩减 jti 随机强度。有效旧 v1 JWT 仍可验证，重置/退出仍撤销。调用方把 access_token 当不透明字符串，不解析或截断。


## 当前桌面构建入口（2026-12-03）

`build-windows.ps1` 默认且仅构建 Electron 主程序；不再接受 `-DesktopShell Wpf`。完整包保留 Python `Runtime`、Web `frontend`、Electron `resources` 三个职责边界，不需要 .NET 桌面运行时。WPF源码仅用于历史版本回滚维护，不作为第二套当前GUI。普通打开不暗启服务；Windows登录自启启动主程序及服务；关闭窗口收托盘，退出JEV先停服。
