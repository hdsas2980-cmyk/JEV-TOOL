# 独立目标读取与命令追溯（2026-11-25）

## 问题和边界

原 GET /v1/nx/integration/commands 仅先查 JEV outbox，再按命令绑定快照读取目标状态。
integration_command_not_found 只能说明没有 JEV 命令历史，不能证明金蝶没有数据。
本次增加独立目标读取，仍复用同一个接口、任务库、目标连接和短期 Token。
不做金蝶到 NX 自动回填，不修改来源、业务数据、任务配置、命令历史或自动投递规则。

## 查询契约

以下四种定位互斥；未知、混用、重复、空白、控制字符参数返回422：

| 参数 | 查询含义 | 目标绑定 |
| --- | --- | --- |
| command_id | 精确追溯某次命令，含现有实时状态查询 | 命令原始快照 |
| task_id + record_id | 按 NX 来源身份查最新命令，不把 RecordID 当金蝶内码 | 命令原始快照 |
| task_id + target_id | 读取金蝶内码对应的现存对象和状态 | 当前保存任务的连接/账套/物理对象 |
| task_id + target_number | 按金蝶编码/单号精确定位并读取现存对象和状态 | 当前保存任务的连接/账套/物理对象 |

独立读取不要求任务启用，不读取来源、不走预览/映射/写入门禁，不要求曾由 JEV 提交。
已删除任务无法用于独立目标查询；原命令查询仍可按历史快照追溯。
目标只支持当前投递适配器允许的对象，生产退料默认使用 STK_Miscellaneous，兼容已明确保存的 PRD_ReturnMtrl 路由。
物料组使用 QueryGroupInfo，不会把组内码传入 BD_MATERIAL View。

### 调用示例

使用现有短期 Token，可放 Authorization: Bearer 请求头（不需要修改 API Key）：

```http
GET /v1/nx/integration/commands?task_id=yp-review-20261031-warehouse&target_number=01
Authorization: Bearer <access_token>

GET /v1/nx/integration/commands?task_id=yp-review-20261031-warehouse&target_id=120590
Authorization: Bearer <access_token>
```

其中01和120590是本次真实只读验证的金蝶仓库编码/内码，不能据此推定与 NX RecordID=1 对应。
新单据投递完成后，可用提交响应中的 kingdee_fid 持续读取目标资料和状态。

### 响应

- 独立读取的 lookup_mode 为 target_id 或 target_number。
- 独立查询不返回 command_id、record_id、delivery_status 和 NX 回填状态，不把查到目标当作一次投递成功。
- 当前NX外部查询和投递响应统一为 contract_version=2：不再返回重复的 responseJson；不适用字段直接省略，不使用大量 null 占位。
- 目标读取返回结构化对象 target_data，包含金蝶 View 原生模型及分录，Decimal 按字符串保精度；它不是 Save 请求格式。
- 目标读取和投递后核验均返回 kingdee_fid、kingdee_bill_no、状态码/名称及 kingdee_status_verified。NX主表 kdCode 回填 kingdee_fid；仅状态已核实才按业务约定回填 kdStatus，未核实时不要覆盖。
- `kingdee_entry_ids` 保持根明细实体与 View 顺序不变。`kingdee_subentry_ids` 仅在存在可追溯子行时返回，每行除 `entity`、`entry_id`、`index`，还带 `parents`（从根明细至直接父行）。每级 `index` 是同级零基序号，不是 NX 行号。回填以稳定来源键与目标身份关联为准。
- target_data_format 为 kingdee_view 或 kingdee_group。分组目录没有单据审核状态，not_applicable 不表示查不到组。
- JEV 不直接写 NX，接口不返回冗余的持久化标志。
- 查询成功但无匹配数据：HTTP200，kingdee_query_status=not_found，kingdee_document_exists=false，不返回 target_data 或分录内码。
- 编码命中多条：HTTP409 target_identity_ambiguous，要求使用目标内码，不取第一条。
- 查询失败/返回结构无法核实：HTTP502 target_query_failed，不能当作目标不存在；不暴露上游凭据/诊断文本。
- 当前任务缺失或只有未发布草稿：HTTP404 integration_task_not_found；绑定失效/跨账套：HTTP409 target_query_binding_invalid。
- 原追溯无历史仍是HTTP404 integration_command_not_found，新增明确的未查金蝶说明和 details.target_queried=false。

## 读取安全与限制

元数据、精确编码/内码定位、View 均为只读，列表定位上限2行，只为识别唯一性。
不接受调用方 SQL、任意 FormId 或任意字段表达式。定位值转义单引号，8 MiB上游响应上限，禁止重定向，复用已有线程级目标会话。
保留失效会话重登。View结果重新核对内码和编码，查询期间变动不能静默返回其他对象。
多个读取不是数据库事务快照；返回内容受金蝶接口和目标账号权限约束，并不宣称读取全部账套或实现双向集成。
本次不新增全量目录扫描/分页列表接口，不自动将来源 RecordID 转译为目标内码。

## 已完成验证

- 定向后端回归64项通过（包含新独立读取测试和既有写入追溯/错误回归）。
- 前端86项通过，ESLint/Vite通过；后端本次修改静态检查通过。
- 后端全量366项通过（1条既有Starlette/httpx弃用警告）。
- 源码服务只读连接当前运行库，抽查11类目标，每类一条现存记录，无 Save/Submit/Audit/Delete。
- 仓库01/120590：60个顶层属性；供应商40、物料61、计量组28、计量单位29、物料组9。
- 采购订单CGDD000001返回1条订单明细；采购入库CGRK00003返回6条；采购退货CGTL000003返回2条；其他出库QTCK000005返回1条；生产退料物理对象STK_Miscellaneous的QTRK000004返回1条。
- 本轮样本读取耗时29至387ms，已建立会话后的本机单次观察，不构成性能保证或业务验收。

## 发布计划与回滚边界

沿用 backend/build-windows.ps1 -SourceDatabase <当前候选>/sqlite.db -PreserveTaskConfiguration。
不迁移或激活任务；API Key 保持不变，JEV_DEV_AUTO_LOGIN=true，说明仅存源码docs。
先8767验证，再正常停旧服务、比较最新两套SQLite逐表逐行和quick_check，通过后切换8766。
保留原release-20261124-102943候选。若新候选已经产生数据，回滚必须保存并核对最新数据库，不能直接切回旧快照丢弃新数据。
### 构建和切换结果

- 代码提交07c260a；修改前节点checkpoint/20261125-target-query-before，代码节点checkpoint/20261125-target-query-code。
- 新候选：backend/dist/release-20261125-091524/jev-workspace；构建再次通过后端366项、前端86项、ESLint/Vite及依赖审计。
- 8767真实HTTP抽查11类对象全部成功；核验仓库编码/内码两种定位、目标无匹配、混参422，以及原command_id和task_id+record_id追溯一致。读取前后候选数据库完全不变。
- 本次实际快照12任务、10启用/2停用；仓库任务v11。与旧会话记录不同的现有状态原样保留，没有根据旧记忆覆盖。
- 切换前、两服务正常停止后、切换8766后：集成9表和考勤4表逐表逐行一致，双方quick_check全部ok。
- 8766已运行新候选，验证时PID17032；8767测试实例已正常停止，旧release-20261124-102943完整保留。
- 8766验证仓库01→120590，DocumentStatus=C/已审核，60个顶层属性，Bearer和Query两种Token方式均成功。
- API Key与原候选一致，JEV_DEV_AUTO_LOGIN=true。服务重启后短期access_token需要按原Key重新换取，不涉及Key轮换。
- 浏览器验收：自动登录、双菜单、12任务、新查询参数说明弹窗和关闭正常，无控制台错误。
- 发布包没有docs目录，仅根README和第三方许可Markdown；接口说明和验证文档留在源码docs。
- 未执行来源写入、金蝶Save/Submit/Audit/Delete或NX自动回填；真实抽查和回归不替代全部业务场景验收。


## NX新增后直接提交与回填（contract v2）

NX新增记录尚无金蝶内码时，不需要先调用目标查询接口。NX保存来源记录后调用提交接口；JEV返回金蝶内码，且通过原命令目标绑定进行只读状态核验。NX按 record_id 关联原主表行，将 kingdee_fid 写入 kdCode；仅当 kingdee_status_verified=true 且 kingdee_document_status 有值时，才按已确认状态规则写入 kdStatus。未核实状态时，NX不得据 delivery_status 推断金蝶状态。

投递返回的 kingdee_entry_ids 用于NX明细内码回填候选，必须同时按目标实体和来源明细身份核对；不能跨实体或只按不稳定的数组序号关联。若金蝶保存返回的目标分录结构没有稳定来源关联字段，逐行回填规则需要按模板单独确认。
