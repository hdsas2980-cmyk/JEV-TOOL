# 物料组映射与 YP 内码字段契约（2026-11-25）

## 状态与范围

本文件按用户最新命名修订，替代先前“父级自关联取 parent_group.kgCode”和 pkdCode 方案。当前完成的是源码、待应用脚本和纯测试；本机 YP 库由用户稍后更新。本次不改来源库、不保存运行任务、不向金蝶投递、不启动或切换服务、不构建候选包。

只读盘点依据为最后运行版本 release-20261125-102152 的任务数据库快照，不把它冒充当前运行服务：12 条任务、11 种业务类型。任务执行配置（映射、过滤、关联）没有旧 kgCode/pkdCode 内码引用；单位任务备注中的旧提示不属于执行引用。物料组任务仍只有 FNumber、FName、GroupFieldKey 三条映射。上一版修复尚未应用。

## 统一内码规则

- kdCode：当前来源记录所对应的目标主记录内码。目标返回的主记录 Id/FID 由 JEV 对外返回为 kingdee_fid；不得用此值代替另一对象的内码。
- kdEntryID：当前来源明细行所对应的目标分录内码。应取目标分录实际主键，不能把单据主表 FID 复制到所有明细。不同接口的字段路径和返回解析需逐个确认。
- kdCode2、kdCode3…：关联对象的目标内码；每个字段必须明确关联对象、来源关系、目标账套/组织和对应目标字段，不能只按数字猜用途。
- 用户示例 wmmg.kgCode2 按统一命名解释为 WMMG.kdCode2；不额外创建 kgCode2，也不继续引入 pkdCode。
- 来源身份仍用任务的稳定主键。内码是目标身份，不替代 RecordID 等来源身份，也不因为新增列就自动改变新增/修改策略。

| 来源字段 | 明确含义/处理 | 本次边界 |
|---|---|---|
| WMMG.kdCode | 原 kgCode 改名；当前物料组的目标内码 | 预备由 NX 接收本行 kingdee_fid；不擅自映射 GroupPkId |
| WMMG.kdCode2 | 当前物料组的上级组目标内码 | FParentId 使用本行值；不再增加 WMMG 自关联 |
| WMM.kdCode | 当前物料的目标内码 | 保留本义 |
| WMM.kdCode2 | 原 kgCode 改名，关联物料组的目标内码 | 当前物料任务仍按 groups.mgCode -> FMaterialGroup.FNumber 引用分组；不随列改名擅自改成按内码提交 |
| MMV.kdCode | 当前供应商目标内码（计划新增） | 等用户更新库及 NX 回填绑定 |
| WMWH.kdCode | 当前仓库目标内码（计划新增） | 同上 |
| IO.kdCode | 当前业务单据目标主表内码（计划新增） | 同上；不能把 StockID 当作该内码 |
| MMPOD.kdEntryID | 当前采购订单明细的目标分录内码（计划新增） | 来源行键 POID；JEV 逐行返回能力待补 |
| IOD.kdEntryID | 当前 IO 明细的目标分录内码（计划新增） | 来源行键 IOID；JEV 逐行返回能力待补 |
| MMIOD.kdEntryID | 当前 MMIOD 明细的目标分录内码（计划新增） | 表存在，但现有 12 条任务未使用；关联主表、业务类型及稳定行键约束待确认 |
| MMPO.kingdeefid | 已有采购订单主表内码存储列 | 用户未要求本轮改名；不无故重复新增 MMPO.kdCode。如统一命名，需另列迁移方案 |
| UNITGROUP.kdCode / UNITTABLE.kdCode | 已有计量组/单位目标内码列 | 保留，不作为 FNumber 单位编码 |

上述字段是否已部署、具体类型和约束，必须以用户更新后的库结构复检为准。2026-11-25 本轮只读查到 MMIOD 存在，含 RecordID、IOID（nvarchar，非空）、UnitID，尚无 kdEntryID；未扫描历史业务数据、未验证 IOID 唯一性，不能据非空推断它就是可靠的唯一键。当前蓝图和任务用的是 IOD，不能未经业务确认就切换成 MMIOD。

## 物料组待应用修复

1. FDescription <- WMMG.rem，文本保留原值；可选空值按现有引擎转 null。
2. FParentId 取当前行 WMMG.kdCode2。pmgID 为 NULL/空/纯空白时沿用根级规则传整数 0；指定父级时要求 kdCode2 为正数，且 pmgID 不等于 mgID。当前行 kdCode 不参与父级取值，也不自动写入 GroupPkId。
3. 保留原筛选，附加普通、可见的父级有效性筛选。未回填父级内码的子级不被默认为根级；该筛选不是新增的全局投递限制或历史去重规则。新增层级应先保存父级并取得其 FID，再填入子级 kdCode2。
4. 本轮脚本要求 kdCode2 是 int/bigint/numeric/decimal，mgID/pmgID 是同类型文本键；非整数值由现有整数目标校验拒绝。若更新后的字段为文本，先核对并补显式转换，不静默强转。缺新字段明确提示先更新 YP，不回退 kgCode、kgCode2 或 pkdCode。
5. 不增加来源实体或关联；不覆盖已有明确的自定义父级映射，不删除用户已有关联。若旧配置仍含旧内码字段的映射/筛选/关联，则报错要求定向迁移，不能冒充新方案已修复。旧脚本并未应用，因此本轮不需要删除运行中的旧自关联。
6. 不变更 Save 动作链、已有三条映射、其他任务、API Key、自动登录配置或 dist 发布逻辑；本说明仅在源码 docs 中，不复制到发布目录。

## 应用与回滚

权威源码目录：E:\jev狗头军师\Jev-workspace。

```powershell
.\backend\.venv\Scripts\python.exe scripts/repair_material_group_mappings.py
.\backend\.venv\Scripts\python.exe scripts/repair_material_group_mappings.py --apply
.\backend\.venv\Scripts\python.exe scripts/repair_material_group_mappings.py --restore <本次备份目录>
```

默认只读校验；仅 --apply 才保存任务配置。管理接口必须可用且会话已认证。应用前重新获取任务版本和实时 WMMG 结构，备份本任务及全部任务，按 API 版本保存并恢复原启用状态，然后回读对比其他任务未变。备份位于 backend/artifacts/material-group-fields-<时间>/，不含 Cookie 或 API Key。写入结果不确定时不自动重试。

--restore 仅当当前任务仍与本次 after.json 完全相同时恢复 before.json，拒绝覆盖用户后续修改；恢复形成新的配置版本，不倒退版本号。源码节点为 checkpoint/20261125-identity-fields-before 与 checkpoint/20261125-identity-fields-ready。不要对有其他任务未提交修改的工作区执行全局硬回滚。

## 测试与待办

- 本次定向回归：test_material_group_mapping_repair.py、test_target_query.py、test_dual_token_and_audit.py 合计 94 passed；1 项既有 Starlette/httpx 弃用提醒。
- 用旧包 v13 任务快照和实时 WMMG 结构只读校验：当前 kdCode2 尚不满足脚本要求，因此未应用。仅模拟新结构（kgCode 改名 kdCode、kdCode2 为 bigint）时，编译校验通过：3 -> 5 条映射，保持 1 个来源实体、0 个关联，保留原筛选并附加 1 条父级条件，重复修复无变更。该模拟不证明用户更新后的实际字段类型。
- 覆盖：只增缺失映射、幂等、单表 kdCode2 取父级、当前 kdCode 不串用、根级 0、父级未就绪/自指筛选、保留已有筛选/关联/自定义映射、新字段缺失/类型不兼容/旧字段引用拒绝，以及现有外部主表结果契约。
- 原先 77 passed 是旧 kgCode 自关联方案的历史结果，不作为新契约验收证据。纯测试不代表运行映射已应用，也不代表真实金蝶 Save 或 NX 回填验收完成。
- 更新本机库后：复检新列、类型、主明细关系和行键 -> 对现有任务做 dry-run -> 经确认应用物料组映射 -> 使用新填报数据联调。不用历史导入数据做业务正确性验收。
- 当前 JEV 外部结果包括 task_id、record_id、kingdee_fid、kingdee_save_status，nx_writeback_persisted=false。NX 应核对任务/行身份及保存成功后写入当前主表 kdCode；JEV 没有在此变更中获得直写 YP 的权限。
- 明细闭环尚未实现：现有客户端只抽取主记录 Id/FID，对外尚无“来源稳定明细行键 -> 目标分录主键”的逐行结果。需要后续补目标返回/查询、可靠行关联、返回契约和 NX 回填绑定，不能按行顺序、物料编码或主表 RecordID 盲配。
