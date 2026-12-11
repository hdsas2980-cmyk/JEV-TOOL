# 集成任务参数引用优化与旧字面量迁移登记（2026-12-11）

## 目标与硬约束

1. 表达式结构必须区分来源字段、JEV变量/目标参数引用、手工常量。当前值相同也不能合并类型。目录点选保存身份引用，不再写成带引号的常量。
2. JEV固定参数、目标枚举、目标引用、账套组织、单据类型均使用各自稳定身份。目标侧引用在每次执行预览/组装时，以当前任务绑定的连接、账套、表单及实时目录解析；缺失、重复或身份不符就停止，不回退旧缓存。每次执行按目录读取一次，映射多字段共用解析结果。
3. 来源字段交互参考 NXCELLS 表间公式：业务可读引用与物理对象列绑定分层。例如 `本报表.采购订单.采购单号` → 来源实体 `MMPO` 的 `PoNo` → SQL Server 对象 `YP.DBO.MMPO.PoNo`。JEV 当前表达式仍使用别名.字段作为任务字段身份；数据库限定名由来源连接和查询计划解析，不当作常量。
4. 用户确认旧字面量由测试脚本/测试流程写入。只把快照中能对上稳定目标/JEV目录身份的项迁为草稿参数引用；证据不足项保留为常量。迁移不修改已发布版本或启停状态，发布版本只在正常发布时递增。

## 清单来源

- 只读快照：`release-20261210-230253` 内的 `jev-workspace/sqlite.db`。
- SHA-256：`d1adc45ed4198e2555f8cb3037847e2d13eef8530ca91fe63d2a7f2cf7ed13d7`。共 13 个任务配置、77 个非空映射常量；经迁移器 dry-run 核对，75 项可准确匹配，2 项保留。
- 记录文件 `backend/artifacts/target-parameter-migration-dryrun-20261211.json` 为本清单的机器可读干跑报告；原候选 SQLite 未写入。

## 参数引用迁移清单

|任务|当前发布版本|目标字段|当前常量|迁移后参数身份|
|---|---:|---|---|---|
|apifox-test-supplier-20261107|16|Model.FFinanceInfo.FPayCurrencyId.FNumber|`PRE001`|JEV全局参数 kingdee.settle_currency_code|
|yp-review-20261031-material|27|Model.SubHeadEntity.FSuite|`0`|target.enum Model.SubHeadEntity.FSuite / 否|
|yp-review-20261031-material|27|Model.SubHeadEntity.FFeatureItem|`1`|target.enum Model.SubHeadEntity.FFeatureItem / 单选|
|yp-review-20261031-material|27|Model.SubHeadEntity1.FCurrencyId.FNumber|`PRE001`|JEV全局参数 kingdee.settle_currency_code|
|yp-review-20261031-material|27|Model.SubHeadEntity1.FUnitConvertDir|`1`|target.enum Model.SubHeadEntity1.FUnitConvertDir / 库存单位-->辅助单位|
|yp-review-20261031-material|27|Model.SubHeadEntity1.FSNGenerateTime|`1`|target.enum Model.SubHeadEntity1.FSNGenerateTime / 自动生成|
|yp-review-20261031-material|27|Model.SubHeadEntity3.FQuotaType|`1`|target.enum Model.SubHeadEntity3.FQuotaType / 顺序优先|
|yp-review-20261031-material|27|Model.SubHeadEntity4.FPlanningStrategy|`1`|target.enum Model.SubHeadEntity4.FPlanningStrategy / MRP|
|yp-review-20261031-material|27|Model.SubHeadEntity4.FOrderPolicy|`0`|target.enum Model.SubHeadEntity4.FOrderPolicy / LFL(批对批)|
|yp-review-20261031-material|27|Model.SubHeadEntity4.FOrderIntervalTimeType|`3`|target.enum Model.SubHeadEntity4.FOrderIntervalTimeType / 月|
|yp-review-20261031-material|27|Model.SubHeadEntity4.FReserveType|`1`|target.enum Model.SubHeadEntity4.FReserveType / 弱预留|
|yp-review-20261031-material|27|Model.SubHeadEntity4.FPlanOffsetTimeType|`1`|target.enum Model.SubHeadEntity4.FPlanOffsetTimeType / 天|
|yp-review-20261031-material|27|Model.SubHeadEntity5.FIssueType|`1`|target.enum Model.SubHeadEntity5.FIssueType / 直接领料|
|yp-review-20261031-material|27|Model.SubHeadEntity5.FStandHourUnitId|`3600`|target.enum Model.SubHeadEntity5.FStandHourUnitId / 秒|
|yp-review-20261031-material|27|Model.SubHeadEntity5.FBackFlushType|`1`|target.enum Model.SubHeadEntity5.FBackFlushType / 主业务单位数量|
|yp-review-20261031-material|27|Model.SubHeadEntity6.FFirstQCControlType|`0`|target.enum Model.SubHeadEntity6.FFirstQCControlType / 无|
|yp-review-20261031-material|27|Model.SubHeadEntity1.FSNManageType|`1`|target.enum Model.SubHeadEntity1.FSNManageType / 管理每个事物的序列号|
|yp-review-20261031-material|27|Model.SubHeadEntity5.FOverControlMode|`1`|target.enum Model.SubHeadEntity5.FOverControlMode / 最小发料批量|
|yp-review-20261031-other_out_stock|23|Model.FBillTypeID.FNumber|`QTCKD01_SYS`|当前账套单据类型 STK_MisDelivery / 标准其他出库单|
|yp-review-20261031-other_out_stock|23|Model.FOwnerTypeIdHead|`BD_OwnerOrg`|target.enum Model.FOwnerTypeIdHead / 业务组织|
|yp-review-20261031-other_out_stock|23|Model.FStockDirect|`GENERAL`|target.enum Model.FStockDirect / 普通|
|yp-review-20261031-other_out_stock|23|Model.FEntity[].FOwnerTypeId|`BD_OwnerOrg`|target.enum Model.FEntity[].FOwnerTypeId / 业务组织|
|yp-review-20261031-other_out_stock|23|Model.FEntity[].FKeeperTypeId|`BD_KeeperOrg`|target.enum Model.FEntity[].FKeeperTypeId / 业务组织|
|yp-review-20261031-other_out_stock|23|Model.FStockOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-other_out_stock|23|Model.FEntity[].FOwnerId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-other_out_stock|23|Model.FEntity[].FKeeperId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-other_out_stock|23|Model.FEntity[].FStockStatusId.FNumber|`KCZT01_SYS`|JEV全局参数 kingdee.stock_status_code|
|yp-review-20261031-other_out_stock|23|Model.FBizType|`0`|target.enum Model.FBizType / 物料领用|
|yp-review-20261031-production_return|24|Model.FBillTypeID.FNumber|`QTRKD01_SYS`|当前账套单据类型 STK_Miscellaneous / 标准其他入库单|
|yp-review-20261031-production_return|24|Model.FEntity[].FKeeperTypeId|`BD_KeeperOrg`|target.enum Model.FEntity[].FKEEPERTYPEID / 业务组织|
|yp-review-20261031-production_return|24|Model.FEntity[].FOwnerTypeId|`BD_OwnerOrg`|target.enum Model.FEntity[].FOWNERTYPEID / 业务组织|
|yp-review-20261031-production_return|24|Model.FStockOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-production_return|24|Model.FOwnerTypeIdHead|`BD_OwnerOrg`|target.enum Model.FOwnerTypeIdHead / 业务组织|
|yp-review-20261031-production_return|24|Model.FStockDirect|`GENERAL`|target.enum Model.FStockDirect / 普通|
|yp-review-20261031-production_return|24|Model.FEntity[].FOwnerId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-production_return|24|Model.FEntity[].FKeeperId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-production_return|24|Model.FEntity[].FStockStatusId.FNumber|`KCZT01_SYS`|JEV全局参数 kingdee.stock_status_code|
|yp-review-20261031-purchase_in_stock|24|Model.FBillTypeID.FNumber|`RKD01_SYS`|当前账套单据类型 STK_InStock / 标准采购入库|
|yp-review-20261031-purchase_in_stock|24|Model.FStockOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_in_stock|24|Model.FPurchaseOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_in_stock|24|Model.FOwnerTypeIdHead|`BD_OwnerOrg`|target.enum Model.FOwnerTypeIdHead / 业务组织|
|yp-review-20261031-purchase_in_stock|24|Model.FOwnerIdHead.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_in_stock|24|Model.FInStockFin.FSettleOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_in_stock|24|Model.FInStockFin.FSettleCurrId.FNumber|`PRE001`|JEV全局参数 kingdee.settle_currency_code|
|yp-review-20261031-purchase_in_stock|24|Model.FBusinessType|`CG`|target.enum Model.FBusinessType / 标准采购|
|yp-review-20261031-purchase_in_stock|24|Model.FInStockFin.FPriceTimePoint|`1`|target.enum Model.FInStockFin.FPriceTimePoint / 系统日期|
|yp-review-20261031-purchase_in_stock|24|Model.FInStockEntry[].FOWNERTYPEID|`BD_OwnerOrg`|target.enum Model.FInStockEntry[].FOWNERTYPEID / 业务组织|
|yp-review-20261031-purchase_in_stock|24|Model.FInStockEntry[].FOWNERID.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_in_stock|24|Model.FInStockEntry[].FStockStatusId.FNumber|`KCZT01_SYS`|JEV全局参数 kingdee.stock_status_code|
|yp-review-20261031-purchase_order|23|Model.FBillTypeID.FNumber|`CGDD01_SYS`|当前账套单据类型 PUR_PurchaseOrder / 标准采购订单|
|yp-review-20261031-purchase_order|23|Model.FBusinessType|`CG`|target.enum Model.FBusinessType / 标准采购|
|yp-review-20261031-purchase_order|23|Model.FPOOrderFinance.FPriceTimePoint|`1`|target.enum Model.FPOOrderFinance.FPriceTimePoint / 系统日期|
|yp-review-20261031-purchase_order|23|Model.FPurchaseOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_order|23|Model.FPOOrderFinance.FSettleCurrId.FNumber|`PRE001`|JEV全局参数 kingdee.settle_currency_code|
|yp-review-20261031-purchase_order|23|Model.FPOOrderEntry[].FEntrySettleOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_return|22|Model.FBillTypeID.FNumber|`TLD01_SYS`|当前账套单据类型 PUR_MRB / 标准退料单|
|yp-review-20261031-purchase_return|22|Model.FOwnerTypeIdHead|`BD_OwnerOrg`|target.enum Model.FOwnerTypeIdHead / 业务组织|
|yp-review-20261031-purchase_return|22|Model.FMRTYPE|`B`|target.enum Model.FMRTYPE / 库存退料|
|yp-review-20261031-purchase_return|22|Model.FMRMODE|`A`|target.enum Model.FMRMODE / 退料补料|
|yp-review-20261031-purchase_return|22|Model.FBusinessType|`CG`|target.enum Model.FBusinessType / 标准采购|
|yp-review-20261031-purchase_return|22|Model.FPURMRBFIN.FPRICETIMEPOINT|`1`|target.enum Model.FPURMRBFIN.FPRICETIMEPOINT / 系统日期|
|yp-review-20261031-purchase_return|22|Model.FPURMRBENTRY[].FOWNERTYPEID|`BD_OwnerOrg`|target.enum Model.FPURMRBENTRY[].FOWNERTYPEID / 业务组织|
|yp-review-20261031-purchase_return|22|Model.FStockOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_return|22|Model.FPurchaseOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_return|22|Model.FRequireOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_return|22|Model.FPURMRBFIN.FSettleOrgId.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_return|22|Model.FOwnerIdHead.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_return|22|Model.FPURMRBENTRY[].FOWNERID.FNumber|`100`|当前目标账套组织目录 Number=100（运行时重新确认存在）|
|yp-review-20261031-purchase_return|22|Model.FPURMRBFIN.FSettleCurrId.FNumber|`PRE001`|JEV全局参数 kingdee.settle_currency_code|
|yp-review-20261031-supplier|20|Model.FFinanceInfo.FPayCurrencyId.FNumber|`PRE001`|JEV全局参数 kingdee.settle_currency_code|
|yp-review-20261031-unit|12|Model.FRoundType|`1`|JEV全局参数 kingdee.round_type_code|
|yp-review-20261031-unit|12|Model.SubHeadEntity.FConvertType|`0`|target.enum Model.SubHeadEntity.FConvertType / 固定|
|yp-review-20261031-unit_group|15|Model.FRoundType|`1`|JEV全局参数 kingdee.round_type_code|
|yp-review-20261031-warehouse|11|Model.FLocListFormatter|`3`|target.enum Model.FLocListFormatter / 编码+名称|
|yp-review-20261031-warehouse|11|Model.FStockProperty|`1`|target.enum Model.FStockProperty / 普通仓库|

## 保留为常量（不自动迁移）

以下2项在候选快照中没有可用的目标动态目录身份，当前按JEV操作/协议参数保留为常量；后续仅在获得确凿目录依据后另行评估。

|任务|当前发布版本|目标字段|常量|
|---|---:|---|---|
|yp-review-20261031-material_group|17|GroupFieldKey|`FMaterialGroup`|
|yp-review-20261031-warehouse|11|Model.FStockStatusType|`0,1,2,3,4,5,6,7,8`|

## 迁移程序与安全语义

- 工具：`scripts/migrate_target_parameter_refs.py`。默认只读 dry-run；`--apply` 只允许对明确指定的 SQLite 数据库副本运行，应用前做 SQLite 在线备份，整体事务写入。
- 匹配条件为任务、字段路径、当前字面值与该任务保存的目标目录共同满足；不按值全局替换。目标枚举身份用目标字段路径+稳定显示项；组织引用用 Number 并在当前目标组织目录中重新验证；单据类型用表单+标签从当前账套目录重新解析。
- 执行前必须停用目标文件所属运行进程并对正式/候选数据库做备份。此工具保留发布配置、发布版本、状态与启停，仅将转换后的内容写入草稿并增加草稿修订；后续预览通过后再走常规发布流程。

## 验收目标与当前进度

- 已完成：文档化引用契约；实现新表达式节点和解析/求值；编辑器目录插入身份引用；预览时按当前目标绑定解析一次；实现别名修改后关联实体同步规则测试；记录旧任务候选并生成迁移 dry-run。
- 当前 dry-run 预期：11 个任务、75 个映射进入草稿；发布版本、正式发布内容和运行状态不直接覆盖；另2个常量不动。
- 回归需覆盖：同值常量/变量隔离、账套/表单切换、参数缺失/重复、目录刷新、旧任务保存、目标JSON最终值、别名改名前后 JOIN 两侧实体一致、候选迁移前后差异。
- 本轮不执行真实金蝶写入或NX联调；交付候选需与当前运行候选隔离并验证SQLite快照。

## 2026-12-11 持续推进与回归记录

- 完成了参数引用核心规则固化至 `skills/jev-integration-tasks/references/core-rules.md`，覆盖三类表达式身份、当前绑定实时解析、别名变更的关联同步、旧字面量证据门槛及仅草稿迁移。
- 针对构建流程发现迁移测试仅在仓库根目录可导入 `scripts` 的问题，已调整 `backend/tests/test_target_parameter_migration.py` 按文件位置加入仓库根目录；定向回归通过：10 passed。该修复确保标准构建从 `backend` 工作目录执行完整 pytest 时也可收集迁移测试。
- 来源别名回归位于 `frontend/tests/editor-model.test.mjs`，覆盖多 JOIN 两端同步以及映射/筛选/业务字段同步；此前完整前端测试 554 passed、0 failed，前端 lint/build 通过（仅存在既有 chunk size 提示）。
- 全量后端回归：2588 passed、87 skipped、0 failed；运行时约 448.70 秒。1 条 Starlette/httpx 弃用警告不影响结果。
- 候选 SQLite 隔离迁移副本 dry-run 二次校验为 0 项待迁移；库内 13 个任务，75 个有证据参数引用、2 个有意保留常量，迁移报告及迁移前备份在 `backend/artifacts/target-parameter-migration-isolated-v2-20261211/`。正在运行的 `release-20261210-230253` 未被修改；其运行进程继续占用 8766，因此不启动/切换另一个候选以遵守单实例约束。
- 新候选构建已使用隔离迁移库及当前候选 cache.db 启动，采用 `-PreserveTaskConfiguration -ProductionAuth -SkipReleaseStore`。待构建结束后补记候选ID、构建测试汇总、sqlite摘要与静态启动入口验证。未执行真实金蝶写入或NX联调。
- 候选构建完成：`backend/dist/candidates/release-20261211-085748/jev-workspace`（JEV 0.3.11；仅本机候选，不是公开发布）。构建完整流程二次通过：前端 554 passed/0 failed，lint/build通过；后端 2588 passed/87 skipped/0 failed；SQLite 配置契约核对 23/23 exact。
- 候选库 SHA-256：`48b6a2fee07979363dbffb8bcc2dd29e09d0fe832b7d36026f42b14890756826`，4,014,080 bytes；只读检查确认 13 个集成任务、11 个任务草稿迁移、75 个目标/JEV参数引用、2 个保留常量。
- `Runtime/jev-runtime.exe --help` 成功；`Jev.Launcher.exe`、前端、运行时、SQLite均在包内。未启动候选服务：8766仍由此前运行候选 PID 26408监听；依照单版本运行约束，未停止或并行启动任何服务。候选执行健康检查需要在用户切换至该候选后完成。
- 构建标识记录源工作树 dirty（存在本任务及此前未提交变更）；未提交 Git、未发布远程/公开包。此次输出是可审阅候选交付；真实 NX→JEV→金蝶与目标业务写入仍待用户联调。

### 最终审计补强：单据类型引用绑定校验

逐项复核解析入口时发现：枚举/引用参数的解析器会校验 profile/account/source，但单据类型虽在预览聚合入口校验，直接解析入口本身未做相同的绑定校验，且空编码可被解析为空字符串。已统一使用当前目标目录绑定校验，并增加单据类型空编码 fail-closed 与过期账套测试（定向 11 passed）。这是对“所有目标引用均跟随当前连接/账套/表单实时解析”的必要补齐。

因此本节前述 `release-20261211-085748` 是补强前候选；后续将重新执行完整回归并生成替代候选。旧候选保留作为构建审计，不作为本次最终交付。

## 最终验收结论（2026-12-11）

- 最终候选为 `backend/dist/candidates/release-20261211-091329/jev-workspace`。此前 `release-20261211-085748` 在最后审计发现单据类型解析入口校验缺口后已被新候选取代，请勿作为最终交付使用。
- 最终代码：单据类型引用解析与枚举/引用解析统一验证当前目标 profile、账套和目录来源；空单据类型编码失败关闭。新增回归验证 stale account 和空编码；目标参数/迁移定向测试 11 passed。
- 最终候选构建完整回归：前端 554 passed、lint/build通过；后端 2589 passed、87 skipped、0 failed；SQLite契约 23/23 exact。构建后 Runtime `--help` 为 exit 0。
- 最终候选 SQLite 与参数迁移库逐字节一致：SHA-256 `48b6a2fee07979363dbffb8bcc2dd29e09d0fe832b7d36026f42b14890756826`，4,014,080 bytes；13个任务、11个迁移草稿、75个类型化参数引用、2个保留常量。
- 8766仍由先前候选进程占用；为遵守单实例规则未在线启动新候选。最终候选包构建/本机只读结构验收完成，但候选在线健康检查及真实NX→JEV→金蝶业务验收明确未做。未执行Git提交或远程/公开发布。
