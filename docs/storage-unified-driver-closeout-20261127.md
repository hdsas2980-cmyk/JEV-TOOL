# JEV统一数据库驱动与仓储运行路径闭合（2026-11-27）

## 准确结论

考勤服务、集成任务、网关服务的**现有SQLite核心运行仓储**已经统一进入Python驱动工厂和共享仓储/DML边界；此前遗漏的CLI、版本控制和网关数据库运行直连也已清理。当前不能表述为“MSSQL/MySQL业务运行已经一键完成”。

## 已闭合范围

- AttendanceStore通过`db_drivers.sqlite_connect`运行，人员、考勤记录、同步任务和缓存边界已接入统一SQLite仓储计划。
- KingdeeStore及`integration-config:*`任务配置通过`db_drivers.sqlite_connect`运行，并进入统一`sqlite.db`。
- GatewayStore通过`db_drivers.sqlite_connect`运行，网关对象、日志、访问策略和应用限流配置进入统一仓储边界。
- `backend/src/jev_workspace/cli.py`、`releases/controller.py`、`gateway/database.py`的运行路径不再直接调用`sqlite3.connect`。
- `backend/tests/test_data_management.py`增加源码门禁：除`db_drivers.py`外，运行源码出现新的`sqlite3.connect(`会失败。

专项回归：数据管理、版本仓和网关组合255 passed，1个既有Starlette/httpx弃用warning；本轮最终后端全量762 passed。

## 仍然保留的硬边界

- 当前可执行运行引擎仍为SQLite。
- MSSQL/MySQL仅完成统一驱动登记、schema/DML/事务离线计划和预检门禁；未执行真实业务DDL/DML、并发、迁移、切换或回退。
- 三仓储不得部分切换，也不得隐式回退SQLite；外部引擎的`selected_engine`和`fallback_engine`继续为`null`。
- 取得明确授权的专用空库并完成三仓储同引擎实库回归前，GUI和后端外部切换总闸保持关闭。

因此，“统一驱动管理和SQLite运行仓储”可以判定完成；“多数据库生产运行”仍是外部授权阶段，不能混为同一个完成项。
