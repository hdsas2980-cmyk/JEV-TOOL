> 2026-11-30：用户安装布局、启动联网策略及配置职责以 `installation-config-ownership-plan-20261130.md` 为准。本文旧版对象仓/自动检查描述保留为设计历史，不作为新版用户安装合同。

# JEV 在线引导与增量发布

## 两阶段交付边界

1. `Jev.Launcher.exe` 是唯一面向用户的入口。NativeAOT 引导程序约 6 MiB，不依赖预装 .NET，不显示命令行窗口。首次运行以下载 EXE 的所在目录作为安装根目录，在该目录生成规范入口、`store`、`downloads`、`staging`、配置和安装状态，从公开 GitHub Release 下载、校验并安装完整 JEV。
2. 完整 GUI 与 Python 服务仍是独立受管进程。程序文件进入不可变 Release Store，现场配置和 `sqlite.db/cache.db` 位于稳定 profile 数据目录，更新不覆盖数据。
3. 稳定渠道同时发布完整包 `release-20261128-143214-portable.zip` 和六个组件包。首次安装可组装全部组件；后续按组件 SHA-256 复用本地下载缓存，仅下载变化组件。
4. 新版本只有在 Release Store 校验、服务启动和 `/v1/health` 通过后才写为当前版本。失败时回到上一个健康版本；清理只保留当前版本和一个回滚版本。

## 安全与运行规则

- 所有下载资产必须是 GitHub HTTPS、固定大小和 SHA-256；ZIP 拒绝绝对路径、`..`、重复路径和符号链接。
- 网络失败时只启动已安装版本，不破坏当前安装。
- 安装位置不得静默转移到 `%LOCALAPPDATA%` 等隐藏目录；GUI 服务页必须显示安装目录和稳定数据目录，并提供直接打开入口。
- `--update-server <base-url>` 可把清单和资产下载切换到镜像/内网服务器，地址持久化到安装状态；`--update-server default` 恢复 GitHub。远程服务器必须使用 HTTPS，仅回环测试允许 HTTP。
- 首次受管安装如果在启动器同目录发现既有 `sqlite.db` 或 `cache.db`，通过 SQLite 只读备份导入稳定 profile 数据目录；来源文件保持不变，导入失败不创建半成品 profile。后续版本升级始终复用 profile 数据目录，不从发布包覆盖数据库。
- 正式 profile 可以使用 8766；测试候选仍禁止占用 8766。
- GUI 不暴露候选列表或任意版本切换；回滚是更新失败时的内部恢复能力。
- SHA-256 提供完整性校验，但不独立证明发布者身份。当前发布依赖 GitHub 账号、仓库与 Release 权限；后续如配置离线发布私钥，可在同一清单协议增加签名而不改变安装布局。

## 发布资产

- `Jev.Launcher.exe`
- `release-20261128-143214-portable.zip`
- `release-20261128-143214-portable.zip.sha256`
- `release-20261128-143214-component-{core,frontend,gui,runtime-core,runtime-database,runtime-vision}.zip`
- `jev-release-manifest.json`
- `jev-release-manifest.json.sha256`
