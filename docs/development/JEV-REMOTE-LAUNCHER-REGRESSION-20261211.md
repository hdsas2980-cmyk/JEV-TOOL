# JEV v0.3.12 远程启动器修正与下载回归

## 结论

`release-20261210-185957-remote` 中的 `Jev.Launcher.exe` 确实不是在线下载器，而是完整 Electron 主程序。该文件约 238.55 MiB，来源是把候选包中的桌面主程序误传给了远程发布脚本的 `-BootstrapExe` 参数。

正确职责如下：

- 远程目录/公开 Release 根目录的 `Jev.Launcher.exe`：小体积 NativeAOT 在线引导器，只负责读取发布清单、下载组件、组装安装布局、健康检查并启动安装后的桌面主程序。
- 完整便携包内部的 `Jev.Launcher.exe`：Electron 用户主程序，负责托盘、GUI 和服务生命周期；不是下载器。
- `Runtime/jev-runtime.exe`：内部 Python 业务服务，不是用户入口。

## 本次修正

1. 版本升级为 `v0.3.12`。
2. `scripts/New-JevOnlineRelease.ps1` 增加远程启动器体积门禁：`Jev.Launcher.exe` 必须为不超过 15 MiB 的在线引导器；误传完整 Electron 程序时在写出远程目录前失败。
3. `scripts/Test-JevOnlineInstall.ps1` 增加下载文件体积校验和 8766 端口占用保护，避免把现有服务误判为首次安装成功。
4. 生成新远程发布目录：`backend/dist/release-20261211-144116-remote`。
5. 公开发布包继续携带脱敏后的 `sqlite.db`，不携带历史执行记录、凭据或运行锁文件。

## 回归结果

- Bootstrap 测试：43/43 通过。
- 发布布局测试：8/8 通过，包含“完整 Electron 主程序不得作为 Bootstrap”的失败保护。
- 后端全量测试：2592 通过，87 跳过，0 失败。
- 前端全量测试：558 通过，0 失败；lint/build 通过。
- Electron 桌面测试：75 通过，0 失败。
- 真实发布资产下载回归：8/8 资产下载成功，SHA-256、文件大小、ZIP 完整性和路径安全检查全部通过；总下载量约 552 MiB。
- 当前运行中的 JEV 服务未停止，8766 仍由现有候选占用，因此未强行执行第二个服务实例的首次启动；这不影响本次远程资产下载、组件完整性和引导器职责回归。完整安装启动仍需在没有既有 JEV 服务占用的主机上执行。

证据目录：`backend/dist/evidence/online-release-regression-20261211`。
下载详情：`download-assets/download-report.json`。
Bootstrap 产物：`bootstrap/Jev.Launcher.exe`。

## 发布约束

以后生成远程目录时必须使用独立 Bootstrap 构建输出：

`launcher/build-bootstrap.ps1 -Output <evidence>\\bootstrap`

不能使用候选包中 `jev-workspace/Jev.Launcher.exe` 作为 `-BootstrapExe`。
