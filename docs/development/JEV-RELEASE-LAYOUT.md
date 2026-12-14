# JEV 构建与发布目录规范

适用于开发工作区 `backend/dist`。自 2026-12-12 起只维护两类产物：**本地候选**和**GitHub 在线发布资产**。下文保留的旧目录、冻结副本和预览包仅是历史记录，不再作为新流程。

## 版本与目录职责

```text
backend/dist/
  candidates/<构建ID>/       日常构建的唯一版本产物，也是本地预览入口
  <构建ID>-remote/           仅在 GitHub Release 成功后保留的公开资产集合
  evidence/                  构建和验收证据，不是可运行版本
  staging/                   发布过程临时文件，不登记版本
```

- 构建身份固定为 `release-YYYYMMDD-HHMMSS`；产品版本使用 `vX.Y.Z` 标签，发布标题为 `JEV X.Y.Z`。不按构建时间推断语义版本。
- 小改动验证后更新最新本地候选，沿用候选 ID，保留 `data/`，更新构建清单及校验记录；不得直接覆盖正在运行的程序。大改动另建候选 ID，原候选保持可回滚。
- 只有用户主动明确发起本次在线发布，才执行发布流程，创建/更新 GitHub Release、上传资产并更新在线渠道；本地候选交付与 Git 提交不隐含发布授权。
- 预览直接打开候选根 `Jev.Launcher.exe`，不再生成预览目录、单独预览 ZIP 或额外的冻结程序副本。候选和离线安装的程序区均是 `app/<构建ID>/payload/`，持久数据都在 `data/`。
- `<构建ID>-portable.zip` 仍然提供，但它是在线 Release 的离线安装资产，只放在 `<构建ID>-remote/`，不是第三类版本。安装/升级后保留用户的独立数据，发布包始终携带脱敏的 `sqlite.db`。

## 构建、发布与留存

1. 日常通过 `backend/build-windows.ps1 -PreserveTaskConfiguration` 构建到 `dist/candidates/<构建ID>`；构建日志放在 `dist/evidence/builds/<构建ID>`。不触发任何在线打包或上传。
2. 发布时先提交已验收源码，从干净提交构建发布候选并复验，创建并推送对应 Git 标签。再调用 `scripts/Publish-JevRelease.ps1 -ReleaseId <构建ID> -Version <X.Y.Z> -NotesFile <发布说明>`。`-WhatIf` 仅检查候选身份和启动器，不生成资产、不访问 GitHub。
3. 发布入口先核对候选冻结提交与本地及 GitHub 标签一致，才在 `dist/staging` 调用公开库脱敏、离线包和在线组件打包，再上传 11 项资产。仅成功发布后才把资产集合移到 `dist/<构建ID>-remote`；不额外复制完整包。底层打包脚本是发布/隔离测试工具，测试必须显式指定临时输出，不在日常候选路径下留包。
4. 发布后核对远端资产和下载流程，在版本验收中记录构建 ID、标签、源码提交、资产哈希和回滚指针。本地合计只保留三个构建 ID，包含最新候选和两个明确指定的回滚/里程碑构建；核对实际运行占用后，逐个备份并验 hash，再对明确的删除名单清理旧程序。用户库、配置、身份、证据、运行占用及 Git/GitHub 历史不随本地产物删除。历史档案与版本仓应分别处理，不能整体删除。


## 现有目录整理与恢复

`Organize-JevDist.ps1` 仅处理旧的混排布局，未知顶层项会拒绝。示例（已执行过的清单不得再次执行）：

```powershell
./scripts/Organize-JevDist.ps1 `
  -ReleaseId release-20261130-092521 -Version v0.3.5 `
  -RemoteDirectory ownership-final-online-v035 `
  -PlanFile <dist外部的绝对路径>/plan.json
# 人工审阅清单与占用，再使用完全相同参数增加 -Apply。
```

计划、逐项进度、完成摘要在 `backend/artifacts/dist-layout-20261130/`。每个原始文件以 SHA-256/大小核对；数据/配置不删除，release-store 对象和 payload 不移动。目录迁移后用 `scripts/repair_dist_release_references.py --plan <同一清单>` 预览版本仓来源引用修正，审阅后加 `--apply`；先备份所有原始 manifest，仅改 `source_bundle` 并重算元数据哈希，保留内容哈希，记录操作日志。异常后先读清单与进度，禁止盲重试。回滚整理时应先关闭占用进程、验证目标哈希/空闲原路径，再依清单反向移动；不得用原数据库覆盖后续新增业务数据。

历史候选或旧测试安装的 state/config 可能包含绝对路径，归档后仅作证据，不再直接运行。未改写历史配置和文件哈希；重验收须创建新的隔离安装。当前正式冻结目录保持原路径不变。

旧 `cleanup-release-workspace.ps1` 在分类布局下主动报错，避免拿过时 KeepRelease 列表误删；在旧布局也会拒绝删除含 DB/env 的树。本轮只归档，不删除，不以逻辑文件大小声称释放物理磁盘空间。

## 已确认的新交付根（2026-12-12）

以下约束适用于新产物，历史真实安装和冻结包不原地搬迁：

```text
JEV 用户运行根/                  # 新候选的 release-... 即运行根；离线 ZIP 顶层为 jev-workspace/
  Jev.Launcher.exe              # 唯一公开入口：本地有程序就本地启动，无本地程序的下载入口才首次联网
  app/<构建ID>/manifest.json
  app/<构建ID>/payload/          # 内部桌面、Runtime、前端，禁止直接运行内部入口
  data/                         # sqlite.db、jev.env；缓存和身份等按运行场景创建
  .installation/               # 安装档案与回滚，不是用户操作入口
```

完整包预览直接复用同一候选，不复制一套目录或数据库。候选默认本机隔离端口 8884，不接稳定渠道；完整公开包首启从本地建立路径绑定，不下载，带脱敏 `data/sqlite.db`，另附只用于在线首装的同源脱敏种子。资产目录 `<构建ID>-remote` 仍是交付仓，不是安装后目录。在线更新不导入可写数据；只在干净首装初始化。历史包、线上稳定渠道及用户数据库一律不在本轮覆盖。

### Online initial install data contract (2026-12-12)

稳定渠道同时提供完整脱敏 portable ZIP 与分组件 ZIP：**无本地绑定的新安装必须下载并校验完整 portable ZIP**，其公开 `data/sqlite.db` 与 payload 的 `configuration_seed_v1` 已经脱敏一致校验；不要在首次安装仅取组件包，否则持久数据区缺少已审计任务配置。已有安装升级才下载分组件 ZIP，始终保留既有 `data/`，不覆盖用户数据库。完整包健康探测服务由 GUI 接管前会关闭，不能留下后台孤儿 Runtime。回归覆盖首次在线完整包解包、配置库落入持久区、Electron GUI 可接管 Runtime；不以候选数据库的真实金蝶投递作为打包验收。

## 2026-12-12 统一布局回归交付

候选：`backend/dist/candidates/release-20261212-101207`；预览与公开离线 ZIP：`backend/dist/release-20261212-101207-portable.zip`；在线资产目录：`backend/dist/release-20261212-101207-remote/`。三者身份均为 `release-20261212-101207` / `0.3.13`。候选根仅 `.installation/`、`app/`、`data/`、`Jev.Launcher.exe`；不可变 payload 在 `app/release-20261212-101207/payload/`，没有 `sqlite.db`；候选持久库 `data/sqlite.db` 为 4,820,992 bytes，SHA-256 `7b15408838d4b544ae48ca4cee6d7aa4b175c96ffb9eb01bbee7766533c82d44`。公开 ZIP 内同样为 `jev-workspace/{Jev.Launcher.exe,app/,data/,.installation/}`，包含 389,120-byte 脱敏配置库及同内容 `initial-data/sqlite.db`，连接需重新绑定，历史行数 0，凭据值 0，任务执行禁用。完整包 289,474,330 bytes，SHA-256 `189eb4c5c4801408d4d7a000829a9b06e39faae3a212f11fc45a5bccd3c4fb0`；在线目录有 11 个文件资产，清单/每个资产长度和 SHA-256 已逐项核对，清单 SHA-256 `70e37073a55997917c544be5e695f372551d0dafd76465d014594d4e3acbfc54`。

### 验收证据

- 冻结源码构建自动回归：后端 `2622 passed, 87 skipped`；前端 `566 passed`、ESLint；Launcher 44 案例、Electron 75 案例均通过。构建配置逐类计数与输入库相同，23 个配置契约记录核对一致；361 个 immutable 文件经 release-store 去重硬链接，实际复用 648,169,676 bytes。候选端口 8884，不触碰 8766。
- 离线公开包在新的临时根模拟首启两次，不发网络请求；首次建立本地绑定，重复打开成功，数据库哈希保持不变。
- 在线首装从生成的 `-remote` 清单与 11 项本地产物做隔离假 HTTP 下载；确认新安装选完整脱敏包（不选分组件配置缺失路径）、解出持久库后健康探测 Runtime 已停止，再由桌面主进程接管并可正常启动。更新仍使用组件清单，已有 `data/` 不覆盖。此项为受控本地集成测试，不代表 GitHub/CDN 实际下载或远程发布已执行。
- **未完成的真实现场项**：本机当前未运行 8766，因此未启动候选，也未验证 Windows GUI 真正窗口行为、升级现存用户安装、真实网络断点重试、NX→JEV→金蝶写入。候选未签名、未提交/推送、未发布 GitHub。以上不得解读为真实业务验收通过。

## 2026-12-12 实际保留名单

本次保留三个构建 ID，最新候选计入总数。

- `release-20261202-114244`，旧 WPF 回滚节点。
- `release-20261211-182901`，已发布 v0.3.13，其 `-remote` 目录保存同一构建的发布资产。
- `release-20261212-140119`，最新本地候选。

清理凭据位于 `backend/dist/evidence/retention-20261212-three-builds/`，历史数据与配置位于 `backend/retained-data/cleanup-20261212-three-builds/`。`backend/dist/RELEASES.json` 登记当前本地名单。

本次实际删除 46 个旧候选和 18 个历史发布/预览目录，清除验收目录内 26,540 个程序产物文件。版本仓回收 30 个登记与 247 个无引用对象。三个保留构建共 1,601 个文件 SHA-256 清理前后一致，三个核心数据库完整性均为 ok。E 盘空闲空间实测增加约 46.02 GiB，完整结果见上述凭据目录的 `SUMMARY.md` 和 `result.json`。
