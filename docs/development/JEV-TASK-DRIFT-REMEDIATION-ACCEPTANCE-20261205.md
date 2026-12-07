# JEV任务漂移整改与交付验收（2026-12-05）

## 结论

本轮已完成代码纠偏、实际任务修正及候选回归。12项已发布任务的保存配置与运行配置映射及表达式一致；原有6项映射删除、20项表达式改写、5项来源别名阻断均归零。未发布草稿仍保留用户尚未作出的分组选择，不擅自补业务值、启用或发布。

## 交付与数据权威

- 新候选：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261205-114046\jev-workspace`。
- 唯一用户入口：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261205-114046\jev-workspace\Jev.Launcher.exe`。
- 产品版本：0.3.8。仅本地候选，未远程发布、未自动替换生产实例。
- 修正数据库：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\task-drift-remediation-20261205\data\sqlite.db`。新候选由此构建并使用 `-PreserveTaskConfiguration`，不是从旧库重新打包。
- 旧回滚候选：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261205-105237\jev-workspace`，未修改。
- 审计基线/源码回滚：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\task-drift-remediation-20261205\backup`。

## 1. 代码整改

- `apply_business_parameters` 在运行时仅返回独立的配置副本，不增删映射、不改表达式、不制造来源字段或改写目标路由。
- 旧NX模板规则仅由显式 `materialize_blueprint_parameters` 在模板创作阶段调用；运行、预览、发布、触发及对账不调用此模板生成器。
- 对账与编辑/执行共用目标绑定/表单校验和观测投影。业务参数FormId与route_review的FormId分别核对，不能互相遮盖冲突。
- 前端库存方向、业务类型参数修改只在现有草稿映射中显式体现；用户主动填写表达式时取消目标默认值省略标记，避免输入值被暗中忽略。
- 分组操作参数目录继续标识为未验证协议提示，但枚举选择器现在提供目标实时返回的分组字段中文名称和技术标识。
- 新增任务修复纯函数：绑定不符拒绝；只有已存常量在目标组织目录唯一命中时才取消错误默认值；不猜组织、不改税率/单位/上级表达式。

## 2. 实际任务修正

| 任务 | 版本 | 操作 | 修正字段数 |
|---|---|---|---:|
| 优品-存货组 | 1 → 1 | 仅保存草稿，不发布 | 1 |
| 领料（RTID106，其他出库） | 20 → 21 | 发布一次，启用状态不变 | 1 |
| 生产退料（RTID223，其他入库） | 21 → 22 | 发布一次，启用状态不变 | 1 |
| 采购入库（YP） | 20 → 21 | 发布一次，启用状态不变 | 3 |
| 采购订单（YP） | 19 → 20 | 发布一次，启用状态不变 | 2 |
| 采购退货（YP） | 19 → 20 | 发布一次，启用状态不变 | 4 |

- 5项已发布任务恢复11处已有组织常量：均先在该任务绑定账套的实时组织目录核对，不把目标无默认值字段继续省略。
- 其余7项任务记录逐值未改；所有任务的来源、目标连接、映射路径和原表达式AST保持不变。任务创建时间按既有规则仅在第一次实际修改时补齐。
- 修改按正常确认审计流程处理：5项任务合计40条旧业务确认记录保留，但因配置绑定变化转为待复核，未伪造人工确认、未清除历史依据、未扩大启用范围。
- “优品-存货组”仅取消GroupFieldKey错误默认值。目标返回 FMaterialGroup（物料分组）和FSalGroup（销售分组）；不能从空表达式推断用户想选哪一个，故保留未发布草稿，并提供目标枚举供选择。
- 中间修复副本曾被重新从基线生成，以纳入与正常编辑一致的确认失效流程；旧候选始终未动。最终副本在候选导入前已冻结，所有后续回归和交付比较均指向最终修正库。

## 3. 回归结果

- 冻结构建后端：2299 passed, 87 skipped, 1 warning in 361.51s (0:06:01)。
- 前端：534项通过；桌面：70项通过；构建通过（未签名，大chunk提示仍存在）。
- 本次新增21项后端防漂移/修复测试、3项前端参数显式编辑测试。
- 12项发布任务的目标字段校验全部通过；运行前后映射数、映射路径、AST零差异；12项实际来源计划均可建立。
- 保存态与运行态合计328个参与执行的表达式位置类型检查通过，458行限量样本、6,450次求值一致；两层采样重复记录不冒充独立业务记录数。
- 583个表达式位置（94种不同AST），582项可解析；1项是保留的未完成草稿空字段。37个组合筛选列表完成往返；23,357次合成差分中17,890次返回值一致、5,467次非法边界输入同样拒绝，零语义差异。
- 候选二进制在独立数据根验证启动、JWT登录、任务列表和目标字段校验；载入的仅为13项任务、来源和目标连接，无历史投递命令、采集任务或自动调度。

### 原生只读预览结果

预览仅在隔离测试库写入检查日志，不向目标投递。空样本、来源数据错误或限量截断不会伪装为目标业务成功。

| 任务 | 配置校验 | 原生预览状态 | 预览报文数 |
|---|---|---|---:|
| 采购退货（YP） | 通过 | empty | 0 |
| 采购订单（YP） | 通过 | sample_validated | 2 |
| 采购入库（YP） | 通过 | sample_validated | 2 |
| 生产退料（RTID223，其他入库） | 通过 | empty | 0 |
| 领料（RTID106，其他出库） | 通过 | empty | 0 |
| 优品-存货组 | 未完成草稿，按预期拒绝执行 | 未执行 | 0 |
| Apifox联调测试-供应商 | 通过 | sample_validated | 2 |
| 物料（YP） | 通过 | sample_validated | 2 |
| 物料组（YP） | 通过 | sample_validated | 2 |
| 供应商（YP） | 通过 | sample_validated | 2 |
| YP→hf-yp 单位同步 | 通过 | sample_validated | 2 |
| YP→hf-yp 计量组同步 | 通过 | sample_validated | 2 |
| YP→hf-yp 仓库同步 | 通过 | sample_validated | 2 |

## 4. 数据完整性与回滚

- 修正前核心库SHA256：`a7c94610670e94427a1cbf0e40aa7c0c0b676a599ea8804c7616142955321b60`。
- 修正后核心库SHA256：`99e42df287eb9e4892aaa3b24e345dc3efede89562d1070531a97f1e89f34e0c`。
- 除6项任务配置记录外，其余settings、所有非settings表、缓存库、采集库均保持不变；映射路径与原表达式未改；任务启用状态未扩大。
- Git基线：`f7edb2138229401c64ea957d7b3d4d1b2ce92d36`；工作区既有修改保留，禁止以reset覆盖整库。
- 冻结源码摘要：`f9e563f0d831e31e0a6543ae9f5968d47640123a0a67cad72068731bad8f037c`。
- 包交付逐表比较和文件清单验证记录在本机 `final-integrity.json` 及 `candidate-db-comparison.json`，新候选与最终修正库任务配置一致。
- 回滚时先退出新候选，确认服务停止，再使用保留的旧候选；不要让两个版本同时启动，不覆盖已产生新业务数据的数据库。

## 5. 明确边界

- 本轮未进行金蝶Save/Submit/Audit，不把配置校验、只读预览或表达式等价称为真实业务闭环通过。
- GroupSave完整操作schema仍未取得；现有协议提示与目标观测的分组字段选择分开呈现，不声称完整动态契约。
- 未发布“优品-存货组”的具体分组类别尚需用户选择；这是保留的编辑进度，不是已发布任务中的配置漂移。
- 历史业务确认需要在新配置基础上复核；本轮没有越权替用户重新确认所有业务事项。

## 6. 证据

本机完整证据目录：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\task-drift-remediation-20261205`。目录含任务配置与绑定观测，已被Git忽略，不纳入公开包。
- `task-repairs.json`：逐任务修正、版本与确认记录变化。
- `migration-integrity.json`：精确修改范围与未受影响数据校验。
- `target-audit.json`、`expression-regression.json`、`source-expression-regression.json`：修正后实际任务回归。
- `candidate-build.txt`：冻结构建和完整测试日志。
- `native-acceptance.json`、`native-stop.json`：原生程序启动、接口、只读预览与停服。
- `candidate-db-comparison.json`、`final-integrity.json`：候选配置与源文件交付证明。

## 7. 浏览器与最终封存复核

- 原生候选Web登录成功，任务列表13/13项，5项修正后的发布版本与数据库一致。
- 采购入库编辑器回填24/24项映射，当前目标目录243项；已修正的组织默认值未再勾选，返回列表正常。
- 未发布存货组草稿的表达式窗口实际显示“物料分组 FMaterialGroup / 销售分组 FSalGroup”两项目标枚举；未擅自选值、保存或发布。
- 表达式窗口与任务编辑器可逐层关闭，返回任务列表；本轮浏览器error日志0条。
- 已关闭本轮验收页，并正常停止本轮原生服务；复核无JEV进程，8766/8879/8886/8916无监听。没有关闭Codex或用户其他浏览器。
- 最终封存检查发现构建末尾的只读配置检查重新产生空SQLite sidecar；已删除该候选的空wal和shm，并仅从SHA256SUMS移除对应两项，其他清单条目的文件大小/哈希保持一致。旧清单与处理证据保存在backup及candidate-finalization.json。未改程序或数据库字节；此处为交付后处理，不声称构建脚本已完成同类问题的长期修复。
- 389个交付清单文件、662个冻结源码文件、375个release-store文件哈希全部复核通过。
- 候选核心库SHA256：`6fef326c407f8b1523676ae3f0a4c9892fa5d160951d52b3039573d6ae7be3fa`。与修正库逐表一致；文件哈希因SQLite备份重建不同，不以字节差异误报业务数据丢失。
- 当前冻结源码快照：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\task-drift-remediation-20261205\backup\source-delivered.zip`，SHA256：`bdbb20d95d6caabb10395fc054a77fbd615a59d9292e4f773c901ba8c8649079`。
- release-store内容摘要：`f256260207a5476cf7f53e5d87f1a6c984db5f668702cba6b366d2ef6f6140a6`。
- UI证据：`browser-acceptance.json`、`task-list-ui.png`、`purchase-mapping-ui.png`、`group-choices-ui.png`。
