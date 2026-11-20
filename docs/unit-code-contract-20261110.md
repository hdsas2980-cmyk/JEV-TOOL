# NX 单位/计量组字段契约（2026-11-10）

## 已确认的来源字段含义

| 来源表 | 字段 | 业务含义 | 备注 |
|---|---|---|---|
| `UNITGROUP` | `uGroupID` | 计量组 ID | 来源主键；不是金蝶内码 |
| `UNITGROUP` | `kdCode` | 金蝶内码 | 只有已有/已回写记录才可能有值 |
| `UNITTABLE` | `UnitGroupID` | 计量组 ID | 关联 `UNITGROUP.uGroupID`；不是金蝶内码 |
| `UNITTABLE` | `kdCode` | 金蝶内码 | 只有已有/已回写记录才可能有值 |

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

## 阻断

单位任务当前仍停用，且旧任务快照存在 `UNITTABLE.UnitBaseName` 旧字段；实际来源字段已经是 `UNITTABLE.UnitName`。已明确目标字段语义后，后续只需在真实保存接口报文中按接口字段要求绑定 `FNumber` 或 `FID`；本轮仍不自动启用单位任务，因为旧字段快照尚未修正且尚未完成真实 Save 回执验证。
