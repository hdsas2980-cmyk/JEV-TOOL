# 投递命令核查与自助解除验收 — 2026-11-28

> 本文是 2026-11-28 的历史验收记录。现行入口和路径以《JEV-集成执行退役盘点-20261212》为准；不保留本文中的旧管理路径。

## 判断与根因
不是完全取消了防重复投递保护。旧版已经支持实时证明原目标不存在后重新创建，但仍对“目标状态未知”阻止重投。本次是物料组专用分支遗漏了存在性查询：返回 not_applicable 且没有 kingdee_document_exists，导致已经删除的物料组被当成未知。

现场：物料组任务 yp-review-20261031-material_group，来源 RecordID 5400，原命令 kdx-06a3acfbc7bb471bb620cfaa8dd8a3c3，原分组内码1066662、编码1。原命令使用映射v13；当前任务发布v16启用。不能把旧命令的v13误认作当前运行版本。

2026-11-28 11:29～11:33，通过最新运行库的隔离副本，使用命令原目标连接快照对原金蝶账套只读 QueryGroupInfo 核查，结果 not_found / kingdee_document_exists=false。未调用真实 Save、GroupSave、Submit、Audit 或 NX 外部投递。

## 已实现
- 历史物料组使用分组目录核查，不再把“分组无审核状态”误当作“无法确认存在性”。普通单据仍走其原有状态查询。
- 已验证不存在的目标可自动退役旧去重指针后执行原有新建前置校验；清理本命令全部请求键/占位，而不是仅清理本次请求键。
- 集成执行 → 任务状态 → 查看记录 → **核查 / 解除**。每行按确切command_id，不再把旧行查成同来源的最新命令。
- 界面显示来源记录、原映射版本、原命令、原账套/服务/连接、目标内码/编码、实时核查、占位数量、处理原因和解除留痕。
- 已确认不存在：填写原因并勾选确认后解除。仍未知：额外输入完整命令ID，人工确认后解除，审计明确标为人工确认，状态open，不冒充系统验证。
- 目标仍存在、命令正在排队/执行时拒绝解除。不提供全局 ignore_lock，不给机器调用token开放管理解除权。
- 管理会话/CSRF保护、过期核查指纹、执行排他门闩、重复提交幂等；按钮提交前再查目标。网络异常要求重新读取，不盲重试。
- 单个事务同时退役去重键、移除本命令的请求键与占位、追加审计和解除凭据。保留原outbox正文、结果、时间；不改变任务草稿、发布版本或启停状态。
- 旧版“已退役但残留请求指针”的记录也可通过同一入口清理；已退役旧命令不能直接再次dispatch。

## 实际验收
- SQLite定向：22项命令恢复测试；与管理API联合51项通过。初轮后端全量840项通过；最终构建全量结果另记。
- 前端初轮232项通过；ESLint与Vite通过。
- 独立 SQL Server / MySQL 验收库：真实连接验证解除事务、审计失败整体回滚、重复解除幂等、执行记录查询。只增删本次qa命令，测试记录已清理，没有重置数据库、没有业务目标写入。
- 实际浏览器（18891隔离副本）：无原因拒绝、未勾选拒绝、已删除分组解除成功，刷新读回0占位/0请求键，留痕可见，无新增outbox；12任务及发布状态逐项不变。当前8766原库对应命令没有被修改。
- 人工解除使用只存在于隔离副本的合成unknown记录验证：错误命令ID拒绝，正确确认后解除，审计open / manual，未执行目标业务调用。
- 1280×720实际页面核验，处理原因、确认项与底部按钮可用；详情内容滚动，底部操作保持可见。

## 使用方法
1. 先切换到本次修复程序，再打开“集成执行”。旧程序不会凭空出现新入口。
2. 进入对应任务的“查看记录”，选择需处理的一条命令，点击“核查 / 解除”。
3. 核对原账套、目标内码/编码。自动核查为不存在时直接按确认流程解除；未知时仅在自己核实目标不存在后人工确认。
4. 解除不是重投。再次使用原Apifox/NX调用触发任务即可；来源、已发布映射、目标编码查重仍然生效。如果同编码目标已被另行创建，后续新建前置检查仍会阻止重复创建。
5. 不需改任务版本、清空历史或手工修改数据库。解除操作的原因、时间、原命令及方式可在详情和联调留痕中查看。

## 管理接口
- GET `/v1/integration/execution/tasks/{task_id}/commands/{command_id}/review`：只读核查，返回作用范围、review_token、允许的解除方式及已有凭据。
- POST `/v1/integration/execution/tasks/{task_id}/commands/{command_id}/release`：必须使用管理会话和X-JEV-CSRF，不接受NX机器token；请求字段为review_token、mode（verified_absent或manual）、reason、confirmation_command_id、confirmed_absent=true。多余字段（包括ignore_lock）拒绝。
- 成功返回released、already_released、new_dispatch_started=false、evidence_id与释放的键数量。重复提交读回原凭据，不重复审计。409表示实时目标、在途状态或核查指纹发生冲突，需要重新读取；404表示任务与命令不对应。
- 外部触发unknown_manual_review响应现在携带原command_id、source_record_id、recovery_path和界面操作指引，不只是不可操作的禁止重投文字。

## 生效与验收边界
原8766实例与GUI不擅自停止或覆盖。候选从最新运行库构建，不使用已经解除/加入合成记录的验收库。真实业务重新投递由用户执行；不会把只读目标核查、合成自动测试或本地解除冒充实际业务链路成功。

## 证据
- docs/evidence/command-recovery-source-20261128.json
- docs/evidence/command-recovery-external-storage-20261128.json
- docs/evidence/command-recovery-review-20261128.png
- docs/evidence/command-recovery-released-20261128.png
- docs/evidence/command-recovery-manual-20261128.png
- docs/evidence/command-recovery-manual-released-20261128.png
- backend/artifacts/command-recovery-backend-tests-20261128.log
- backend/artifacts/command-recovery-frontend-tests-20261128.log
- backend/artifacts/command-recovery-build-20261128.log

## 候选与最终回归（已完成）
- 修复包：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261128-113602\jev-workspace`。
- GUI启动入口：包内`JEV.vbs`；服务二进制和`GUI/Jev.Launcher.exe`均存在。启动入口沿用现有无黑色命令框方案。
- 最终构建：后端 **843 passed**，前端 **232 passed**，GUI **74 cases passed**；ESLint/Vite通过。后端仅既有Starlette/httpx弃用提示，无失败。
- 使用当前8766的release-20261128-093001最新双库，`-PreserveTaskConfiguration`；sqlite.db的14张表与cache.db的2张表逐行相同，完整性检查ok。12任务原版本、草稿、修订号与启停状态保留；没有混入隔离解除凭据和合成记录。
- 补充配置保留检查发现构建模板未继承管理员密码，因此交付前将原jev.env完整保留到候选的可写配置文件。管理员密码、JEV_API_KEY及其余参数逐项相等；只更新候选SHA256清单中jev.env对应条目，确认两个文件均为单链接可写文件，未改任何不可变/硬链接程序文件。当前运行配置未被写入。
- 最终 **732文件SHA256**全部核对；源代码指纹`8bd2675143390769b146b97c97bc757b8da31393bff9c62ec7b8ff658266f4d2`；版本仓内容指纹`f6478f2e6593272091eecb6c263145cfa6686749608402e1b49957e4bd9e1122`。
- 版本仓已登记并硬链接713个不可变文件；再次verify通过。成功构建临时目录已清理，没有再复制一套完整运行时作为版本存储。
- 最终二进制在18891隔离根：真实原账套只读核查通过；本地解除、重复提交、CSRF拒绝、多余ignore参数拒绝、历史保留、无新outbox、任务发布状态不变验证通过；正常停启后解除凭据和任务状态持久化，实际页面再次验收通过。
- 最后已正常停止18891的验收实例并关闭验收标签页。**8766仍由原release-20261128-093001运行，PID24216；原GUI PID25984。没有自动替换现用服务，也没有在原运行库替用户解除或重投。**
- 切换：在原GUI停止现用服务、退出原GUI，再运行新包JEV.vbs并启动服务。新包数据是本次构建快照；若之后旧实例又产生数据写入，切换前须再次同步最新数据，不能直接使用过期快照覆盖。
- 签名仍为unsigned，本机联调候选，不宣称生产认证或真实NX→JEV→金蝶业务闭环已经通过。

### 最终证据补充
- docs/evidence/command-recovery-bundle-20261128.json
- docs/evidence/command-recovery-binary-20261128.json
- docs/evidence/command-recovery-binary-20261128.png
- docs/evidence/command-recovery-env-20261128.json
- docs/evidence/command-recovery-final-state-20261128.json
