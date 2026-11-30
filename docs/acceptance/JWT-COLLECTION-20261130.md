# JEV JWT 与考勤采集存储验收、升级和回滚记录

日期：2026-11-30。结论：本轮实现、自动化回归、隔离运行验收和候选交付完成；未远程发布，未替换正式程序，真实业务验收单列。

## 1. 交付节点与适用范围

- 权威源码：`E:\jev狗头军师\Jev-workspace`。
- 唯一用户入口：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261130-123413\jev-workspace\Jev.Launcher.exe`。
- 内部服务：同目录 `Runtime\jev-runtime.exe`，不是第二个用户入口。
- 候选为 development 回环配置，仍强制用户名密码登录；不含预设身份、共享密码或 `.auth` 目录。首次使用须在 GUI 设置账户。
- 候选未签名、未自动提升为生产版本。本轮没有提交、推送、创建 Git 标签或发布 GitHub 资产。
- 旧正式目录：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261130-092521\jev-workspace`，对应已有发布 v0.3.5。
- 旧来源候选：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261130-113610\jev-workspace`。
- 两个旧目录的 `sqlite.db`、`cache.db`、`jev.env`、`BUILD-IDENTITY.json` 与本轮基线逐文件哈希一致；没有用新程序启动旧目录。
- 当前源码自身产品版本仍为 0.2.0，旧正式包也使用该元数据。本轮以构建 ID 和内容指纹标识，不据此杜撰新发布版本。

## 2. 逐项需求闭合

| 用户需求 | 已落地行为 | 验收边界 |
|---|---|---|
| 标准用户名密码与 JWT | `/v1/auth/login` 返回短期 JWT，模块使用 `Authorization: Bearer`；`/v1/workspace/login` 为兼容登录别名 | 签名、claims、过期、错误密码、角色隔离、退出与重置撤销已回归 |
| 废除 API-Key 换 Token | 旧 `/v1/auth/tokens` 返回 410；旧 Key、URL Token、开发免登不再提供访问旁路 | Apifox、NX 等调用方须主动改为登录与 Bearer，不隐式兼容旧鉴权 |
| GUI 账户与部署 | 提供用户名、密码设置/重置、部署选项、JWT 有效期；取消接口参数菜单 | 旧密码不可查看；重置使管理员及网关旧 JWT 失效 |
| GUI/Web 分工 | GUI 管主机/端口/部署/账户/数据库；Web 管模块配置和采集任务 | 不重复提供两套可编辑的主机参数入口 |
| 3.1 默认采集存储评估 | 持久记录使用独立 `JEV_SC.db`；`sqlite.db` 存核心配置，`cache.db` 存人员及临时/兼容缓存 | 独立库便于备份迁移，避免清缓存误删已交付记录 |
| 3.2 外库配置与初始化 | GUI“采集”支持 SQLite/MSSQL/MySQL，连接测试、显式建库建表、状态查询、历史缓存迁入 | 初始化/配置切换要求停服并确认，不覆盖已有不兼容表 |
| 3.3 表结构 | MSSQL：`JEV_SC.dbo.DingDingAttendanceRecordTable`；MySQL：`JEV_SC.DingDingAttendanceRecordTable` | MySQL 不使用 dbo；以现用钉钉 `/attendance/list` 原始字段为准 |
| 3.4 手动和定时采集 | 两条任务路径均提交到配置的采集库；成功提交后才能完成任务 | 外库失败不静默回退 SQLite；重试写入幂等 |
| 3.5 NX 直接读取 | 记录保留原始值、毫秒时间与原始 JSON，供 NX 只读后清洗 | 不新增 NX 投递、外部考勤接口、清洗计算或业务导入导出 |

### 2.1 身份与接口契约

- 新密码使用 Argon2；兼容旧 PBKDF2 验证后升级。旧短密码仅用于迁入兼容，新设置要求 12～256 字符。
- JWT 默认 1800 秒，可配置 300～86400 秒；固定 HS256、issuer、audience，校验必需 claims。
- 身份保存在本机 `.auth/identity.json`，保存哈希及签名/撤销状态而非明文口令；Windows 签名密钥使用 DPAPI 保护。
- Web 的 JWT 保存在内存，同源 HttpOnly Cookie 用于刷新恢复；Cookie 管理写操作仍校验 CSRF，不把 Token 放入 URL 或 localStorage。
- 网关应用以 `gateway:<app-id>` 和独立密码登录，仅取得其授权范围内的网关 JWT；不能访问 OCR、集成或管理接口。
- 账户重置轮换签名密钥并撤销旧令牌；退出撤销当前 jti；服务重启不会清除撤销结果。
- 钉钉自身 access_token 不属于本轮废除的 JEV API-Key 机制。

### 2.2 采集表与数据安全

共 19 列：

- 原始字段：`id`、`recordId`、`userId`、`groupId`、`planId`、`workDate`、`checkType`、`sourceType`、`timeResult`、`locationResult`、`baseCheckTime`、`userCheckTime`、`approveId`、`procInstId`。
- 追溯字段：`recordKey`、`sourceNamespace`、`collectedAt`、`updatedAt`、`payloadJson`。

毫秒时间保留 BIGINT；未知返回字段保留在 JSON 中。不宣称现用接口提供另一接口 listRecord 才有的全部设备/定位信息。

幂等优先使用来源命名空间和原始 id/recordId，统一数字/字符串 ID；不能仅按用户和日期去重。相同记录更新原值，同日多次打卡保留。

既有表需校验列、类型、主键、空值约束及字符串容量；不通过则拒绝保存切换，不能截断或覆盖表。换引擎、主机、端口或用户名必须重新输入密码，不向新目标发送旧密码。

复用统一驱动层。默认记录库纳入备份；外库备份失败不能将整次备份报告为成功。停服等待在途采集完成再关闭存储。历史缓存迁入为显式、可重入操作，不删除原缓存。

## 3. 验收证据

证据根目录：`E:\jev狗头军师\Jev-workspace\backend\artifacts\jwt-collection-20261130`。下表文件名均相对此目录。

| 验证 | 结果 | 证据 |
|---|---:|---|
| 后端全量 | 987 passed | `candidate-build-final.log` |
| 前端测试 / lint / build | 299 passed，lint/build 通过 | `candidate-build-final.log` |
| WPF GUI 测试 | 107 passed | `candidate-build-final.log` |
| 下载器 Bootstrap | 32 passed | `bootstrap-final.log` |
| 实际打包 Runtime API | 24 checks passed | `package-api-acceptance.json` |
| 本机 MSSQL 隔离库 | 9 checks passed | `external-pipeline.json` |
| 本机 MySQL 隔离库 | 9 checks passed | `external-pipeline.json` |
| 包内 MSSQL/MySQL 驱动 | 均连接成功，配置未变 | `packaged-external-drivers.json` |
| 打包 Web | 登录、刷新恢复、重启恢复、退出通过；控制台错误 0 | `package-web-acceptance.json` |
| Web 合成采集 | 人员与记录任务完成、记录入库、返回首页和退出通过 | `web-acceptance.json` |
| GUI 生命周期 | 启动/重启通过；退出 JEV 停止服务及外壳 | `gui-restart.json`、`gui-exit.json` |
| 候选完整性 | 784 文件校验通过，2 来源/2 目标/12 任务保留 | `candidate-verification.json` |
| 源码/快照 | 367 个构建输入与候选一致，ZIP 完整性通过 | `final-source-audit.json`、`source-rollback-snapshot.json` |
| 收尾 | 无 JEV 进程，无 18773/18774 验收监听 | `final-process-audit.json` |

后端有 1 条测试依赖的 Starlette/httpx 弃用警告，未产生失败；本轮未为消除警告升级依赖。

外库实测包括连接、重复初始化、幂等写入及更新、数字/字符串 ID 等价、毫秒及 JSON 保留、手动与定时采集事务提交。使用 `JEV_SC_Acceptance_*` 临时库，运行后已确认清理；未改既有业务库。此证据不等于真实钉钉接口已验收。

API 验收包括旧认证拒绝、CSRF、合成 SQL 网关调用、网关角色禁止访问其他模块、退出撤销、本机重置撤销两类 JWT、新密码登录和含独立采集库的实际备份核验。

界面截图：`gui-account.png`、`gui-collection-mssql.png`、`gui-collection-status.png`、`gui-running.png`、`package-web.png`、`web-collection.png`。

GUI/Web 运行在隔离 `package-runtime` 数据根，使用候选程序硬链接，没有启动或改写交付候选原件。回归修复了同秒创建任务导致“最近任务”排序不稳定的问题，时间精度改为微秒并补测。

## 4. 内容身份与回滚节点

| 项目 | 值 |
|---|---|
| 构建 ID | `release-20261130-123413` |
| Git HEAD | `f99d63a8445c97cb414a1fb8e236a8b0591d6b9b` |
| 工作树 | 含本轮及此前未提交修改；Git HEAD 单独不能重建候选 |
| 构建源码 SHA256 | `edc903add66517b03b1877acc7bfccf62fec39eedefb07d337cf361410a9e84c` |
| 版本仓内容 SHA256 | `b7dbbfb599185ca4af2c400d3e9e72cd83e1121e240cfcd586f847ed4c7b15d4` |
| 核心数据库逻辑 SHA256 | `7cfaba571d258b16017511a4867ca2e69463ae005fd09be3fa21e76d41b743b1` |
| 源码快照 SHA256 | `f357589b3782ae7f496ece13a24ce5806602261e316b9dd1410cf9edcf88eaba` |

源码快照：`E:\jev狗头军师\Jev-workspace\backend\artifacts\jwt-collection-20261130\source-rollback-snapshot.zip`，1,174,706 字节，含 367 个构建输入文件及 SOURCE-STATE；不含业务库或凭据，**不是整个 Git 仓库或数据备份**。

核心库全部 15 张表的逻辑内容与来源候选一致；不仅比较文件大小或任务数量。新候选程序进入去重版本仓，保留阶段节点，不另行复制全量历史目录。

## 5. 首次使用和升级顺序

1. 退出旧实例并确认服务停止。对旧程序及完整配置/数据根作停服备份；外部数据库另作一致性备份，勿只备份 EXE。
2. 打开本页第 1 节的新候选入口。此本机候选已保留 2/2/12 配置；不要拿别的主机库覆盖本机数据，也不要把含私有配置的整个候选目录公开发布。
3. 在“账户与部署”设置用户名及新密码，确认部署、主机、端口与 JWT 时长；首次账户无共享默认密码。远程生产访问需可信 HTTPS 入口。
4. 更新 Apifox/NX 等调用方：先 `POST /v1/auth/login`，JSON 字段 `username` 和 `password`；读取 `access_token`，后续带 `Authorization: Bearer <access_token>`。到期重新登录，切勿继续使用旧 Key 换 Token 或 URL Token。
5. 默认 SQLite 可直接使用独立采集库；使用 MSSQL/MySQL 时进入 GUI“采集”：选择引擎和服务器，填写连接参数，测试连接 → 停止服务 → 确认初始化库和表 → 保存参数 → 启动服务。初始化本身不切换配置。
6. 需要历史记录时，确认目标配置已保存，停服后显式执行“迁入历史缓存”，核对行数与状态；原缓存仍保留。
7. Web 配置钉钉应用、人员范围及采集任务。先小范围手动采集并查表核对，再启用定时任务；NX 仅从约定表读取并在 NX 侧清洗。
8. 真实钉钉账号/权限/限流以及 NX 读取、实际业务正确性由真实环境继续验收。只有该边界通过后再考虑发布，不把合成验证等同业务验收。

## 6. 回滚步骤及限制

1. 从托盘选择“退出 JEV”，确认服务与壳都停止。不要在在途采集时强行替换程序或数据库。
2. 先备份新实例完整配置、`.auth`、`sqlite.db`、`cache.db`、`JEV_SC.db` 以及外部采集库，保留升级后新增数据。默认备份操作不等于已经制作完业务回滚快照。
3. 恢复完整旧程序目录及其**配对的迁移前配置/数据快照**，再启动旧入口。正式保留节点见第 1 节。不能只复制旧 EXE，也不能让旧版直接读新身份或采集数据根。
4. 新版声明 `username_password_jwt_v1`、`dingtalk_collection_store_v1`；版本控制器拒绝不支持这些能力的旧程序接管新数据。不要绕过保护原地降级。
5. 回滚旧鉴权同时意味着调用方契约要回到与旧版本匹配的配置；新旧接口不得混用。新版新增记录单独保留，后续迁回需核验而非直接覆盖旧库。
6. 源码恢复以本节内容身份和构建输入 ZIP 为证据。工作树含此前改动，禁止 `git reset --hard`、`git clean` 或清空目录作为回滚方式。

## 7. 未宣称完成的事项

- 未调用真实钉钉进行本轮业务采集；未进行 NX 只读表联调。
- 未执行真实 NX → JEV → 金蝶 Save/Submit/Audit，也未主动投递历史任务。
- 未发布远程新版本、未创建新发布标签；候选尚无代码签名。
- 旧调用方不会自动完成 JWT 升级；本次为明确的破坏性鉴权契约迁移。
- 正式切换前仍须在目标主机准备实际数据库权限、TLS/HTTPS、账户和完整回滚快照。

以上是验收边界，不是遗漏的本轮代码实施步骤。方案阶段清单、证据摘要与本记录保持一致。
