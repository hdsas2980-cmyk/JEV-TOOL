# 回归、证据及SQLite发布

## 回归顺序与工具

仓库根下工具（执行前读参数和边界，既有执行文件不可覆写）：

- `scripts/integration_live_regression.py`：快照、绑定/任务配置摘要、预检、外部选择器。
- `scripts/integration_regression_fixture.py`：JEV_REG_YYYYMMDD_HHMMSS隔离库、参数化写入、明确复制差异；不是NX API创建或过账。
- `scripts/integration_live_execute.py`：明确allow-target-write、host/account/username保护，JWT→真实ASGI网关→来源→目标；写前durable marker，禁止重定向/无关目标操作。不启动调度器，不假称验证了网络入口及NX事件。
- `scripts/integration_live_diagnostics.py`：引用校验、错误分类、目标字段/分组比较。
- `scripts/integration_live_verify.py`：回读身份、字段、应付价格、真实网关原命令 GET 回查；readonly传输拒绝任何意外目标写入。需显式传入已核实actor-id，不写死账户内码。
- `scripts/integration_live_recheck.py`：查询原命令绑定及目标，不重投。
- `scripts/integration_live_payable.py`：按真实来源ID/分录关联核对下游应付价格。

先基础资料与引用，再入库/出库，最后关联下游和原命令回查。目标before必须明确not_found才能称新样本；错误/超时不是不存在。未发布草稿不为凑覆盖率自动发布。新批次数据库不会使旧目标编号变新。

通过须有：预检、实际HTTP/业务操作结果、目标最终状态、已提交字段、身份范围、原来源不变、原命令 GET 回查无新写。原始execution失败保留，用新的verification文件追加复核。

## 权威数据与交付

区分四类数据库：

1. **正式私有候选数据**：用户配置、业务历史、凭据；作为批准发布基线。
2. **隔离回归数据库**：临时来源绑定、测试账号、启用状态、测试命令；不能整库覆盖正式候选。
3. **新版私有候选**：从批准正式基线备份，必须逐项比较任务版本/映射/JOIN/filters/actions/草稿；启动构建不得再跑旧迁移还原已确认规则。
4. **公开脱敏种子**：保留最新任务定义/配置，去连接秘密、私有绑定、历史及临时回归数据，默认停用并要求重新绑定/发布。不是空库，也不代表下载后可直接执行原环境任务。

构建前快照sqlite.db（使用SQLite backup考虑WAL），保留cache.db及JEV_SC.db用途边界。构建使用明确SourceDatabase与PreserveTaskConfiguration；不能按文件大小/最新mtime猜权威库。

交付核对：正式→已通过回归的任务契约（除明确隔离差异）→冻结候选→公开库→initial-data种子→完整ZIP→remote组件→下载内容。检查内容摘要而不只数量，ReportStatus>=1、225/224、UnitID关联、退货价格等已确认配置不得回退。

公开导出对未知表/配置命名空间fail closed。维护审计/命令绑定属于历史，只有明确审计后才排除；不能放行所有未知命名空间。不得把回归证据、备份、账号或业务流水发布。公开包命名`release-YYYYMMDD-HHMMSS-portable.zip`，远程目录同release-id加`-remote`；GitHub显示JEV + 版本，不覆盖旧tag。

现有安装升级必须保留用户数据库，不用公开种子静默覆盖。需要更新任务时提供有备份、版本/修订冲突检查的最小迁移，保留用户草稿及启停；不以保证“新版有数据”为由恢复旧数据或覆盖现有配置。

## 开始/恢复上下文

先核对git根、状态、AGENTS、本技能、当前状态报告、发布版本和所选sqlite库。记录本次证据目录及允许目标。历史任务/样本清单只作定位，活状态重新查询。没有凭据/授权不从公开技能猜测或搜索秘密。

## 发布/回归完成表达

分开列出源码测试通过/跳过、真实目标成功/失败、未发布排除、只读探测、目标开关未实现、NX端未验证和升级数据策略。保留回滚路径与摘要。安装/GUI正常不等于真实业务验收；公开种子正确不等于现有用户数据库已被迁移。
