# 金蝶适配与业务边界

## 契约读取

- 通过目标绑定的QueryBusinessInfo核对Id、实体、字段/PropertyName、引用对象与枚举。它不是完整Save操作文档；生产订单关联等业务条件不能只靠MustInput判定接口必填。
- 校验实体路径和组装能力，单层分录/子表头/嵌套分录分别处理。不支持的结构应显式标出，不能截断元数据或把它作为普通标量。
- 固定操作示例：Save→Submit→Audit，按任务配置执行；GroupSave是独立分组契约，无普通单据提交审核。
- 分组目录使用真实owner form与GroupFieldKey调用QueryGroupInfo，不能把BOS_FORMGROUP作为普通可查询单据。分组编号、名称、父ID、描述回读须与该组操作对齐，不套物料Model。

## 回读与权限

- 比较实际持久化出站报文，而非重新组装一个“预期报文”。字段通过PropertyName/EntryName从View读取；明细按整行组合比较，不能按各列集合掩盖单位/数量错位。
- 创建人/审核人可能叫CreatorId、ApproverId、AuditorId等，必须从目标字段元数据解析。分组查询无这些字段时只证明登录身份及保存结果，不宣称不存在的审核流程。
- 空值文本仅可对目标声明文本的null与已观察空格做有记录的规范化；不把0、false、非空值、引用或未知语言归一化。遗漏默认字段不能声称已经逐字段验收。
- 新建计量组可自动生成基本单位；单位任务不再新增同一个基本单位。单位换算SubHeadEntity的当前单位可能引用本次正在创建的单位，仅精准自引用可待Save验证，目的单位与组仍须存在。

## 已确认业务策略（适用现有NX任务，不作为全局猜测）

- 生产领料来源模板225替换106，生产退料224替换223，保留原任务ID；当前已确认分别走其他出库/其他入库业务路径。不能推论生产入库也用其他入库替代。
- 采购退货价格按用户确认来源IOD.price→FPrice、IOD.taxPrice→FTaxPrice。审核成功后核对精确退货FID/EntryID关联的应付价格，不猜采购订单/发票价格来源，不代审下游应付。
- NX主导库存和盘点，未来只向金蝶转发盘盈盘亏结果；库存/财务维度、结算及对账仍要核对。不实施未确认盘点流程。结案/关闭不等于库存期间关账，深度适配挂起，不能虚构关闭日期或倒改业务日期。
- 2026-12-14 当前账套确认简单生产入库 `SP_InStock`（非 `PRD_INSTOCK`）：表头 `FBillType`，明细 `FEntity[].FWorkShopId1` 引用部门编码、`FRealQty` 实收，不套用生产订单编号。销售出库 `SAL_OUTSTOCK`：表头 `FBillTypeID`，财务子表头 `SubHeadEntity`，明细 `FRealQty` 实发，物流字段按实体参与。单据类型从实际账套读取，不能固定样本编码。两项仅完成目标侧核对，待来源补齐后单独配置、投递回归。参见 `docs/development/JEV-PRODUCTION-IN-SALES-OUT-TARGET-PROBE-20261214.md`。

## 负库存交互

金蝶审核WebAPI的InterationFlags支持STK_InvCheckResult，用于确认可忽略库存交互。资料：金蝶社区文章304185807655481088及72380368464346368。它不取消禁止负库存、权限或关账硬约束。当前JEV未启用该标志；本账套带标志审核未验证。

如用户要求实现，应为默认关闭的任务级显式选项，发布固化并记录请求。禁止以IgnoreInterationFlag泛化忽略全部提示；旧B状态单走原命令明确恢复，不重复Save。普通回归优先真实先入后出，不以绕过库存取得成功。

## 2026-12-14 NX 主从身份与通用响应

- 第一步选择器 record_id 或 business_no 定位来源，非目标内码。NX 主表 kdCode 为本对象金蝶内码，kdStatus 为最近回填状态，明细 kdEntryID 为分录内码。不得新增重复身份配置、拿父级 ID 代替自身内码或按行号推断分录身份。金蝶 → NX 的存储过程用于一次性初始化，后续以 NX 业务操作发起。
- 全部任务投递看 operation、delivery_status 和 message；明确的编码或单号重复为 409 / duplicate_number，不能当成功，不能自动认领。独立目标查询只看 found / not_found、kingdee_document_exists 和真实目标字段，不带投递或回填状态。查询失败不等于查无记录。按 command_id 才追溯某次执行。
- POST 默认 auto：kdCode 空或零新增，有内码更新。insert 仅新增、update 仅更新。删除必须明确 delete，来源仍可读取；不要将日常 POST 当作仅新增的权限边界。默认链更新已审核原单可先反审核，但仅 Save 的任务更新不代做反审核；删除仍按原单实际状态处理。更新按元数据主键和分录内码原位保存，按已发布工作流提交审核；删除不走 Save。缺行不隐删，空分录内码是新行。分组更新用 GroupPkId，删除专用 GroupDelete + GroupPkIds，不向物料对象执行 Delete。
- 授权真实测试只修改本次新建并回读确认的隔离对象；失败时保留已完成步骤和目标实时状态，未知不自动重试。原命令追溯与目标当前状态不混用。详见 docs/development/JEV-INTEGRATION-MUTATIONS-20261214.md。

## 分步投递与岗位（2026-12-14）

- 共用 POST 每次显式 `save` / `submit` / `audit` / `unaudit` 只做一个动作，不把单步解释为“执行到该阶段”。`save` 按 `kdCode` 新增或修改，不自动反审核；后三项只读来源定位与筛选所需信息，按主表自身 `kdCode` 和任务绑定的表单、账套操作原单，不重做 Save、明细映射或补前置步骤。存货组只走分组协议。
- 采购订单 v26 的默认动作链仅 Save。其他任务以实际发布链为准；不能靠公式名 submit 推断金蝶操作。首次保存回填自身内码后再发后续手动命令。反审核成功是 `unaudited`，不预设撤回后的业务状态，后续单据及是否允许反审核以金蝶为准。
- 岗位权限不是 operation 参数：共用目标连接仍用连接账号。NX 按岗位控制手动命令，不把自动触发或每人身份委托视为已经开通。详见 docs/development/JEV-INTEGRATION-SPLIT-ACTIONS-20261214.md。
