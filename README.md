# JEV · 企业数据连接与自动化工作台

**连接业务数据，让自动化落地。**

JEV 将数据采集、文字识别、系统集成与 API 服务集中管理，让分散的数据进入可执行、可追踪的业务流程。面向企业信息化、系统实施与集成团队，保留已有系统，从具体业务场景开始实现数据流转自动化。

## 你可以用 JEV 做什么

- **数据采集**：配置 API 或数据库来源、目标表和采集任务，管理手动、定时及外部触发执行。
- **文字识别**：将图片文字转为结构化结果，管理识别模板和调用记录。
- **系统集成**：管理来源与目标连接、字段映射、任务发布及执行记录，对接已有业务系统。
- **API 服务**：将数据库查询和已注册模块能力作为统一、受控的接口供外部应用调用。
- **运行管理**：在首页查看健康与调用情况，在桌面管理服务启停、网络、账户、存储和备份。

现有 API 采集适配以钉钉为主，系统集成以已有金蝶场景为基础；不承诺所有系统零配置接入。保存草稿与发布分离；未知执行状态必须核对，不盲目重投。

**演进方向：让企业数据与业务能力，可被 AI 安全调用。** 当前已有数据连接与 API 基础；AI 配置助手、MCP 工具接入与智能体编排尚属规划，不作为已上线功能宣传。完整定位、传播文案与阶段目标见 `docs/product/JEV-POSITIONING-AND-COPY.md`。

## 当前实现与边界

- Web 主菜单：首页、OCR 识别、采集服务、集成服务、网关服务、集成执行；账户安全位于登录信息菜单。
- 桌面菜单：服务状态、系统设置、运行参数、数据管理。业务任务配置留在 Web，不重复管理。
- 后端保持唯一 Python 业务核心；Electron 管理 Windows 交互与生命周期，不复制业务执行逻辑。
- 旧考勤独立入口和 MQTT 已退役，由采集服务承接批准范围内的采集能力；不恢复 NX 投递或旧考勤接口。
- 不内置独立打印程序的模板、队列与设备能力。真实 NX / 金蝶业务闭环、外部平台与现场部署仍需独立验收。
- 仓库不含私有样本、来源侧资料、恢复的 Delphi、历史原型、数据库或凭据。公开发布包携带经审核脱敏的配置种子，已有安装的数据不得被覆盖。

## 启动本机开发服务

```powershell
& 'E:\jev狗头军师\Jev-workspace\backend\start-local.ps1'
```

该脚本固定使用 `development` 配置、监听 `127.0.0.1` 且仍要求用户名/密码登录，不会申请局域网防火墙入口。正式服务必须使用发布包中的 `production` 配置，使用JWT鉴权，单进程运行并禁止 reload 和多 worker；运行目录中的 `jev.env`、`sqlite.db`、`cache.db` 由独立数据目录维护，发布包入口为 `Jev.Launcher.exe`，内部服务为 `Runtime/jev-runtime.exe`，依赖分别位于 `Runtime/_internal` 与 Electron 桌面依赖。

独立候选包示例：

```text
E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-YYYYMMDD-HHMMSS\jev-workspace
```

该包是联调候选，不等于生产验收完成。生产部署前仍需现场补齐凭据、HTTPS/防火墙/守护策略，并完成 NX 保存触发、`kdStatus` 回写和金蝶业务验收。

## 发布包启停与目录布局

Windows 发布包只面向用户暴露根目录 `Jev.Launcher.exe`。主程序负责状态、启停、设置、数据管理、备份和托盘生命周期；内部 Python 服务位于 `Runtime\jev-runtime.exe`，不作为第二个用户入口。关闭主窗口只收起托盘；选择“退出 JEV”会先正常停止当前 Runtime，停服未确认时拒绝退出。Launcher 异常退出时由 Windows Job Object 清理其拥有的 Runtime。

```text
JEV\
├─ Jev.Launcher.exe
├─ Runtime\
│  ├─ jev-runtime.exe
│  └─ _internal\
├─ resources\  # 桌面应用与相邻运行依赖
├─ frontend\
├─ jev.env
├─ sqlite.db
└─ cache.db
```

`Runtime\_internal` 是 Python、OCR/图像处理和数据库驱动等后端运行依赖。打包检查归档并生成 `RUNTIME-CONTENTS.json`，发布根目录同时生成 `SBOM.cyclonedx.json`、`requirements-production.lock`、`SHA256SUMS.json` 和 `SIGNING-STATUS.json`。Windows Launcher 与 Python Runtime 的进程边界不改变 Linux 直接托管 Python 服务的能力。

### 在线引导与增量更新

公开 Release 另提供约 6 MiB 的 NativeAOT `Jev.Launcher.exe`。它是在线安装时唯一需要先下载的文件，不依赖目标机器预装 .NET；首次运行以该 EXE 所在目录作为安装根目录，在同目录生成规范入口、app程序目录、data数据目录和.installation安装元数据，创建独立数据目录并初始化管理员账户，使用用户名/密码登录和 JWT 鉴权，通过 HTTP 健康检查后再打开 GUI。

完整离线包按本次 release ID 命名为 `release-YYYYMMDD-HHMMSS-portable.zip`。稳定渠道同时发布 core、frontend、gui、runtime-core、runtime-database、runtime-vision 六个组件包；下载组件逐项核对SHA-256，成功后清理下载暂存。开发端保留不可变Release Store，用户安装只保留当前及上一程序，`jev.env`、`sqlite.db`、`cache.db` 位于稳定数据目录；更新失败自动恢复上一个健康版本，并只保留当前版本和一个回滚版本。协议、资产和安全边界见 `docs/online-release-architecture.md`。

已安装普通启动不访问网络；更新须显式使用在线引导程序的更新入口或 `--update`。默认更新源是 GitHub。需要使用镜像或内网下载服务器时，可运行 `Jev.Launcher.exe --update-server https://server/path/`；服务器目录需提供 `jev-release-manifest.json` 及清单列出的同名资产。该地址会写入本机安装状态并用于后续更新；使用 `--update-server default` 恢复 GitHub。

公开发布包必须携带经审核脱敏的 sqlite.db 配置种子，不携带现场连接凭据或业务执行历史；种子仅用于全新安装，不覆盖现有数据库。首次受管安装若在 `Jev.Launcher.exe` 同目录发现既有 `sqlite.db`、`cache.db`，会通过 SQLite 只读备份导入稳定数据目录，来源文件不删除、不覆盖；以后升级持续复用该数据目录。换电脑或更换 Windows 账号后，DPAPI 凭据需要在“集成服务 → 来源链接 / 目标链接”中使用新增按钮重新录入。

生产目录落位后，由管理员明确指定实际运行服务的Windows账号并收紧ACL：

```powershell
.\Set-JevProductionAcl.ps1 -Root $PWD -ServiceAccount 'DOMAIN\JevService'
```

脚本要求目录内同时存在 `jev-workspace.exe` 和 `jev.env`，拒绝磁盘根目录；处理后只有 Administrators、SYSTEM 和指定服务账号可以写入程序、配置及数据库。可追加 `-AuditOnly` 进行只读复核。

正式签名构建传入 `-CodeSigningThumbprint <证书指纹> -TimestampUrl <RFC3161时间戳地址> -RequireSignature`。没有带私钥的代码签名证书时构建会失败，不会生成伪装成已签名的生产介质。服务日志由工作进程按 10 MiB、5 个备份文件自动轮转。

## 管理员口令

管理员身份通过GUI「账户与部署」设置或重置：用户名/密码登录后取得JWT，模块统一携带Bearer。没有默认共享密码；新密码仅存Argon2哈希，旧令牌在重置/注销后失效。旧API-Key、URL Token和开发免登录废除；GUI不再提供接口参数菜单。主机身份归属`.auth`，不放入公共发布包。详见 `backend/README.md` 的“管理鉴权”与JWT采集迁移方案。

## 前端构建与静态检查

```powershell
Set-Location 'E:\jev狗头军师\Jev-workspace\frontend'
npm install --no-audit --no-fund
npm run build

Get-ChildItem src -Filter *.js | ForEach-Object { node --check $_.FullName }
```

`design/design-tokens.json` 是设计令牌唯一来源；`scripts/build-tokens.mjs` 生成正式前端使用的 `frontend/src/tokens.css`。历史原型仅保留在本地参考目录，不属于正式源码和发布输入。

## 后端回归

```powershell
Set-Location 'E:\jev狗头军师\Jev-workspace\backend'
& '.\.venv\Scripts\python.exe' -m pytest -q
```

回归覆盖管理鉴权、CSRF、配置版本、连接密码边界、真实目录接口、OCR 上传契约、考勤空缓存/异步失败、SQLite 导入和进程唯一性。自动化回归不替代真实 OCR 样本、远程考勤、NX 保存事件或金蝶 Save→Submit 现场验收。

## 目录说明

- `frontend/`：正式 Web 前端，无 mock/fixture 业务数据。
- `backend/`：headless FastAPI 工厂、管理 API、NX 触发 API 和 Windows 打包脚本。
- `design/`：设计令牌与 AppShell 规范。
- `docs/`：评估、契约和交付说明。
- `artifacts/`：测试证据、回滚点和联调记录，不放密码、API Key 或 access token。
- `launcher/`：Windows Electron 主程序源码（WPF仅历史回滚留档）；业务逻辑不在此重复实现。
- `backend/release-store/`：本机去重版本仓，不提交 Git，也不作为普通构建缓存删除。

## 开发规则与回滚

- 自动化/人工维护的强制规则：`AGENTS.md`。
- 开发与交付规则：`docs/development/JEV-DEVELOPMENT-RULES.md`。
- 用户偏好与既定决策：`docs/development/JEV-USER-PREFERENCES.md`。
- 产物命名与目录规则：`docs/development/JEV-RELEASE-LAYOUT.md`。候选进入 `backend/dist/candidates/`，正式程序为 `release-时间戳`，发布资产为同名 `-remote` 目录。
- 当前 v0.3.5 对应 `release-20261130-092521` / `release-20261130-092521-remote`；本地 `backend/dist/RELEASES.json` 保存版本、来源和资产校验索引。
- 分类归档使用 `scripts/Organize-JevDist.ps1`：先生成 dry-run 清单，再应用同一清单，逐文件校验，只搬迁不删除。旧清理脚本在新布局下已禁止执行。
- 当前 v0.3.5 发布、验收与回滚记录：`docs/release-v0.3.5-acceptance-20261130.md`；早期基线见 `docs/rollback/ROLLBACK-NODE-20261128.md`。

## 独立打印程序边界

JEV 不提供 `/v1/print/*`，不包含 pdfme、Node、打印 Agent 或打印数据目录，也不负责启动、停止和监控打印进程。独立打印程序的源码、发布包、运行配置、模板、设备和日志在其自己的工程与部署目录中维护；JEV 的管理员 Cookie、`JEV-API-KEY` 和运行配置不会自动共享给该程序。未来若需要业务联动，必须先明确独立程序地址、鉴权、幂等、作业状态和故障隔离契约，再单独审批接入。

## 集成任务开发依据

集成规则、目标协议边界、真实回归和数据库发布流程统一维护在 `skills/jev-integration-tasks/SKILL.md`。该技能不是本地字段白名单或固定账套配置；它要求以目标事实和用户明确决策为准，并区分已验证、探测及待接入能力。当前生产入库/销售出库仅完成目标侧探测，来源补齐后再走任务发布和真实回归。
