# JEV 根启动入口验证记录

> 历史候选验证：当前候选和最终结论见 `E:\jev狗头军师\Jev-workspace\docs\launcher-owned-runtime-verification-20261128.md`。

日期：2026-11-28

## 交付结论

已生成并核验候选：

`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261128-135350\jev-workspace`

唯一面向用户的启动入口为：

`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261128-135350\jev-workspace\Jev.Launcher.exe`

候选身份：

- release：`release-20261128-135350`
- launcher layout：`root-apphost-v1`
- source hash：`d42fcfa10bf5381478f28a6f99de29dfd5d100d895821f9b33b88808946c722e`
- release-store content hash：`4a03f2d01acffe26dc5e7b7513cae0abd2718c3b8d35773138acb7d0a3753ccb`
- 签名状态：unsigned，本机联调候选

## 布局核验

- 根 `Jev.Launcher.exe`：存在，182272 bytes。
- `GUI/Jev.Launcher.dll` 和自包含 .NET 运行时：存在；GUI 目录逻辑大小 179900065 bytes。
- `jev-workspace.exe`：保留为后台服务组件。
- `JEV.vbs`：不存在。
- `GUI/Jev.Launcher.exe`：不存在。
- 用户服务 CMD/PS1 入口：不存在。
- 根目录只保留管理员部署工具 `Set-JevProductionAcl.ps1`。

## 自动化回归

- WPF Launcher：86 passed，未启动服务。
- 前端：276 passed；ESLint 与 Vite production build 通过。
- 后端：843 passed，1 条 Starlette/httpx2 弃用警告，无失败。
- 定向发布/桌面回归：55 passed。
- 桌面设置定向回归：14 passed。
- Python 发布验证脚本编译通过。

## 根 AppHost 冒烟

在临时空包目录发布根 AppHost（验收后已清理）：

`E:\jev狗头军师\Jev-workspace\backend\build\launcher-root-smoke-20261128-134739`

结果：

- 根 Launcher 成功加载 `GUI/Jev.Launcher.dll`。
- 进程路径就是根 `Jev.Launcher.exe`，没有第二个 GUI EXE。
- PE Subsystem 为 2（Windows GUI），不会附带控制台窗口。
- 普通启动未自动启动 `jev-workspace.exe`。
- 第二次启动立即退出，首个 GUI PID 保持不变。

## 隔离运行验收

从候选复制隔离运行目录（验收后已清理）：

`E:\jev狗头军师\Jev-workspace\backend\build\launcher-isolation-20261128-135839`

隔离端口：18894。

结果：

- 使用根 `Jev.Launcher.exe --startup` 隐藏启动。
- Launcher 自动启动同一隔离目录的 `jev-workspace.exe`。
- `http://127.0.0.1:18894/` 返回 HTTP 200 且包含页面标题。
- 再次启动根 Launcher 后第二进程退出，仍只有一个 GUI。
- 服务进程和 conhost 的 `MainWindowHandle` 均为 0，没有可见黑色命令窗口。
- 使用同一隔离目录控制命令正常停止服务。
- 验收结束后 18894 无监听，隔离 GUI 和服务均已退出。

## 数据与版本核验

来源正式运行根：

`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261128-093001\jev-workspace`

核验结果：

- `jev.env` 字节一致，管理员/API Key 等运行配置未改写。
- `sqlite.db` 与 `cache.db` integrity_check 均为 ok。
- 双库表结构和全部记录逐表一致。
- 12 个集成任务保留，包含发布版本、启用状态和草稿状态。
- 全文件清单核验 725 项。
- 版本仓验证通过：712 个不可变文件，已完成硬链接去重。
- 详细证据：`E:\jev狗头军师\Jev-workspace\docs\evidence\launcher-root-entry-bundle-20261128.json`。

## 未越界事项

- 未切换或启动正式 8766；验收结束时 8766 与 18894 均无监听。
- 未修改已登记旧候选的共享程序文件。
- 未执行真实 NX 或金蝶 Save/Submit/Audit。
- 候选尚未代码签名，不等于生产部署完成。
