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

金蝶审核WebAPI的InterationFlags支持STK_InvCheckResult，用于确认可忽略库存交互。资料：金蝶社区文章304185807655481088及72380368464346368。它不取消禁止负库存、权限或关账硬约束。第一步“忽略负库存”对应 `target_options.action_options.ignore_negative_stock`，默认关。仅已发布配置在显式 Audit 或动作链 Audit 时传该交互标识；本账套带标志实际审核未验证。

禁止以IgnoreInterationFlag泛化忽略全部提示；旧 B 状态单先核对真实状态及 kdCode，再显式调用 audit，不重复 Save、不自动重试。普通回归优先真实先入后出，不以绕过库存取得成功。

## 2026-12-18 组织主档优先规则

- 按组织投递的主档（含单组织、共享主档多组织、工作台首次下推）只用 JEV 对应目标绑定，不以旧主表 kdCode 自动判断新增、更新、删除或阻断。主档展示由 NX 临时明细以前台表读取共享实体，不将手填明细认作绑定。以下旧版 kdCode 规则仍用于业务单据和固定目标原路径；不改引用与上级映射。
- NX 实际请求显式传 operation。单组织用 org_code；已适配共享基础资料可用 org_codes 真数组并发投递 2–5 个组织，仅 auto/save/insert/update。工作台首次下推按单组织核验，不等于日常多组织接口。不要从公式名称推断动作。

## 2026-12-14 NX 主从身份与通用响应

- 第一步选择器 record_id 或 business_no 定位来源，非目标内码。NX 主表 kdCode 为本对象金蝶内码，kdStatus 为最近回填状态，明细 kdEntryID 为分录内码。不得新增重复身份配置、拿父级 ID 代替自身内码或按行号推断分录身份。金蝶 → NX 的存储过程用于一次性初始化，后续以 NX 业务操作发起。
- 执行 POST 用本次 success=true 判定成功，message 仅直显；业务结果 HTTP 200，单组织明确编码或单号重复为 success=false / duplicate_number，不能当成功，不能自动认领。独立目标查询只看 found / not_found、kingdee_document_exists 和真实目标字段，不带投递或回填状态。查询失败不等于查无记录。按 command_id 才追溯某次执行。
- POST 默认 auto：kdCode 空或零新增，有内码更新。insert 仅新增、update 仅更新。删除必须明确 delete，来源仍可读取；不要将日常 POST 当作仅新增的权限边界。默认链更新已审核原单可先反审核，但仅 Save 的任务更新不代做反审核；删除仍按原单实际状态处理。更新按元数据主键和分录内码原位保存，按已发布工作流提交审核；删除不走 Save。`withdraw` 只撤销提交（ExecuteOperation + CancelAssign），返回 `withdrawn`，不是作废或反审核。NX 删除前仅传 `delete`：实时 B 先撤销提交、C 先反审核，成功后再 Delete；只有 `deleted` 且 `kingdee_document_exists=false` 才允许本地删除。撤销后状态按目标回查，不固定为 D。缺行不隐删，空分录内码是新行。分组更新用 GroupPkId，删除专用 GroupDelete + GroupPkIds，不向物料对象执行 Delete。
- 授权真实测试只修改本次新建并回读确认的隔离对象；失败时保留已完成步骤和目标实时状态，未知不自动重试。原命令追溯与目标当前状态不混用。详见 docs/development/JEV-INTEGRATION-MUTATIONS-20261214.md。

## 分步投递与岗位（2026-12-14）

- 共用 POST 每次显式 `save` / `submit` / `withdraw` / `audit` / `unaudit` 只做一个动作，不把单步解释为“执行到该阶段”。`save` 按 `kdCode` 新增或修改，不自动反审核；后四项只读来源定位与筛选所需信息，按主表自身 `kdCode` 和任务绑定的表单、账套操作原单，不重做 Save、明细映射或补前置步骤。存货组只走分组协议。
- 采购订单 v26 的默认动作链仅 Save。其他任务以实际发布链为准；不能靠公式名 submit 推断金蝶操作。首次保存回填自身内码后再发后续手动命令。反审核成功是 `unaudited`，不预设撤回后的业务状态，后续单据及是否允许反审核以金蝶为准。
- 岗位权限不是 operation 参数：共用目标连接仍用连接账号。NX 按岗位控制手动命令，不把自动触发或每人身份委托视为已经开通。详见 docs/development/JEV-INTEGRATION-SPLIT-ACTIONS-20261214.md。

## 保存校验与盘点结果

- `action_options.verify_base_data` 是已发布任务的布尔选项。只发给标准 Save，作为 `data.IsVerifyBaseDataField`，不塞进 Model，不传给独立分组或身份动作。旧配置缺省不改报文；金蝶报“必填”不能直接推断来源值为空，先核对实际出站编码及组织。
- NX 主导盘点时按明细差额分别映射到盘盈和盘亏，不替用户在金蝶发起第二套盘点。零差不产生调整，零实盘可能为全额盘亏。两个方向各有独立目标身份；列名、状态回填和库存更新时间必须按实际环境确认，不能仅凭列存在或元数据可读宣称已打通。
- 2026-12-14 普通 Save：ValidateFlag / NumberSearch 统一传布尔 true；IsAutoSubmitAndAudit 不注入，保留任务动作链与 NX 独立指令。第一步 `action_options.delete_missing_entries` 默认为关闭；只在已绑定原单且包含非空映射明细的更新 Save 时可发 `IsDeleteEntry=true`，来源筛选掉的行也可能被删。更新缺省明确 false，新增省略，GroupSave 与独立生命周期操作不带。更换来源、目标连接或对象后重新确认。局部字段更新、Save 的额外返回数据在独立测试中评估，不能未经验证代替最终回查或按数组下标绑定 NX 分录。
- 采购订单局部更新实测：IsDeleteEntry=false 只保留行，重复写同一供应商仍可能让未传行重新计价。复用目标 View 和元数据，仅省略确认未变的表头编码引用，不随意删除变化值。指定 NeedReturnFields 时只改第二行也可能返回全部行，不按下标回填。参见 `docs/development/JEV-SAVE-ENTRY-UPDATE-20261214.md`。

## 2026-12-14 部署基线和上游关联

- 以用户提供的服务器业务库而非本机旧候选作为下一阶段基线。相同连接仅换密码，来源/目标各保存一次；换库、账套、连接 ID 要列出草稿及正式引用，明确确认后原子同步，保护并发编辑及待确认命令。只恢复先前启用的任务，逐项使用正式启用校验；不可自动发布、沿用旧账套核对结论、改写常量或改查历史命令。跨机重新录入口令，避免两处并行刷新同一 NX 令牌。
- JEV 不执行采购订单下推、不编排应付单；均由金蝶处理。采购入库只直接 Save 及约定的分段动作。源单信息、采购订单分录内码不等于 Link。须以目标 `STK_InStock` 的 `FInStockEntry_Link` 规则和源表为准，区分上游 MMPO.kdCode/MMPOD.kdEntryID 与本单 IO.kdCode/IOD.kdEntryID；不得按物料或行位置猜配。没有上游键不代表非法入库。详见 `docs/development/JEV-DEPLOYMENT-BASELINE-20261214.md`。

## 2026-12-14 采购入库关联验证

仅展示源单号/行内码不产生真正的 Link。独立任务 `nx-181-purchase-in-stock-linked` 用入库 RecordID 触发，通过 IOD.POID 关联 MMPOD 及 MMPO；NX 不增表。仅当目标 LinkSet 声明对应实体时提供四项 Link 映射。一入库行一上游行，合并订单按明细归属，不能猜配。更换账套须重新核对规则、上游表及内码。已关联分录修改按本单 kdEntryID 匹配并保留原 Link；不可再次附加，否则出现重复关联及负关联数量。无上游走普通采购入库，未确认混合单不拆行投递。原生下推只用作隔离测试对照，不作为 JEV 动作。详见 `docs/development/JEV-RECEIPT-LINK-ABC-20261214.md`。

## 2026-12-15 引用、复合维度与子分录

- 以绑定对象和引用角色确定 Save 身份；编码、代码、工号、姓名、用户内码和用户账号不能互换。特殊引用核对同一账套引用表单，不能按字段名称猜值或改写旧任务。样例路径命中并非已验证写入。
- 仓位、辅助属性按目标关联的维度定义组装。快捷码、空对象、任意 JSON 和组合内码不是具体维度；查不到定义应指出依赖项，不假设已开通。未映射维度的普通任务不额外查询维度表。
- 根明细仍读 kingdee_entry_ids，子行另读 kingdee_subentry_ids。parents 由根明细至直接父行，实体及分录内码必须逐层核对；不得用序号代替来源业务键，不得从普通引用的 Id 猜测分录身份。
