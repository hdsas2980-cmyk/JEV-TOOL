# 集成服务与集成执行并行联调节点

日期：2026-11-23。状态：技术验证通过，业务验收 audit_pending。

## 本轮边界

- 恢复集成服务菜单及 API接口、来源链接、目标链接、任务列表、任务日志入口，保留原可视化编辑器。
- 集成执行不新增配置库或执行引擎，读取同一配置。补充连接名称/ID、来源数据库、全部来源表/别名/主键、目标系统/账套/类型/FormId/动作链及配置版本。
- 执行摘要使用明确字段白名单，不返回密码、SQL、完整映射或 target_options。
- 未保存业务任务、未改变启停状态、未调整 NX 联动、未调用金蝶 Save/Submit/Audit/Delete。

## 复检与修复

第一次构建发现原构建流程总会执行字段迁移，导致候选的计量组、单位、物料及部分业务任务加版并停用。此候选 release-20261123-165635 未启动、未切换到 8766，不作为本轮交付。

新增 build-windows.ps1 -PreserveTaskConfiguration，用于只改代码/UI的快照升级；跳过所有任务迁移，与 -ActivateVerifiedYPTasks 互斥。原迁移构建方式保留，未修改迁移算法。本轮以此选项构建最终包。

浏览器检查发现长字段继承通用表格截断样式，已调整来源/目标列宽与换行。中间验证包 release-20261123-165916 已正常停止，不作为最终运行节点。

## 验证证据

- 最终构建：前端 73 passed，后端 306 passed；lint/build、独立 EXE 打包、依赖审计通过。存在既有 Starlette TestClient 弃用警告。
- 构建日志：backend/build/parallel-menus-final-build.log。
- 原运行包：backend/dist/release-20261123-154243/jev-workspace。
- 最终包：backend/dist/release-20261123-170344/jev-workspace。
- 打包后逐行比对原库/候选库：集成 SQLite 9 张表、考勤 SQLite 4 张表全部一致，quick_check=ok。停服切换前再次逐行比对一致。
- JEV_API_KEY 逐值相等但未输出密钥；JEV_DEV_AUTO_LOGIN=true。无 docs 目录或额外说明 Markdown，仅根 README 和第三方许可。
- 8767 临时验证实例已正常停止；最终独立 EXE 在 127.0.0.1:8766，启动 PID 34420，ready=true，自动登录 authenticated=true。
- 两菜单 API 均返回 12 项任务（11 启用、1 停用），任务 ID/名称/版本/状态对应一致。
- 浏览器验证：双菜单、接口参考、来源/目标连接、来源详情弹窗、计量组原编辑器、执行摘要、历史执行记录、联调留痕入口可打开。未保存配置、未追加模拟业务验收结果。
- 计量组保持版本 31、启用；来源 dbo.UNITGROUP，主键 uGroupID，目标 BD_UNITGROUP，动作 Save → Submit → Audit。
- 计量组记录页存在历史记录 5145 与 4571，仅检查历史展示，未对这些历史数据进行重投或认定当前金蝶状态。
- 最终候选页面检查未捕获 warn/error 控制台日志。8766 切换后再次确认双菜单和自动登录。

## 协作与验收

用户在集成服务查看接口/来源/目标/可视化配置，并通过 NX 或 Apifox 使用新填报数据测试。反馈任务 ID、RecordID、测试结果或错误即可。

助手使用集成执行按同一任务、来源记录和当前配置版本检查历史命令、目标只读查询、失败原因与耗时，追加业务确认/问题/解决结果；区分历史成功与目标实时状态。真实重新投递按用户确认的测试范围执行，不能把只读查询称为重新执行。

本轮只验证技术与页面可用性，不代表任何新增业务单据已通过金蝶或 NX 全链路验收。

## 回滚节点

- 改动前：84e6546，checkpoint/20261123-integration-execution-final，旧候选 release-20261123-154243 保留。
- 双菜单与摘要：9b85992，checkpoint/20261123-parallel-integration-menus。
- 保留任务快照的发布选项：9420a36，checkpoint/20261123-parallel-menus-preserve-tasks。
- 最终运行代码：67faf4b，checkpoint/20261123-parallel-menus-layout。
- 回滚前先正常停止当前实例并备份最新两份 SQLite；若切换后已有业务记录，不可直接恢复旧 SQLite，否则会丢失新增记录。应保留最新数据并核对兼容性后切换旧程序。旧候选仅作程序与切换时点的快照节点。

本文只保存在源码仓库，不进入发布目录。
