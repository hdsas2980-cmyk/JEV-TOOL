# JEV 根启动入口收口方案

> 历史阶段文档：当前有效方案见 `E:\jev狗头军师\Jev-workspace\docs\launcher-owned-runtime-plan-20261128.md`。新布局已将 Python 组件迁入 `Runtime\jev-runtime.exe`，并由 Launcher 管理完整生命周期。

日期：2026-11-28

## 目标

将发布包根目录的 `Jev.Launcher.exe` 收口为唯一面向用户的启动入口，同时保留现有 WPF 控制台、任务栏托盘、服务启停、开机启动、系统设置和数据管理能力。发布结构不得引入第二套业务后端，Python 仍是唯一业务执行层。

## 最终目录约定

```text
jev-workspace\
├─ Jev.Launcher.exe       唯一用户入口，Windows GUI AppHost
├─ jev-workspace.exe      后台 Python 服务组件
├─ jev.env
├─ sqlite.db
├─ cache.db
├─ GUI\
│  ├─ Jev.Launcher.dll
│  ├─ coreclr.dll
│  └─ ...
└─ Set-JevProductionAcl.ps1
```

根 AppHost 直接加载 `GUI/Jev.Launcher.dll`，不是启动另一个 GUI EXE 的包装器。独立 `GUI` 依赖目录用于版本仓硬链接去重，避免 single-file 发布导致每个候选重复占用完整 .NET 运行时空间。

## 移除的用户入口

新包不再创建：

- `JEV.vbs`
- `JEV-Service.cmd`
- `JEV-Service.ps1`
- `启动服务.cmd`
- `停止服务.cmd`
- `重启服务.cmd`
- `查看状态.cmd`
- `GUI/Jev.Launcher.exe`

`Set-JevProductionAcl.ps1` 是管理员部署工具，不是日常启动入口，因此保留。

## 行为约定

1. 普通双击根 `Jev.Launcher.exe` 只打开控制台，不自动启动服务。
2. 开启“登录 Windows 后自动启动 JEV 服务”后，注册表入口使用根 `Jev.Launcher.exe --startup`；登录时自动启动当前目录服务并驻留托盘。
3. 同一安装目录再次打开 Launcher 只激活已有窗口，不创建第二个 GUI 或重复启动服务。
4. 精确匹配同一安装目录旧命令 `GUI/Jev.Launcher.exe --startup` 时自动迁移；未知命令、附加参数或显式 `--config` 不覆盖。
5. GUI 调用后台组件时使用无窗口创建；`jev-workspace.exe` 不作为用户操作入口。
6. 已登记旧版本仍允许版本仓验证历史 `JEV.vbs` 和 `GUI/Jev.Launcher.exe` 条目，但新布局必须明确拒绝这些文件。

## 验收边界

- 必须验证根 AppHost 能独立启动并识别安装根目录。
- 必须验证根 EXE 是 Windows GUI 子系统、第二次启动退出且仅保留一个 GUI。
- 必须验证 `--startup` 能在隔离端口启动服务、工作台可访问、无可见命令窗口，完成后停止隔离实例。
- 必须验证候选无旧 VBS/CMD/GUI 内 EXE，源环境、双库、任务配置、全文件哈希和版本仓登记一致。
- 不切换正式 8766，不执行真实 NX 或金蝶 Save/Submit/Audit。
