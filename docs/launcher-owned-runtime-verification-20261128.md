# JEV 主程序与内部运行时整改验证
日期：2026-11-28

## 交付结论

本轮整改已完成并通过自动化、构建、包完整性和隔离生命周期测试。

- 候选版本：`release-20261128-143214`
- 候选目录：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261128-143214\jev-workspace`
- 来源快照：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261128-093001\jev-workspace`
- 隔离验收目录：`E:\jev狗头军师\Jev-workspace\backend\artifacts\launcher-owned-runtime-20261128-143736`
- Release Store 内容指纹：`366f7996c9b4d8ade5f2c9312fa334d022282bfef744178666fbe3d9b76f2e5c`

候选根目录只有 `Jev.Launcher.exe` 一个 EXE；内部服务位于 `Runtime\jev-runtime.exe`。包内不存在根 `jev-workspace.exe`、`JEV.vbs` 或 `GUI\Jev.Launcher.exe`。

## 自动化回归

| 范围 | 结果 |
|---|---:|
| 前端 Node 测试 | 276 passed |
| 前端 lint / Vite 构建 | passed，2944 modules transformed |
| Launcher 测试 | 90 passed |
| 后端 pytest | 846 passed，1 个既有 Starlette/httpx 弃用警告 |
| PowerShell 脚本语法 | `build-windows.ps1`、`package.ps1`、`build.ps1`、ACL 工具全部通过 |

Launcher 测试新增覆盖：新 Runtime 路径、禁止“仅退出 GUI”、窗口关闭提示、退出前停止服务、Job Object 绑定以及 App 退出时释放所有权。

## 包与数据完整性

- `SHA256SUMS.json` 验证 725 个文件；候选实际 726 个文件（额外文件为清单本身），总大小 446,550,238 字节。
- Release Store 验证 712 个不可变文件，并对 712 个文件执行硬链接去重。
- `BUILD-IDENTITY.json`：`launcher_layout=root-apphost-runtime-v2`、`desktop_lifecycle=launcher-owned-v1`。
- 运行配置按受控本机升级流程与来源 `jev.env` 字节一致。
- `sqlite.db` 14 个业务表、`cache.db` 2 个业务表全部结构和逐行内容一致。
- 12 个集成任务全部保留；候选构建使用 `PreserveTaskConfiguration`，未改任务配置。
- Release Store 复核：`verified=true`，`files=712`。

包级证据：`E:\jev狗头军师\Jev-workspace\docs\evidence\launcher-owned-runtime-bundle-20261128.json`。

## 隔离生命周期验收

隔离端口：18894。

1. **登录自启动**：`Jev.Launcher.exe --startup` 启动主程序和服务；Launcher 与 Runtime 均无可见控制台窗口，Runtime 实际路径为 `Runtime\jev-runtime.exe`。
2. **异常退出保护**：强制结束 Launcher 后，Job Object 自动结束 Runtime，18894 监听同步关闭。
3. **窗口关闭**：向主窗口发送关闭事件后，窗口收起；Launcher、Runtime 和 18894 监听均保持，符合“关闭窗口不是退出”的明确语义。
4. **正常退出**：通过真实界面点击“退出 JEV”并确认；Launcher 退出前正常停止 Runtime，端口关闭，`.jev-service.json` 在状态清理前已由服务正常移除，证明不是仅靠 Job Object 强杀。
5. **运行健康**：会话已认证、工作台 `ready=true`、12 个集成任务可读取、网关 1 个数据源和 1 个接口可读取、首页 HTTP 200。
6. **测试收尾**：Launcher、Runtime 全部退出；8766 与 18894 均无监听。

生命周期原始证据：

- `E:\jev狗头军师\Jev-workspace\backend\artifacts\launcher-owned-runtime-20261128-143736\lifecycle-acceptance.json`
- `E:\jev狗头军师\Jev-workspace\backend\artifacts\launcher-owned-runtime-20261128-143736\normal-exit-acceptance.json`
- `E:\jev狗头军师\Jev-workspace\backend\artifacts\launcher-owned-runtime-20261128-143736\runtime-health.json`

## 构建恢复记录

首次构建 `release-20261128-142731` 在运行依赖审计阶段发现 PyInstaller 工作目录仍按 spec 文件名生成，审计路径误写为 `jev-runtime\PYZ-00.pyz`。已修正为 `jev-workspace\PYZ-00.pyz`、补充回归断言，并删除该失败构建的 dist/build 临时目录。随后完整重建成功。

## 边界

- 候选当前为 `unsigned` 本机联调包，不等于生产签名发布。
- 本轮没有切换正式 8766，没有执行真实 NX→JEV→金蝶 Save/Submit/Audit，也没有修改真实金蝶数据。
- Linux 部署继续直接使用 Python Runtime 的服务入口；Windows WPF Launcher 和 Job Object 不进入 Linux 运行链路。
