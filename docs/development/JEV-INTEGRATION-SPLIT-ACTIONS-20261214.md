# NX 手动分步投递：保存、提交、撤销提交、审核、反审核

2026-12-14 · 适用于共用集成投递接口。分步模式不增加接口，也不是把任务配置改成“执行到某一步”。

## 1. NX 操作配置

沿用 `POST /g/modules/integration/executions`，原鉴权及任务定位方式不变。只增加一个可选字符串输入 `operation`，不要求调用方提供金蝶内码、表单或账套。下面示例的 `record_id` 是来源主表 RecordID。按单号定位的任务改用 `business_no`，不能同时传两项。JSON 与 Query 选一种传业务参数。

```json
{"task_id":"yp-review-20261031-purchase_order","record_id":"{{record_id}}","operation":"save"}
```

| NX 手动命令建议 | operation | 本次唯一写动作 | 成功的 delivery_status |
|---|---|---|---|
| 保存到金蝶（采购员） | `save` | Save；存货组使用 GroupSave | `saved` |
| 提交金蝶（采购员） | `submit` | Submit | `submitted` |
| 撤销提交（保留原单） | `withdraw` | ExecuteOperation → CancelAssign | `withdrawn` |
| 审核（采购经理） | `audit` | Audit | `audited` |
| 反审核（获授权人员） | `unaudit` | UnAudit | `unaudited` |

1. 首次 `save` 后先把返回的 `kingdee_fid` 写回当前 NX 主表 `kdCode`，核对分录身份后再回填 `kdEntryID`。本地回填失败不要再点保存，先按 `command_id` 查原命令。已绑定的 `save` 原位修改，不主动反审核。不要用数组下标绑定分录。
2. 采购员确认已保存后手动 `submit`；经理确认单据后手动 `audit`。提交、撤销提交、审核、反审核只读当前任务定位、筛选和主表内码，不同步未保存的 NX 修改，不补跑其他步骤。`kdCode` 为空或零会明确提示先保存、回填；不接受请求里另传 FID。存货组没有这些动作，不对同内码物料发起请求。
3. `unaudit` 不删除、不保存、不重新提交。能否反审核、是否已产生关联单据由金蝶决定；不推断采购订单审核必然生成应付单，不自动处理下游。
4. `delivery_status` 表示本次命令结果；`kingdee_document_status_name` 是回查时的状态名称，不等于本次动作。`kingdee_status_verified=true` 且有值时才更新 `kdStatus`，按原模板选名称或状态码。回查失败不要清空已知内码、状态、分录。建议给原输出增加 `delivery_status`、`command_id`、`kingdee_status_verified`。金蝶拒绝看 `failed_operation`、`message`、`action`；`unknown` 不自动重投。

### NX 删除前事件和撤销按钮

- 保留单据、撤回待审流程：显式传 `operation=withdraw`。它只执行金蝶 `CancelAssign`，不是作废 `Cancel`，也不是反审核 `UnAudit`。成功保留内码，状态按回查回填，不写死 D。
- 删除整单：在 **NX 本地删除前**，用同一接口传 `operation=delete` 一次。不要先调 `withdraw`。JEV 按主表 `kdCode` 回查当前目标：B（审核中）先撤销提交；C（已审核）先反审核；其他状态直接请求删除，由目标决定是否允许。分组仍为 `GroupDelete`。不改默认动作链、存储过程或分录删除策略。
- 只有 `delivery_status=deleted` 且 `kingdee_document_exists=false` 才放行 NX 本地删除。撤销失败或结果不明不继续删除；已撤销但删除失败时，`completed_operations=["withdraw"]`、`failed_operation=delete`。保留来源和内码，展示 `message`。超时或回查失败按 `command_id` 核实，不能自动重投。若 NX 已先删除，需按原内码或编号核对金蝶，不能靠已不存在的来源补删。

### 原按钮与岗位边界

- 采购订单任务 `yp-review-20261031-purchase_order` 从 v25 的 Save → Submit → Audit 改为 v26 的 **Save**，仅在新候选副本中发布，仍为手动。现有公式名 `submit` 及按钮名【提交金蝶】不是请求参数。未传 `operation` 的旧按钮在此任务只保存，建议把该按钮改名为【保存到金蝶】。旧候选不变；若仍运行旧库，先核对实际发布版本。
- 其他任务未改默认动作链。省略参数或 `auto` 按主表 `kdCode` 新增或更新，`insert`/`update` 也沿用发布链。用单步时明确传小写值，不传空串。`delete` 会删除整单，不能给采购员当作撤回命令。需要分岗的其他任务也应把默认链改为仅保存，防止旧按钮继续审核。
- NX 在共用接口增加输入后，每条手动命令把动作作为**本次调用**的固定参数，不在共享表存“当前动作”。如现有公式不能接收命令传值，分别建立固定动作的公式，仍复用一个接口。先不挂保存、审核或定时事件。授权由 NX 负责命令可见性与执行权限，目标仍使用连接账号；同一 JEV 调用身份并不区分采购员与经理，单步参数不等于服务端分权或个人签名。

## 2. 164600 补丁验收（2026-12-14）

- 真实金蝶测试账套采购订单：读取 YP 来源，在内存替换测试单号及回填内码，不更改来源库。通过隔离 JEV 网关逐次执行 `save → submit → withdraw → submit → delete`。金蝶回查状态为 `A → B → D → B → 不存在`，最后一次 POST 实际发出 `CancelAssign → Delete`；五次命令均回查。未审核、未改生产、未验证 NX 按钮或事件拦截。
- 另对 10 个非分组启用任务用隔离金蝶应答验证分步动作和 B 状态删除；存货组四种不适用动作均无写请求。证据仅在本地 `backend/dist/evidence/withdraw-164600/`，不随公开包发布。

## 3. 原四步验收记录（撤销补丁前）

- 只读核对 YP：11 个启用任务对应 11 个手动命令、33 条手动公式；抽查的保存前、提交前、编辑前、值变化标志均未启用。仓库模板 101 为 `vAcess`，计量组模板 297 为 `vtoken`。原共用方法输入为 `task_id`、`record_id`、`Authorization`，未配置 `operation`。未改库、公式或命令。
- 当前目标元数据：13 个非分组对象均声明 Save、Submit、Audit、UnAudit；存货组使用分组协议。元数据存在不等于授予操作权限。
- 采用实际任务副本、真实 ASGI 网关和内存命令库，金蝶写入与状态回查使用隔离应答。8 项读取 YP 符合条件的来源样本，在内存替换测试内码；领料、退料、采购退货 3 项使用模拟来源行。10 项 × 3 个单步请求及其只读命令追溯正确，每次只发出一个指定协议请求；存货组 3 次均准确拒绝、零写入。采购订单省略动作、显式 `save` 各只发一次 Save，缺内码审核不发请求。
- 本轮无真实业务写入、无 NX 界面点击或岗位验收，未更新远程 Apifox。接口说明、示例和本地 OpenAPI 已同步。真实验收请使用获准的隔离单据，逐次核对目标和回填后再继续下一步。
- 本地证据目录 `backend/dist/evidence/split-actions-20261214-135714/`：`publish.json`、`read_only.json`、`gateway.json`、`build.log`、`candidate.json`。不要公开包含真实库的整个目录。
