# JEV Launcher 数据管理交互验收（2026-11-27）

## 交付结论

数据库连接与备份不再通过通用参数列表混排。新数据管理页已按参考工具的操作闭环重构，并保持JEV现有绿色、卡片化WPF风格：

- 顶部直接显示当前运行数据库、配置目标、自动备份状态。
- “数据库连接”使用SQLite、SQL Server、MySQL三张选择卡；按数据库类型动态显示地址、端口、库名、账户、密码及MySQL专属TLS CA、`mysqldump.exe`。
- “测试连接”验证屏幕当前填写值，不要求先保存，不写入`jev.env`，也不迁移或切换运行数据库。
- “备份计划”集中显示启用状态、间隔、缓存范围、固定备份目录、上次执行、下次检查、最近结果、立即备份和计划保存。
- “运行存储与迁移”继续保留统一仓储状态、14表合同、驱动、预检、迁移、回退和备份核验，避免把连接成功误导为迁移完成。

设计与能力边界见：`E:\jev狗头军师\Jev-workspace\docs\launcher-data-ux-plan-20261127.md`。

## 参数与后端合同

- GUI与Web仍共用当前安装根目录的`jev.env`，未引入GUI私有数据库或第二套配置。
- 当前值连接测试复用`SettingsUpdate`白名单、范围、组合约束和配置修订号；空密码沿用已保存密码。
- 自动备份继续使用服务端真实合同：`JEV_BACKUP_ENABLED`、`JEV_BACKUP_INTERVAL_HOURS`、`JEV_BACKUP_INCLUDE_CACHE`。
- 备份目录仍限制在安装范围内的`backups`；首版不提供任意目录写入和自动删除历史备份，界面明确显示该边界。

## 自动回归

| 项目 | 结果 |
|---|---|
| 后端全量 | 779 passed；1条既有Starlette/httpx弃用warning |
| 前端 | 219 passed；ESLint、Vite生产构建通过 |
| Launcher合同 | 65 cases passed；未启动服务 |
| WPF Release | 0 warnings、0 errors |
| 数据管理专项 | 39 passed |

新增合同覆盖：

1. 当前填写的MSSQL/MySQL连接参数可只读测试，测试前后`jev.env`字节不变。
2. 密码框留空时测试使用已保存密码。
3. 配置修订号过期时拒绝测试，防止界面基于旧配置误判。
4. XAML合同包含连接、备份、运行迁移三个独立区域及三种数据库动态字段。

## 实际GUI验收

在最终候选的真实自包含WPF程序中完成：

- SQLite页面仅显示本机双库说明，不显示无关网络凭据。
- SQL Server页面显示数据源和登录账户，端口从通用`0`直观映射为`1433`。
- MySQL页面额外显示TLS CA与`mysqldump.exe`浏览入口。
- 1080×760窗口内标题、选择卡、输入框和主操作按钮无横向裁切；长页使用数据管理内部滚动。
- 最终候选实际执行“测试本机驱动”，返回“SQLite驱动可用；当前运行库仍为SQLite”，未保存配置。
- GUI退出后未留下Launcher进程或服务进程。

## 最终候选

- 候选：`release-20261127-170138`
- 路径：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-170138\jev-workspace`
- GUI：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-170138\jev-workspace\GUI\Jev.Launcher.exe`
- 无命令框入口：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-170138\jev-workspace\JEV.vbs`
- 来源hash：`179677a54e4e3fdc360231c88da8e5239d1d19363f815287f1e104b95eb1c4cc`
- 包内受管文件：732项，SHA-256与字节数全部核验通过。
- `sqlite.db`、`cache.db`：`PRAGMA integrity_check=ok`。
- 最终清理：无`jev-workspace.exe`、`Jev.Launcher.exe`进程；8766、8879、8892、8893、18891无监听。

本轮未切换正式8766，未连接或写入真实NX、金蝶、考勤业务库，也未重新执行已在G7闭合的MSSQL/MySQL业务迁移与回退验收。
