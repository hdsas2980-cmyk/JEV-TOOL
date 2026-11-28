# JEV 在线安装当前目录整改与验证

日期：2026-11-28

## 问题与结论

真机将 `remote-Jev.Launcher.exe` 复制到新目录后，旧版虽然完成下载和启动，但组件固定进入 `%LOCALAPPDATA%\JEV`，用户目录仍只看到原始 EXE；受管安装的 GUI 还错误拒绝参数编辑。

本次改为：引导程序以自身完整路径定位安装根目录。若入口位于 `D:\jev-tool\remote-Jev.Launcher.exe`，则规范入口、`store`、`downloads`、`staging`、`launcher.settings.json` 和 `bootstrap-state.json` 均生成在 `D:\jev-tool`。受管程序与稳定数据仍分别位于 `store\releases` 和 `store\profiles\production\data`，升级不覆盖配置和数据库。

## 代码与界面

- `launcher/Jev.Bootstrap/InstallLayout.cs`：新增按当前 EXE 绝对路径生成布局，移除 `%LOCALAPPDATA%\JEV` 默认根目录。
- `launcher/Jev.Bootstrap/Program.cs`：在复制规范入口和执行下载前即按当前进程路径确定安装根目录。
- `launcher/Jev.Launcher/LauncherClient.cs`：受管安装参数和数据管理改用当前 profile 的稳定 `data_root`，仍执行安装绑定和清单哈希校验。
- `launcher/Jev.Launcher/MainWindow.xaml`：服务页显示安装目录、数据目录，并提供“打开安装目录”“打开数据目录”。

## 回归证据

- 前端：276 项通过。
- Python 后端：847 项通过，1 项第三方弃用警告。
- WPF Launcher：95 项通过，未启动服务。
- NativeAOT Bootstrap：12 项通过。
- 完整包首次安装、健康失败恢复、更新失败回滚：通过。
- 六组件组装安装：通过。
- 新候选：`backend/dist/release-20261128-164843/jev-workspace`。
- 完整包名称保持：`release-20261128-143214-portable.zip`。

上述验证不等同于真实 NX -> JEV -> 金蝶 Save/Submit/Audit 业务验收。
