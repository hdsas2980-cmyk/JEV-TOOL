# 生产入库、销售出库：目标侧只读探测（2026-12-07）

> 历史记录：生产入库路径及末尾重投策略已被 [2026-12-14 复核结论](JEV-PRODUCTION-IN-SALES-OUT-TARGET-PROBE-20261214.md) 替代。实际使用简单生产入库 SP_InStock；不得按本文的旧 PRD_INSTOCK 路径或重复请求策略配置。

## 范围与证据

用户要求先做目标侧探测，来源生产入库/销售出库尚未补齐；本轮不创建、发布、启用新任务，不执行Save/Submit/Audit，不以其他入库/其他出库替代目标业务。
使用已授权测试账套的administrator登录，传输保护为readonly，读取QueryBusinessInfo、BOS_BillType、有限ExecuteBillQuery和View。原始账套/单号/数据只在私有`backend/dist/evidence/v0.3.9-release/`保留，不上传。

## 探测结果

|项目|生产入库|销售出库|
|---|---|---|
|业务对象|PRD_INSTOCK|SAL_OUTSTOCK|
|原始表单字段|100|282|
|投影目录项（含实体主键）|103|289|
|表单业务必录标记|16|13|
|已审核样本查询|0条|限3条，取得3条|
|样本View|暂无样本可回读|1条回读成功|
|写权限/保存审核|未测试|未测试|

这些数量是原始元数据与投影结果，不是要求来源填满103/289项。表单必录不等于API必须传入，尤其未参与子实体不应强加字段。

### 生产入库 PRD_INSTOCK

- 结构：FBillHead25字段、FEntity70字段、序列号子分录5字段。
- 单据类型目录：SCRKD01_SYS“汇报入库”、SCRKD02_SYS“生产入库”，均已审核启用。表单默认内码指向后者；将来应按真实业务选择编码，而不是把默认内码传作FNumber。
- 关注主表：FBillNo、FDate、FPrdOrgId、FBillType、FStockOrgId、FOwnerId0。
- 关注分录：FMaterialId、FInStockType、FUnitID、FBaseUnitId、FRealQty、FStockId、FStockStatusId、货主/保管者及FMoBillNo。
- 入库类型枚举：1合格品、2不合格品、3报废品、5返工品；当前表单默认1，不等于已证明API省略时默认正确。
- FMoBillNo存在，MustInput=1且界面隐藏。仅能确认目标表单/业务要求，不能单凭此证明API必须手填，或要求NX伪造金蝶生产订单编号。要核实对应单据类型下生产订单/汇报来源、来源行关联、无订单入库是否受许可。
- FRealQty虽然表单MustInput=0，业务实收数量仍须正确映射；不能用“只获取必填字段”把它漏掉。
- FPrice为成本价且界面锁定，不从采购单价猜填。后续按目标生产成本规则回读，不把入库成功等同成本核算闭环。
- 当前账户的无筛选/已审核有限查询均未返回生产入库样本。此结果不代表系统不支持或管理员无写权限；必须以后续授权新单实测。

### 销售出库 SAL_OUTSTOCK

- 结构含主表、财务子表头、库存分录、税明细、序列号及物流跟踪等子实体；仅参与的业务实体要求映射。
- 单据类型目录取得8项：标准XSCKD01_SYS、寄售02、零售03、分销购销04、VMI05、现销06、B2C07、直运08。实际已审核样本使用标准类型。
- 关注主表：FBillNo、FDate、FSaleOrgId、FStockOrgId、FCustomerID、FBillTypeID。
- 财务子表头：SubHeadEntity.FSettleOrgID、FSettleCurrID，具体结算/收款规则以后续业务确认。
- 关注分录：FMaterialID、FUnitID、FBaseUnitID、FRealQty、仓库/库存状态、货主、FPrice/FTaxPrice/税率；单位必须按来源UnitID关联，不按显示名或1:1推断角色。
- 已审核样本View回读了客户、库存/基本单位、实发数量、未税/含税价；源单号FSrcBillNo为空。只能说明该真实样本可存在无源单号，不代表每种销售业务都能省略上游关联。
- FCarryBillNo及FCarryBillNoType的表单必录位于物流跟踪实体，样本该实体为0行。证明“全部MustInput字段一律来源必填”会产生错误要求；不能强迫普通出库任务提供物流单号。

## 来源补齐后按现有任务流程接入

1. 只读确认NX来源表/模板RTID、主从稳定键、业务单号、日期及ReportStatus>=1资格。模板编号不猜测。
2. 明确生产订单/客户/单位/仓库/组织对应，验证UnitID→UNITTABLE键唯一与缺失；数量及价格按各目标业务角色映射。
3. 重新刷新当前目标元数据，使用真实单据类型；标明接口/条件必填、可选项和默认值证据。
4. 保存为草稿，预览字段、引用、单位、明细行数和筛选；审查后发布，不默认启用调度。
5. 新建或复制唯一来源样本；先查目标不存在，再真实网关Save/Submit/Audit，回读管理员、目标状态、数量/单位/价格/上游关联和适用下游单据。
6. 重复请求只能返回同命令无新写；真实结果纳入自动化，未完成项保留原因。

当前状态：目标探测完成，来源及业务关联待补齐；不是生产入库/销售出库任务已交付。
