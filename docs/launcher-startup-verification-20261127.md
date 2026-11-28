# JEV Launcher 登录自启动验收（2026-11-27）

## 交付结论

GUI已增加当前用户登录自启动能力；启用后，Windows登录会静默启动当前JEV服务并使控制台驻留托盘。

- 服务页可直接启用或关闭登录自启动，并显示当前状态。
- Windows登录后Launcher以`--startup`静默运行并驻留托盘。
- Launcher先核对绑定实例，只在`stopped`状态调用既有受控启动流程；已运行时不重复启动，漂移、端口冲突或未知状态时不盲目重试。
- 静默实例已存在时，普通启动只唤醒已有窗口，不创建第二个Launcher进程。
- 注册表使用HKCU，不需要管理员权限；关闭后对应值立即删除。

方案边界见：`E:\jev狗头军师\Jev-workspace\docs\launcher-startup-plan-20261127.md`。

## 自动回归

| 项目 | 结果 |
|---|---|
| 后端全量 | 780 passed |
| 前端 | 219 passed |
| Launcher合同 | 74 cases passed；未启动服务 |
| WPF Release | 0 warnings、0 errors |
| 包内清单 | 732项文件SHA-256与字节数全部通过 |
| 数据库完整性 | `sqlite.db`、`cache.db`的`integrity_check`与`quick_check`均为`ok` |

新增合同覆盖：

1. 自启动命令使用当前Launcher绝对路径并正确加引号。
2. 显式配置文件路径被保留到登录启动命令。
3. `--startup`与`--config`参数顺序兼容，未知参数被拒绝。
4. 服务页存在明确的“登录 Windows 后自动启动 JEV 服务”控件和托盘说明。
5. 后端静态合同确认HKCU注册位置、单实例唤醒分支和UI边界存在。

## 真实GUI验收

在最终自包含WPF候选中完成：

1. 直接执行`Jev.Launcher.exe --startup`后，Launcher进程存在且未出现可见JEV窗口。
2. Launcher自动核对并启动当前绑定的`jev-workspace.exe`，配置端口达到监听状态。
3. 静默实例存在时普通启动GUI，原进程窗口被唤醒，Launcher进程数仍为一。
4. 服务页在1080×760窗口中完整显示复选框、说明和启用状态，无裁切。
5. 实际点击启用后，GUI提示下次登录自动启动JEV服务并驻留托盘；注册表命令为：
   `"E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-174246\jev-workspace\GUI\Jev.Launcher.exe" --startup`
6. 实际点击关闭后，页面状态恢复为`未启用 · 需手动启动服务`，注册表`JEV Launcher`值已删除。

## 最终候选

- 候选：`release-20261127-174246`
- 路径：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-174246\jev-workspace`
- GUI：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-174246\jev-workspace\GUI\Jev.Launcher.exe`
- 无命令框入口：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-174246\jev-workspace\JEV.vbs`
- 来源hash：`81a26b51a9f61498f7a395fb7a80f710846174cf57a108ea8af166fd0434d534`
- 发布边界：development本机候选、unsigned、未切换正式8766、未执行真实NX/金蝶写入。

## 最终清理

- 当前用户注册表中无`JEV Launcher`测试自启动值。
- 无`Jev.Launcher.exe`、`jev-workspace.exe`进程。
- 8766、8879、8892、8893、18891均无监听。
