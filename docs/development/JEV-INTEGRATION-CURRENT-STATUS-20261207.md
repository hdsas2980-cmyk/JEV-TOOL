# 当前目标状态与剩余交付清单

> 2026-12-12 更新：正式任务每次 POST 都是新投递，取消 JEV 历史查重与人工解锁；原命令只用 GET 回查。本页 12 月 7 日的幂等回归是历史证据，不能作为当前接口契约。见 [投递规则](JEV-INTEGRATION-DISPATCH-NO-UNLOCK-20261212.md)。

更新：2026-12-07。本页只记录当前结论；前轮缺样本/待规则确认/权限未验证等旧阻断，不能继续当作本轮阻断。

## 当前结论

- 来源模板225/224替换106/223；正式资格为ReportStatus>=1。六条物料/单据任务的UnitID→UNITTABLE关联及已确认采购退货价格映射已正式发布，保留原任务启停状态。
- 本轮复制新样本，不再等待用户逐单创建。使用独立MSSQL来源库JEV_REG_20261207_160555，原YP只读；复制来源不冒充NX API/界面/审核/过账验收。
- 使用administrator对授权测试账套完成12/12已发布任务真实回归；物料组另加子组，共13次新业务投递。11个可审核对象全部Save/Submit/Audit通过，根/子组GroupSave通过。
- 13/13目标字段与真实网关幂等只读重放核验通过。11个可审核对象的创建/审核人均回读为Administrator；组操作只能证明登录身份与保存结果，不虚构其不存在的审核流程。
- 采购退货JR12071605RET / 100043关联应付AP00005825 / 188453，未税21.238938、含税24逐项一致。目标自行生成/处理应付，JEV本轮没有单独调用应付审核或Push。
- 新入库120根后，新领料11根正常审核，无忽略负库存标志；旧CK26120700003 / 235427仍B，未重投或继续审核。
- 负库存确认选项已有金蝶社区原文及WebAPI截图依据：Audit的InterationFlags支持STK_InvCheckResult。未默认启用、未实测此标志在当前账套的效果；不是允许绕过所有业务校验。
- 正式候选sqlite.db整体摘要不变，正式YP连接/目标账户/发布/启停不变。该业务回归阶段未构建或覆盖用户运行库；后续v0.3.9发布阶段见下文。

## 覆盖边界

|事项|当前状态|
|---|---|
|已发布任务真实回归|12/12通过；增加1个子分组样本，13次投递均完成字段与幂等核验|
|全部任务列表|13条中12条已发布通过，1条未发布存货组草稿无允许测试绑定，保留草稿|
|源数据自动准备|独立回归库内复制样本，记录主从键/编号/字段差异；原YP模板摘要不变|
|金蝶测试对象|保留新对象供查验；不擅自删单、反审核或回滚库存/应付|
|旧负库存失败命令|仍待明确处置，不能通过新样本成功宣称其已经恢复|
|负库存精确确认UI/任务参数|已调查并提出默认关闭方案，本轮未实现或启用|
|NX端全流程|仍需真实NX新增/审核/调用/回填联调，不由隔离来源样本替代|
|盘点|以NX为准，金蝶不做盘点作业，方案已存档；盈亏单据适配尚未实现|
|结案/关闭/关账深度适配|按用户决定挂起，不是当前回归失败|
|自动化|新增来源隔离保护、无引用误拦修复、自引用精准识别、分组专用回读、管理员身份与幂等验收；全量后端2562通过、87跳过、1弃用警告（退出码0）|

## 最新报告与证据

- 最新逐任务报告：`docs/development/JEV-NEGATIVE-STOCK-COPIED-SAMPLE-REGRESSION-20261207.md`。
- 私有证据：`backend/dist/evidence/copied-source-20261207/`，重点为fixture-manifest.json、child-fixture.json、execution-*.json、verification-final.json、safety-verification.json、target-operations.jsonl。
- 上一轮状态与迁移：`docs/development/JEV-ADMIN-ALL-TASKS-REGRESSION-20261207.md`。
- 单位角色：`docs/development/JEV-UNIT-DIRECTORY-JOIN-20261207.md`。
- 权限/库存盘点调查：`docs/development/JEV-ADMIN-PERMISSION-STOCKCOUNT-CLOSE-20261207.md`。
- NX主导盘点方案：`docs/development/JEV-NX-LED-STOCKTAKING-PLAN-20261207.md`。

历史报告保留当时结果，不把旧的=1、106/223、缺新样本、待配置发布等结论反写到当前任务。

## 后续发布与新对象（2026-12-07）

- 新版v0.3.9候选`release-20261207-164045`已构建、通过本地成品验收并发布为GitHub Latest，13任务与上述通过回归的定义逐项一致；公开包携最新脱敏sqlite.db，现有安装升级保留用户库。远端发布结果以`JEV-RELEASE-v0.3.9-20261207.md`为准。
- 生产入库PRD_INSTOCK、销售出库SAL_OUTSTOCK已完成只读目标探测；来源尚未补齐，不创建/发布/启用任务，不宣称写权限通过。后续步骤见`JEV-PRODUCTION-IN-SALES-OUT-TARGET-PROBE-20261207.md`。
- 集成任务级规则已固化到`skills/jev-integration-tasks`，覆盖跨目标流程，金蝶独立参考；仓库为唯一权威，本机skills目录为安装副本。
