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
- command_id/record_id 为 null，delivery_status=not_applicable，command_history_queried=false；不伪造历史记录或保存成功状态。
- target_data_json 为 JSON 字符串，保持 NX 外层扁平标量契约；包含金蝶 View 返回的业务模型及明细，使用金蝶原生属性名，并不等同 Save 请求字段格式。
- 金蝶返回的 Decimal 值在该 JSON 中按字符串保精度；整数保持整数，消费者须按业务类型解析，不应强制转为有损浮点数。
- target_data_format 为 kingdee_view 或 kingdee_group。组目录没有单据审核状态，not_applicable 不表示查不到组。
- kingdee_document_status 及禁用状态取自同一次 View 模型，显示名称取自当前账套元数据，不从 JEV 投递结果推断。
- responseJson 包含其余响应字段的 JSON 字符串；nx_writeback_persisted 始终为 false。
- 查询成功但无匹配数据：HTTP200，kingdee_query_status=not_found，kingdee_document_exists=false，target_data_json=null。
- 编码命中多条：HTTP409 target_identity_ambiguous，要求使用目标内码，不取第一条。
- 查询失败/返回结构无法核实：HTTP502 target_query_failed，不能当作目标不存在；不暴露上游凭据/诊断文本。
- 当前任务缺失：HTTP404 integration_task_not_found；绑定失效/跨账套：HTTP409 target_query_binding_invalid。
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
构建、全量回归、候选验证和切换结果将在完成后补记。
