# 物料组父级与任务关联字段检查、修复记录

日期：2026-11-28

## 1. 结论

本次检查的是实际运行在8766的 release-20261128-080936，不是旧包或候选快照。已读取当前12条任务、来源字段类型以及绑定金蝶账套的只读目标字段目录。

确认用户反馈成立：物料组任务原版本13只有 FNumber、FName、GroupFieldKey 三条映射，没有 FParentId；目标适配器本身支持父级字段，但该字段属于可选目录项，不会由编辑器的“补必填字段”自动补出。此前2026-11-25的修复脚本尚未应用到运行配置。当前YP已具备 kdCode2 bigint，具备应用条件。

**修复已直接保存到当前运行服务，无需新包、无需重启。** 修改三条任务，其余九条逐项核对未改变。未向金蝶执行Save/Submit/Audit/GroupSave，未修改来源业务数据。

## 2. 已完成修复

### 物料组（YP）：版本13 → 15，仍启用

- 新增 `FParentId`：`pmgID` 为NULL、空字符串或纯空白时传整数0；有上级时取本行 `WMMG.kdCode2`。
- 不使用本行 `kdCode` 充当上级内码；本轮也不增加 `GroupPkId`，避免把当前组更新身份和父级身份混为一谈。
- 保留原 `ReportStatus=1` 筛选，附加可见的父级有效性条件：子级必须有正的父级内码，且不能自指父级。
- 缺少/为0的父级内码、自指父级会被筛选掉，不再把这些子级按顶级组发送。预览若无记录，应先检查该条件及父级内码回填。
- 补入既有约定的 `FDescription <- WMMG.rem`。
- 未新增自关联、未改变业务编码、来源身份、账套、动作链。依旧使用分组保存，而非物料Submit/Audit。
- 保存变更与恢复原启用状态各产生一个版本；页面已实见版本15及父级表达式。

### 物料（YP）：版本23 → 24，仍停用

- `groups.mgCode -> Model.FMaterialGroup.FNumber` 本来已存在，不重复创建映射。
- 当前账套明确要求该字段必填，但保存映射仍标记为可空；现仅将该映射的 `required` 改为true。
- 合成预览确认：分组关联为空时报告 `目标 Model.FMaterialGroup.FNumber：必填值为空`，不产生待投递文档。
- 未改分组JOIN、表达式、其他单位来源、数量或价格规则。

### 单位同步：版本9 → 10，仍停用

原任务的所属计量组引用已存在，但换算子实体缺少5项。基于既有确认契约和本次真实来源类型核验，只补缺失字段：

| 目标字段（Model.SubHeadEntity下） | 来源/规则 |
|---|---|
| FConvertType | UNITTABLE.ConverType：固定=0，浮动=1，未知值拒绝 |
| FCurrentUnitId.FNumber | UNITTABLE.UnitID |
| FDestUnitId.FNumber | UNITTABLE.UnitID2 |
| FConvertDenominator | UNITTABLE.convertD |
| FConvertNumerator | UNITTABLE.convertN |

同时替换过时的目标字段目录快照，保证编辑器能看到这些字段。没有强行添加固定比例，没有修改精度、基准单位标记、原筛选或来源实体，没有将停用任务启用。

## 3. 全任务审计结果

“通过”指来源/映射/目标结构的管理面校验通过，不代表已经完成真实业务投递。

| 任务 | 配置版本 | 最终状态 | 配置校验 | 本次动作 |
|---|---|---|---|---|
| Apifox联调测试-供应商 | 15 → 15 | 停用 | 通过 | 未修改 |
| 物料（YP） | 23 → 24 | 停用 | 通过 | 定向修复 |
| 物料组（YP） | 13 → 15 | 启用 | 通过 | 定向修复 |
| 领料（RTID106，其他出库） | 20 → 20 | 停用 | 通过 | 未修改 |
| 生产退料（RTID223，其他入库） | 21 → 21 | 停用 | 通过 | 未修改 |
| 采购入库（YP） | 20 → 20 | 停用 | 通过 | 未修改 |
| 采购订单（YP） | 19 → 19 | 停用 | 通过 | 未修改 |
| 采购退货（YP） | 19 → 19 | 停用 | 通过 | 未修改 |
| 供应商（YP） | 19 → 19 | 启用 | 通过 | 未修改 |
| YP→hf-yp 单位同步 | 9 → 10 | 停用 | 通过 | 定向修复 |
| YP→hf-yp 计量组同步 | 14 → 14 | 启用 | 通过 | 未修改 |
| YP→hf-yp 仓库同步 | 10 → 10 | 启用 | 通过 | 未修改 |

- 当前12条任务全部通过管理面配置校验；不据此推断所有真实数据值均正确。
- 计量组的基准单位、单位的所属计量组、物料的分组引用均已核对；在本次已适配目标字段范围内，没有发现第二条同样漏掉父级字段的层级任务。
- 物料条码子表的“条码类型/条码单位”是出现条码明细行时才必填；当前任务没有该明细，不误补虚构条码行。
- 供应商、仓库及采购/库存类任务没有被盲目补入不属于其目标契约的 FParentId。

### 另行发现的旧单位来源风险（未擅自迁移）

以下6条任务仍有生效的 `.mUn` 单位来源，与仓库中已有 `WMM.UnitID` 单单位契约尚未完全对齐：

- 物料（YP）：WMM.mUn → Model.SubHeadEntity.FBaseUnitId.FNumber；WMM.mUn → Model.SubHeadEntity1.FStoreUnitID.FNumber；WMM.mUn → Model.SubHeadEntity5.FMinIssueUnitId.FNumber
- 领料（RTID106，其他出库）：IOD.mUn → Model.FEntity[].FUnitID.FNumber；IOD.mUn → Model.FEntity[].FBaseUnitId.FNumber
- 生产退料（RTID223，其他入库）：IOD.mUn → Model.FEntity[].FUnitID.FNumber
- 采购入库（YP）：IOD.mUn → Model.FInStockEntry[].FUnitID.FNumber；IOD.mUn → Model.FInStockEntry[].FPriceUnitID.FNumber；IOD.mUn → Model.FInStockEntry[].FRemainInStockUnitId.FNumber
- 采购订单（YP）：MMPOD.mUn → Model.FPOOrderEntry[].FUnitID.FNumber；MMPOD.mUn → Model.FPOOrderEntry[].FPriceUnitId.FNumber；MMPOD.mUn → Model.FPOOrderEntry[].FStockUnitID.FNumber
- 采购退货（YP）：IOD.mUn → Model.FPURMRBENTRY[].FUnitID.FNumber；IOD.mUn → Model.FPURMRBENTRY[].FPRICEUNITID.FNumber；IOD.mUn → Model.FPURMRBENTRY[].FBASEUNITID.FNumber；IOD.mUn → Model.FPURMRBENTRY[].FCarryUnitId.FNumber

这是“旧单位取值/编码语义待核验”，不是本轮已经复现的父级丢失。字段存在、结构校验通过，不等于其实际值一定是正确目标编码；本轮没有读取/核验这些业务行的单位值，也没有改变既有数量换算或业务JOIN。上述6条任务均维持停用。不能把它们标为真实业务已验收；如继续治理，应按单单位契约逐任务预览和核对，不直接把名称当编码或批量重写关系。

## 4. 验证与风险控制

- 定向测试：137 passed，1条既有Starlette/httpx弃用warning。
- 运行配置合成预览：10个场景通过，含根级、空白根级、正常子级、缺失/零父级、自指父级、固定/浮动/未知换算类型、物料分组缺失。只在本机纯映射引擎使用合成行，不读写业务数据，不冒充真实业务验收。
- 浏览器：父级分组FParentId及表达式正常显示，5/5映射已填写；无浏览器error/warn。只查看并关闭，未额外点击保存。
- SQLite完整性检查通过。与修复前备份逐表比对：只有 `kingdee_settings` 的三条任务配置变化；其余14张表不变，包括投递与集成运行记录。
- 8766服务不停止、不重启、不切换二进制；原启用状态保留。
- 每次写入前均核对当前任务与预检快照一致，并经后端校验；写入后读取实际配置验证。没有直接用SQL改运行任务。

### 修复工具读回校验的纠正

首次物料组保存实际成功，但旧修复脚本按原始请求逐字比对，未考虑服务端“映射改变后使旧确认记录失效”的正常审计归一化，因而报读回差异。随即停止写入并重新读取，确认仅预期父级/说明映射、父级筛选及服务端审计状态变化，没有重试保存。

已修复 `scripts/repair_material_group_mappings.py` 的校验：使用同一服务端归一化逻辑核对，保留对映射、筛选、启用状态、版本和其他字段漂移的拒绝；仅对无语义顺序的待确认清单排序比较。新增6项回归。未把历史确认记录重新伪造为有效，也没有回滚已成功的修复。

## 5. 已有金蝶数据与下一次业务测试

本轮不会自动更改此前已经建成顶级的金蝶分组。`kdCode2` 必须是同一目标账套中真实父级组的内码，不是父级业务编码，也不是当前组的内码。

新增层级应先确保父级已存在并取得其内码，再回填子级 `kdCode2`。对已错误落成顶级的历史组，需要先核对当前组身份及金蝶返回记录，再决定定向更正；不能盲目重复创建或批量重发。

本次没有执行真实NX→JEV→金蝶写入闭环；后续真实业务验收仍需明确区分配置修复、目标既有数据修正和事件回填。

## 6. 文件与可恢复证据

运行数据文件：
`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261128-080936\jev-workspace\sqlite.db`

审计与备份目录：
`E:\jev狗头军师\Jev-workspace\backend\artifacts\hierarchy-audit-20261128-083747`

该目录包含 `sqlite-before.db`（一致性备份）、全部任务前后快照、目标目录/来源字段快照、三项变更计划与读回、10个纯映射检查及最终存储对比。配置备份仅供本机恢复和审计，不作为公开分发数据。

物料组写入前后快照另存：
`E:\jev狗头军师\Jev-workspace\backend\artifacts\material-group-fields-20261128-083849`

可直接查看的简要证据：
- `docs/evidence/task-relations-audit-20261128.json`
- `docs/evidence/task-relations-storage-20261128.json`
- `docs/evidence/task-relations-preview-20261128.json`
- `docs/evidence/material-parent-mapping-20261128.png`

源码修改仅涉及修复脚本的读回校验和对应测试；未改服务业务执行代码。后续构建应从当前实际运行数据取新快照并保留任务配置，不再用旧来源包覆盖本轮修复。
