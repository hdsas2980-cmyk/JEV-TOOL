# 网关纳入8766与G3验收结果（2026-11-25）

> **2026-11-25停服后状态更新：** 按用户要求，8766、8879、8884均已停止，未切换正式版本。后续路线图未全部完成；原27项复核为16项已覆盖、6项部分覆盖、5项未覆盖（仅该清单口径）。详情见`E:\jev狗头军师\Jev-workspace\docs\gateway-dbapi-coverage-20261125.md`。下文运行端口与阶段完成记录为停服前历史，不代表当前服务在线。


## 1. 结论
**可以并入8766；最终完整候选包已覆盖网关服务。** 网关是同一Python EXE里的独立模块，不需要DBAPI Java后端、不需要常驻第二套服务。管理路径`/v1/gateway/*`，调用路径`/g/*`；前端、SQL编辑器及格式化资源均来自同一个交付包。

这里的“覆盖”指**完整候选包含网关功能**，不是已经覆盖现用程序。现用8766网关状态接口仍返回404；本轮没有停止/替换8766，不能用只复制前端的方式补齐后端。

## 2. 最终候选与查看入口
- 最终完整候选：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261125-153811\jev-workspace`
- EXE：同目录`jev-workspace.exe`；产品版本沿用现有版本号，发布目录时间戳区分本轮候选。
- 实际EXE隔离查看：`http://127.0.0.1:8884/#gateway`
- 8884独立运行root：`E:\jev狗头军师\Jev-workspace\artifacts\gateway-g3-20261125\exe-ready-retry`
- 8879仍是源码预览，已仅重启其独立进程使其加载G3后端；不是正式交付介质。
- `release-20261125-153316`为本轮中间构建，缺少最终“执行时保留测试缺参”修复，**不应选作最终升级包**；已停止该中间EXE。

**交付包与验收root严格分开**：最终包开启网关、网关写入关闭、production认证配置（不启用开发免登录），不包含网关样例库。8884仅为loopback开发验收，测试库/免登录配置仅在独立artifact root。最终包包含既有机器API Key和加密业务连接快照，仅限本机受控升级，禁止公开分发。包未签名，不宣称完成生产上线验收。

## 3. 已完成G3-1至G3-4
| 项目 | 已落地行为 | 实测边界 |
|---|---|---|
| 参数默认值 | 启用复选框、类型检查、字段级错误、保存回填；示例值与默认值分离 | 0/false/空字符串/空格保留；显式null不使用缺省；整数默认值限制JS安全整数范围；测试执行不静默补参或删除未知参数 |
| 导入映射 | 本地文件→显式选择当前数据源/分组→无写预检→确认原子提交 | 取消不写；同文件可重选；重复路径阻止；配置变化后旧预检失效；不导入密码/凭证、不自动连接外部数据库；导入全部未上线 |
| 批量文档 | 勾选接口→Markdown/HTML；参数、缺省值、权限、返回约定、Python/cURL示例 | 字符转义、代码围栏、shell引号；不执行SQL、不改变上线状态；凭证仅环境变量占位；两种实际生成的调用示例均在隔离EXE成功执行 |
| 服务端日志 | 绑定参数的路径/追踪/状态/调用方/时间过滤；页码/总数；状态统计、平均耗时、UTC小时趋势；三个索引 | 检索服务器保留的最近2000条，不再只筛选前200条；本地时间输入转UTC；无记录平均值为“—”；空趋势不造数据 |

日志范围是网关已持久化的执行/鉴权记录，不等于反向代理全量访问日志；外层参数解析、入队拒绝等未进入执行日志的请求不作为完整流量统计。最多2000条是条数保留，不是固定天数。趋势仅展示有匹配记录的UTC小时，不是长期监控平台。

原`POST /v1/gateway/import`精确ID导入API为兼容保留；新页面使用`/import/preview`和`/import/commit`强制显式映射。路径冲突当前不自动覆盖或改名，需在配置文件调整后重新预检。

## 4. 完整包覆盖与升级保留
构建：
```powershell
& 'E:\jev狗头军师\Jev-workspace\backend\build-windows.ps1' `
  -SourceDatabase 'E:\jev狗头军师\Jev-workspace\backend\dist\release-20261125-102152\jev-workspace\sqlite.db' `
  -PreserveTaskConfiguration -ProductionAuth -EnableGateway
```
- PyInstaller明确收集7个网关模块；运行依赖审计确认pymssql扩展和workspace/sql-editor/sql-format懒加载资源。
- 前端资源复制完成后才审计；第三方编辑器许可随包提供。
- 构建器可指定`-SourceGatewayDatabase`；未指定时发现来源root下`gateway/gateway.sqlite3`会自动快照，失败即停止，不静默漏配。
- 网关快照保留对象、凭证摘要、密码密文和既有网关审计记录，不复制sandbox；检测到开发SQLite数据源则拒绝进入升级包。
- 来源没有网关配置库时，新包首次使用创建空网关，绝不把8879验收数据当作正式配置。
- 网关启用状态可继承或显式设置；写入必须显式`-GatewayAllowWrites`，本轮未启用。
- Windows DPAPI密码只承诺原机器原Windows账号上下文；跨机器/账号需重新录入，不承诺直接解密。
- 本轮现用8766没有网关配置库，因此实际候选是空网关；已有网关的升级保留由隔离SQLite快照测试验证，未冒充已发生的生产网关迁移。

## 5. 验证证据
证据根：`E:\jev狗头军师\Jev-workspace\artifacts\gateway-g3-20261125`

| 验证 | 结果 | 证据 |
|---|---|---|
| 前端全量 | **140通过，0失败**，比G1/G2增加23 | `frontend-tests-final.txt`、`build-package-final.txt` |
| 后端全量 | **436通过**，比G1/G2增加30；1项既有Starlette/httpx弃用提醒 | `build-package-final.txt` |
| 构建/lint | 通过；三个网关JS资源均可由实际EXE访问 | `build-package-final.txt`、包内`RUNTIME-CONTENTS.json` |
| EXE场景 | **12条检查通过**：正常、禁用、网关库损坏、production认证 | `exe-verification.json`、`exe-smoke-final.txt` |
| HTTP闭环 | 私有401、授权200、缺参默认0、注入形态422；临时凭证finally删除 | `exe-verification.json` |
| 浏览器 | **15条检查，12张实际PNG**；1440×900、1280×720 | `browser-checks.json`、`screenshot-manifest.json` |
| 页面日志 | 30条真实记录的第2页10条；错误筛选3条；空结果0且无平均耗时 | `09`至`11`截图、`browser-checks.json` |
| 文档示例 | 生成的Python和cURL真实调用隔离EXE成功，返回样例id=2 | `doc-example-verification.json`、`verified-api-docs.md/html` |
| 日志性能 | 隔离本机SQLite 2000条，过滤/总数/聚合/分页50次：中位2.999ms、最大4.939ms | `log-query-performance.json`；不代表SQL Server性能 |
| 包完整性 | **244文件校验和全部一致**，包内无验收gateway/sandbox | `package-integrity-final.json`、包内`SHA256SUMS.json` |
| 配置保留 | 新包任务/考勤内容等于构建前现用快照；现用env及12张表前后未变 | `production-before.json`、`production-after.json`、`exe-verification.json` |
| 现用服务 | 8766 PID24228未变，ready=true，集成接口200；8885故障场景已停止 | `listeners-before.json`、`listeners-final.json`、`health-final.json` |

浏览器限制：内嵌浏览器的download事件等待未返回，不能证明下载最终落在哪个系统目录；页面导出成功反馈、选中范围、实际生成的Markdown/HTML内容和Python/cURL执行均已分别验证。前6张截图为中间包交互检查，7—12张为最终包复验，均保留作为过程证据，不混称所有截图来自同一构建。浏览器warn/error捕获为空。

## 6. 待授权切换流程（未执行）
1. 明确批准把8766切换到最终候选；复核当时的监听者、EXE路径、启动root和最新配置，不能直接使用本报告历史PID执行停止。
2. 在维护窗口重新做最新任务、考勤、网关库的SQLite backup及`jev.env`备份。此包快照是15:38构建时点，不能覆盖之后产生的配置或审计数据。
3. 新目录保留既有认证、API Key、调度及业务配置，明确设置`JEV_GATEWAY_ENABLED=true`和`JEV_GATEWAY_ALLOW_WRITES=false`；核对路径变量、Windows账号/DPAPI，绝不套用8884/8879开发env。
4. 先停原进程，再以同端口8766启动最终EXE；检查核心ready、两套集成菜单、现有任务配置数量、网关管理状态、静态资源及只读调用。不得为了验收触发真实业务写入。
5. 任一核心/集成回归失败立即停止新进程，恢复原目录及其启动配置。旧版本`release-20261125-102152`与原配置保持可回滚；不要原地覆盖、合并_internal或自动删除旧包。

## 7. 保持待办，不冒充完成
- G3-5：真实SQL Server只读账号验证（中文/NULL/decimal/超时/权限）需要用户批准测试连接；本轮只完成SQLite真实执行与SQLServer适配测试，不等价于真实业务数据库验收。
- 8766正式切换、真实NX→JEV→金蝶业务验收、生产写入未执行。
- G4动态条件/列表参数、更多驱动、限流等按真实需求立项；不自动引入Java/XML脚本引擎/插件平台/集群。
- 当前源代码变更仍未提交Git；不擅自提交或覆盖既有未提交工作。

本轮目标（G3-1..4 + 8766集成评估 + 完整候选 + 隔离回归）完成；外部授权项不计入完成范围。
