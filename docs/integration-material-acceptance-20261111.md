# 集成服务 / 物料与计量组验收记录（2026-11-11）

## 本轮已落实

- `UNITGROUP` 任务筛选已改为 `UNITGROUP.RTID = 297 AND UNITGROUP.ReportStatus = 1`。
- 计量组任务预览：来源读取 34 条，匹配 34 条，未写入目标。
- 物料任务已移除创建组织/使用组织映射；目标 Save 探测证明这两个字段可由金蝶默认带入。
- 物料单位映射已固定：
  - 基本单位、库存单位、最小发料单位：`WMM.mUn`
  - 销售单位、销售计价单位、采购单位、采购计价单位：`WMM.mUn2`
- 物料目标目录已补齐并绑定实时元数据：
  - `SubHeadEntity2.FSalePriceUnitId/FSaleUnitId -> BD_UNIT`
  - `SubHeadEntity3.FPurchaseUnitId/FPurchasePriceUnitId -> BD_UNIT`
  - `SubHeadEntity5.FMinIssueUnitId -> BD_UNIT`
  - `FBarCodeEntity_CMK.FUnitId_CMK -> BD_UNIT`
- 条码类型和超额控制方式已进入“账套全局参数”受控目录，传值使用金蝶 `Value`：
  - 条码类型：`0=默认`、`1=辅助`
  - 超额控制：`1=最小发料批量`、`2=允许超发`、`3=不允许超发`、`4=按损耗率超发`
- 物料任务的 8 项业务确认已按用户确认重新绑定当前配置：待确认 0，已确认 8；任务仍停用。

## 目标目录确认

- `Model.SubHeadEntity.FErpClsID`：固定枚举，不是接口目录。实时 Value：`1=外购`、`2=自制`，另有资产、配置、费用等有效枚举。
- `Model.SubHeadEntity.FCategoryID.FNumber`：接口目录引用，`LookUpObjectFormId=BD_MATERIALCATEGORY`，不是固定枚举。
- 上述两个字段在当前物料任务仍未强行猜测或使用条件取值。

## 物理表核对

目标库实际物理表已读取：

- `T_BD_MATERIALBASE.FERPCLSID`、`FCATEGORYID`、`FBASEUNITID`
- `T_BD_MATERIALSTOCK.FSTOREUNITID`、`FCURRENCYID`、`FUNITCONVERTDIR`
- `T_BD_MATERIALSALE.FSALEUNITID`、`FSALEPRICEUNITID`
- `T_BD_MATERIALPURCHASE.FPURCHASEUNITID`、`FPURCHASEPRICEUNITID`、`FPURCHASEORGID`
- `T_BD_MATERIALPRODUCE.FOVERCONTROLMODE`、`FMINISSUEUNITID`

来源 `WMM` 当前 `ReportStatus=1` 数据中 `Barcode` 有效值为 0 条，因此没有人为创建条码明细行。目标条码实体的必填字段只在实际产生明细行时检查，不会为了满足元数据凭空生成一行。

## Save 默认值探测

在测试账套中通过金蝶 `BD_MATERIAL Save` 创建唯一探测物料，仅传入物料编码、名称、物料组；随后通过金蝶 `Delete` API 删除并核对目标表已无残留。

验证结果：

- 未传创建组织、使用组织：金蝶自动写入组织内码 1（对应当前账套组织目录编码 100）。
- 未传物料属性：金蝶自动写入 `FERPCLSID=1`。
- 未传存货类别：金蝶自动写入当前默认类别内码 237。
- 未传单位：金蝶自动带入当前默认单位内码 10101，并同步填入库存、销售、采购、最小发料等子表默认值。
- `FUnitConvertDir` 默认 1，`FOverControlMode` 实际落库为 1，其他生产/计划字段也由 Save 默认填充。

这说明“字段是否可省略”必须以真实 Save 结果为准，不能仅以 QueryBusinessInfo 的 `MustInput` 判断。由于实际业务同步不应依赖金蝶默认单位/类别，物料任务仍保留单位显式映射；组织映射已移除。

## 当前阻断

物料任务结构预检仍阻断，原因只有：

1. `Model.SubHeadEntity.FErpClsID` 必填，但 NX `WMM.mAtt` 是中文“自制/外购”，需要受控转换为金蝶 Value `2/1`；当前未使用条件取值猜测。
2. `Model.SubHeadEntity.FCategoryID.FNumber` 必填，目标是 `BD_MATERIALCATEGORY` 目录；NX 当前 `WMM.mgID/mgDesc` 是存货组 `WMMG`，不能冒充金蝶存货类别。需要确认真实对应关系或增加来源字段/主数据同步任务。

当前服务 API 返回：预检 `valid=false`，以上两项为全部错误；所有任务仍 `enabled=false`。

## 构建与运行

- 候选包：`E:\jev狗头军师\Jev-workspaceackend\distelease-20261111-082344\jev-workspace`
- 服务：`http://127.0.0.1:8766`
- 前端：41 passed，构建成功
- 后端：190 passed
- PyInstaller：成功
- 运行依赖审计：通过
- 本轮未执行正式任务投递、Submit、Audit 或 NX 事件链路。

