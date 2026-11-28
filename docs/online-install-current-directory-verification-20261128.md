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
- NativeAOT Bootstrap：新增当前目录、更新源、地址安全、重定向 Range 保留和状态持久化测试；19 项通过。
- 完整包首次安装、健康失败恢复、更新失败回滚：通过。
- 六组件组装安装：通过。
- GitHub 真机续测确认：大组件经 GitHub 302 跳转后，开放范围的完整响应没有首字节，`.partial` 长期保持 0 bytes。下载器改为显式处理安全重定向、保留 Range，并按 4 MiB 有界分段续传；连续 45 秒无数据时明确失败，不再无限显示“正在下载 gui”。
- 修复后使用 GitHub 默认源完成真实首次部署，六个组件全部下载并校验，GUI 组件 76,360,470 bytes、视觉运行时组件 86,182,891 bytes 均完成，不再卡在 0 bytes。
- 使用 `--update-server http://127.0.0.1:18081/` 本机镜像完成真实首次部署：入口目录生成 `Jev.Launcher.exe`、`downloads`、`store`、`launcher.settings.json`、`bootstrap-state.json`；受管参数读取成功，返回 30 个设置项；停服后 8766 无监听。
- 已验证 `Jev.Launcher.exe --update-server default` 将持久化更新源恢复为 `null`（GitHub 默认），当前 release 身份保持不变。
- 新候选：`backend/dist/release-20261128-164843/jev-workspace`。
- 完整包名称保持：`release-20261128-143214-portable.zip`。

## 自定义下载服务器

```powershell
.\remote-Jev.Launcher.exe --update-server https://download.example.com/jev/
```

该目录需提供 `jev-release-manifest.json` 和清单中列出的同名 ZIP。地址验证通过后写入 `bootstrap-state.json`，后续直接运行规范入口继续使用该服务器。恢复 GitHub：

```powershell
.\Jev.Launcher.exe --update-server default
```

上述验证不等同于真实 NX -> JEV -> 金蝶 Save/Submit/Audit 业务验收。
