# JEV v0.3.5 安装、配置职责与退出回归

## 发布身份
- 冻结候选：`release-20261130-092521`
- Runtime/GUI 源码提交：`1d9dde518f250ce365a590bc4034288a4dc117a1`
- 来源指纹：`53ca4df9e97009fd9f911374196156a16c984a90edadcd6e7fb30e74a451cf31`
- 开发版本仓内容指纹：`c66b08dce5c2baa90783962755e2e5e134402401a6a4ddc68fb75f7e081c6e66`
- 引导程序 0.2.0，安装布局 v2。引导程序来自同轮整改提交 a6aca3e；随后 1d9dde5 仅修改 GUI 取消退出提示及测试。
- 完整包名称严格保持：`release-20261128-143214-portable.zip`（内部版本另记，不改用户确认的文件名）。

## 四项落实
1. 在线用户安装：根入口 `Jev.Launcher.exe`，程序在 `app/<release>/payload`，独立 `data`，元数据/备份在 `.installation`。当前程序 + 至多上一程序。开发端内容寻址版本仓不变。
2. 已安装普通启动不检查稳定渠道；首次安装、明确 `--update` / GUI“检查并更新”才联网。保留 `--update-server` 镜像参数，更新前停服。
3. 配置分工：GUI 的 20 个主机字段保留在 `jev.env`；Web 的 27 个模块字段保存在统一核心数据库。任务、连接继续使用已有数据库存储。旧模块 env 首次迁移，此后数据库优先；Web 保存不改变主机 env 或受管指纹。GUI 地址/端口修改须停服。
4. 退出期间持有状态门锁，等待后台查询完成；停止失败不得假退出。取消恢复轮询，且明确显示“已取消退出，服务状态未更改”。窗口 X 收托盘；“退出 JEV”停服务并退出。

## 已取得的回归证据
| 项目 | 结果 |
| --- | --- |
| 冻结构建后端 | 888 passed，1 条第三方弃用警告 |
| 前端 | 277 tests passed；build/lint 通过 |
| GUI/生命周期 | 107 cases passed |
| Bootstrap | 32 cases passed，包括已安装普通启动零 HTTP / 零 controller 调用、显式更新网络失败可见 |
| MSSQL/MySQL 真实专用验收库 | 各通过首次迁移、跨连接 CAS、同时写入一成功一冲突、主机 env 不变 |
| 冻结新布局运行时 | 9 项通过，来源 2、目标 2、任务 12，源库未修改 |
| 冻结旧布局迁移 | 旧 store 转 app/data/.installation，健康通过后提交；2 份程序、原集成设置保留、旧程序仓移除 |
| Bootstrap 完整包链路 | 首装失败/重试、健康失败回滚、漂移拒绝、明确接纳后升级通过 |
| Bootstrap 6 组件链路 | 安装、启动、健康、停服通过 |
| Bootstrap 旧布局组合升级 | v1 state → 下载6组件 → 迁移 → 健康 → v2提交 → 清理通过；保留env/用户标记文件，最终停止 |
| GUI 实际操作 | 启动成功；运行中退出提示停服；取消后提示/按钮/轮询恢复；确认退出后 GUI/Runtime PID 及 18766 监听消失；已停漂移状态也可安全退出 |
| Web 视觉 | 独立无业务数据夹具验证 OCR 2 / 考勤 23 / 网关 2 项分组、布局、返回；真实生产模式页面显示登录保护 |
| 包审计 | 723 文件逐项 SHA-256 验证；不含 DB、用户 env、日志、旧 store；模板凭据为空；6 组件资产大小/哈希匹配清单 |

真实 Web 数据与保存由冻结包 API 回归验证；浏览器夹具不代替真实认证/数据库端到端验收。旧布局迁移还通过 BootstrapApplication 组合升级回归（测试HTTP传输、真实6组件/冻结Runtime、真实健康检查）。NativeAOT启动窗及用户现场网络整链路不等同于这些测试；不宣称不可访问的现场机器已恢复。

原始证据产生于 `backend/dist/ownership-final-*`、`module-config-external-20261130.json`；2026-11-30 已按文末目录整理记录迁移。当前报告/日志见 `backend/dist/evidence/v0.3.5/`。不得把含安装数据的这些目录上传 GitHub。

## 资产校验
- 完整包：197306347 bytes；SHA-256 `f7e66289a574d47089ed1954e4b4641c333a5fa712b525c42cae7980d07fb2c1`。
- 单文件在线入口：6652928 bytes；SHA-256 `9e3708da0f43c31fb4b7f972b088ae71848ad1ca4c6bab6f4c1dda7ab1f2d112`。
- 11 个发布资产：完整包及校验、入口、6 组件、渠道清单及校验。上传后须再次核对远端元数据。

## 升级、数据与回滚边界
- 旧在线安装升级前正常退出服务、备份整个安装目录，取得本版 0.2.0 入口后显式更新。旧入口不支持新布局，渠道声明最低版本，不能混用旧 Runtime。
- 旧 store 迁移先备份，再复制当前/上一程序和数据；健康检查通过后才提交 layout2。旧数据与元数据移至 `.installation/legacy-recovery`，只清理旧程序内容。
- 无法确认进程身份、多个旧 profile、新布局目标已存在等情况拒绝覆盖。断电留下半迁移目录需人工核对，未宣称任意断电自动恢复。
- 保留旧阶段 `release-20261130-081956`、源数据阶段 `release-20261128-183410`；跨布局回退须恢复旧布局备份及其 state/config，不把旧 GUI 直接指向新布局。不以旧库覆盖升级后新产生的业务数据。
- 公共全新安装不会携带用户来源/目标/任务；升级保留现有数据库。已有 sqlite.db 可通过 GUI 停服后预览/导入，导入会替换而非合并，先保留备份。
- 密钥沿用 Windows 当前用户 DPAPI；跨机器或用户无法解密时明确要求重新输入，并禁用自动采集。Linux 凭据保护/跨机器迁移未纳入本轮验收。
- 未做真实 NX→JEV→金蝶 Save/Submit/Audit，不访问或修改用户现场不可达目录；不将本机工程验收等同于业务验收。
- 程序仍为未签名 Windows 构建，未声称签名或 SmartScreen 信誉验证完成。

## 远端发布结果
- GitHub v0.3.5 已正式发布（非草稿、非预发布），发布时间 2026-11-30T01:44:11Z，稳定渠道指向本版。
- 发布标签对应验收记录提交 92de2c3；冻结程序源码仍为上文的 1d9dde5，二者无运行代码差异。
- 11 个远端资产逐个核对名称、大小、uploaded 状态及 GitHub SHA-256 digest，全部等于本地审计资产。
- 无认证公开访问 releases/latest/download/jev-release-manifest.json，确认与本地清单字节哈希相同，版本0.3.5、布局2、完整包名称正确。
- 最终无 Jev.Launcher/jev-runtime/jev-workspace 进程；8766、8879、18766、18767、18768、18769 无监听。验收窗口/标签页已关闭。


## 2026-11-30 本地产物整理（不重发 v0.3.5）

- 产品版本 `v0.3.5` → 当前正式冻结程序 `backend/dist/release-20261130-092521/jev-workspace`，原路径及 726 个文件不变。
- 发布资产从 `backend/dist/ownership-final-online-v035` 移至 `backend/dist/release-20261130-092521-remote`，11 项文件名称/大小/SHA-256 均等于本轮前保存的已发布资产校验记录；没有再次上传或修改远端资产。
- 其余 16 个阶段候选/历史本地构建统一位于 `backend/dist/candidates/`；本节此前提到的 `release-20261128-183410`、`release-20261130-081956` 都在该目录下保留。
- 旧 `ownership-final-modern/migration-*` 等测试安装归 `backend/dist/evidence/v0.3.5/fixtures/`；散落日志归 `logs/`，JSON/Markdown/Python 原始报告归 `reports/`。其他历史打包输出归 `backend/dist/archive/legacy-packaging/`。
- 86 个顶层项搬迁，22,076 个文件独立复核哈希一致；41 个日志归档，根目录剩余日志 0。仅归档、不删除，不宣称释放磁盘空间。
- 开发版本仓 15 个历史 `source_bundle` 路径同步修正：保留原 manifest，重算 metadata_hash，content_hash/files 不变；对象/payload 不搬迁。16 个版本仓 payload 完整性复核通过（15 个历史 + 当前）。
- 本地索引：`backend/dist/README.md`、`backend/dist/RELEASES.json`。原始搬迁清单、逐项进度、源索引备份与复核结果：`backend/artifacts/dist-layout-20261130/`。
- 工具与版本仓专项回归 70 passed；1 条既有第三方弃用警告。PowerShell 4 个脚本语法解析通过，新增 Python 文件定向 lint 通过。此次没有重新编译 Runtime/GUI，也不扩大此前真实业务验收结论。
- 历史候选/测试安装可能包含旧绝对路径，只留作回滚证据；不能直接启动，需按清单恢复完整旧布局或建立新的隔离验收环境。

详细目录规则：`docs/development/JEV-RELEASE-LAYOUT.md`。完整回迁应停止占用、核对新路径哈希、确认原路径未被占用，再反向搬迁；版本仓 manifest 使用本次备份与目录对应恢复，不覆盖后续新增数据。
