# JEV Launcher 敏感参数内联显示验收（2026-11-27）
## 交付结论

敏感参数查看已改为原输入框内联切换，不再弹安全确认框或独立明文窗口。

- 通用参数卡改为标题、参数键、帮助文字在上，输入区在下。
- secret输入框右侧统一使用“显示 / 隐藏”按钮。
- 数据管理页数据库密码使用同一交互。
- 新输入值在显示、隐藏之间保持；已保存值仅查看且未编辑时仍按“留空不修改”处理。
- 30秒超时、窗口失焦、页面切换和收起托盘会清除明文控件并恢复遮盖。

方案边界见：`E:\jev狗头军师\Jev-workspace\docs\launcher-inline-secret-plan-20261127.md`。

## 自动回归

| 项目 | 结果 |
|---|---|
| 后端全量 | 779 passed；1条既有Starlette/httpx弃用warning |
| 前端 | 219 passed；ESLint、Vite生产构建通过 |
| Launcher合同 | 69 cases passed；未启动服务 |
| WPF Release | 0 warnings、0 errors |
| 包内清单 | 732项文件SHA-256与字节数全部通过 |
| 数据库完整性 | `sqlite.db`、`cache.db`均为`PRAGMA integrity_check=ok` |

新增合同覆盖：

1. 通用设置不再使用标题左、输入框右的两列布局。
2. 旧“查看已保存值”和弹窗式明文合同已移除。
3. 通用参数与数据库密码均存在原位显示/隐藏控件。
4. 30秒及主窗口失焦隐藏合同存在。

## 真实GUI验收

在最终自包含WPF候选中完成：

- 接口参数页实际显示标题、参数键、帮助文字、下方全宽输入框及右侧“显示”按钮。
- 在`JEV_API_KEY`输入框使用未保存测试值验证：遮盖 -> 原位明文 -> 原位遮盖，全程无确认框、无独立窗口；测试值随后清空，未点击保存。
- 数据管理页切换SQL Server后，数据库密码标题位于输入框上方，“显示 / 隐藏”按钮位于输入框右侧。
- 数据库密码使用未保存测试值验证内联明文，并等待31秒确认自动恢复遮盖；测试值随后清空，未点击保存。
- GUI验收期间`jev.env`未保存，候选文件修改时间保持为构建时的`2026-11-27 17:33:16`。

## 最终候选

- 候选：`release-20261127-172835`
- 路径：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-172835\jev-workspace`
- GUI：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-172835\jev-workspace\GUI\Jev.Launcher.exe`
- 无命令框入口：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-172835\jev-workspace\JEV.vbs`
- 来源hash：`488d7b60bb97df152100eea191a7e244b7438869220f7e45e46987188550e8b6`
- 发布边界：development本机候选、unsigned、未切换正式8766、未执行真实NX/金蝶写入。

## 最终清理

- 无`Jev.Launcher.exe`、`jev-workspace.exe`进程。
- 8766、8879、8892、8893、18891均无监听。
- 失败构建产生的`backend\build\release-20261127-172321`临时目录已删除。
