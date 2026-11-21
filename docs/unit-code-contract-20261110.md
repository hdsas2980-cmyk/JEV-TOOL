# NX 单位/计量组字段契约（2026-11-10）

## 已确认的来源字段含义

| 来源表 | 字段 | 业务含义 | 备注 |
|---|---|---|---|
| `UNITTABLE` | `UnitGroupID` | 计量组 ID | 关联 `UNITGROUP.uGroupID`；不是金蝶内码 |
| `UNITTABLE` | `UnitID` | 当前单位编码 | 直接作为单位任务当前单位和目标单位编码 |
| `UNITTABLE` | `UnitID2` | 目标基准单位编码 | 直接作为 `FDestUnitId.FNumber`，不再通过 `UNITGROUP` 推导 |
| `UNITTABLE` | `UnitAcc` | 单位精度 | 直接作为 `Model.FPrecision` |
| `UNITTABLE` | `convertD` / `convertN` | 换算分母 / 分子 | 直接回填单位换算子实体 |
| `UNITTABLE` | `ConverType` | 换算类型 | `固定=0`、`浮动=1`，未知值失败关闭 |

`UNITGROUP` 仍由独立的计量组任务维护，但不属于当前单位任务的来源查询；单位任务只读取 `UNITTABLE`。因此不再添加 `UNITTABLE.UnitID<>UNITGROUP.UnitID` 条件，该条件会错误排除基准单位行。

当前来源任务筛选仍应由表达式完成，已确认的单位任务条件是：

```text
UNITTABLE.RTID = 256
UNITTABLE.ReportStatus = 1
```

`ReportStatus=1` 只能存在于任务筛选条件，不能写死进执行代码。

## 目前不能臆定的目标绑定

上述 `kdCode` 是 NX 保存的金蝶内码，但在真正调用 `BD_UNITGROUP` / `BD_UNIT` Save 接口时，已确认：`FID` 就是金蝶内码字段。`kdCode` 是 NX 保存的金蝶内码；目标接口若要求引用编码则传 `FNumber`，若要求内码则传 `FID`，不能把两者混为一谈。因此本轮没有把 `kdCode` 直接硬编码成目标字段，也没有用名称条件取值猜测。

已确认的目标目录：

- 计量组：`FormId=BD_UNITGROUP`
- 计量单位：`FormId=BD_UNIT`
- 仓库：`FormId=BD_STOCK`

## 当前状态

单位任务的来源字段已按当前 YP 表修正为单表 `UNITTABLE`，目标基准单位直接取 `UnitID2`，精度直接取 `UnitAcc`。任务仍需通过真实 Save/Submit/Audit 逐项测试；历史导入数据不作为新数据测试的正确性依据。
