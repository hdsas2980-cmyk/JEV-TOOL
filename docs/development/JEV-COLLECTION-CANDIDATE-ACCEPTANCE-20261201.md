# 通用采集 R2：本地候选验收与回滚节点

日期：2026-12-01。**最新候选release-20261201-171511，见第11节。新增MQTT在线采样和数据库行预览，完整构建1298/345/142通过、无skip，原数据保全与隔离Runtime回归通过。仍有不完整草稿/来源到目标分阶段交互及真实业务门禁未闭合，不等于长期目标全部完成。**

第1～10节保留历史节点，早先“最新候选/本机完成”的判断以第11节及当前验收矩阵为准。

## 1. 本轮交付

- 基于来源类型建模：钉钉固定API、MQTT持续订阅、数据库只读分页分别拥有自己的配置与生命周期；不是复制集成向导或用数据库模型包办来源。
- 全Web管理来源资源、目标结构、草稿、发布版本、执行、计划及历史。GUI不承载采集连接或表初始化。
- 钉钉目标仍为JEV_SC.DingDingAttendanceRecordTable；MSSQL使用dbo，MySQL没有dbo层。独立SQLite为JEV_SC.db，核心配置为sqlite.db；目标故障不回退到cache.db。
- MQTT已实现范围为3.1.1/QoS1/JSON、持久会话、有限队列、提交后ACK、显式启停与重启后显式恢复；未知二进制等未实现能力不能伪装可用。
- 数据库仅MSSQL/MySQL明确IP、只读表/字段/唯一索引发现，全量/增量keyset分页、稳定键upsert、持久水位、显式重置与复制新任务。不是CDC，不传播删除，不保证跨页一致快照。支持字段/唯一键限制见数据库方案。
- 旧配置导入与旧新切换分开：先预览、确认、配对备份，再持久化接管标记；旧计划与旧写入口退休，新计划保持停用。真实用户数据库未执行导入或接管。
- 受管版本切换会读取**实际核心库**的采集/网关能力；外库不可读拒绝启动或回退，不读取陈旧的相邻SQLite冒充判断。接管后的数据不能由无接管能力的受管版本打开。
- 数据库表名/命名空间/来源连接变化立即失效元数据、清空水位并撤销成功提示；保存仍要求重新核对来源。

## 2. 候选身份（不是远程发布）

| 项目 | 值 |
|---|---|
| 新候选 | `backend/dist/candidates/release-20261201-145247/jev-workspace` |
| 唯一用户入口 | 候选根目录 `Jev.Launcher.exe` |
| 内部服务 | `Runtime/jev-runtime.exe` |
| 签名 | unsigned，本地联调候选 |
| Git基线 | `c46b49683f52f70f4fee092dca645d83708983eb`，工作树含本轮及前序未提交改动 |
| 源码指纹 | `96d1570397e19f2d328fe1e6bb0fd53e45ace29803aa1ce639f55d9bd0d525e8` |
| 固定构建输入 | 420个文件，包内SOURCE-STATE.json逐项记录 |
| 版本仓content_hash | `8295bf1ff77bbac8c4f7596c19fdc4e8fe0ecb669beb9a43e8bea5e310842154` |
| 整包校验 | 793个清单文件全部SHA256一致，文件集合无缺失/多余 |
| 不可变版本内容 | 779文件、446658396字节；登记成功并硬链接去重，压实复核待链接数0 |
| 数据库 | 独立可写文件，未与版本对象硬链接 |

源码基线有dirty改动，不能只凭Git HEAD复原本轮。另保留1.32MB本地源输入快照：

`backend/dist/evidence/collection-20261201/source-checkpoint-release-20261201-145247.zip`

- SHA256：`ad6094cbd7b79e5cbd4ab8b7a4ed6e29b5db8cd44120326cd9e43c5af089c6b5`
- 内含420个构建输入与SOURCE-STATE.json，压缩后逐项复核一致。
- 不包含业务数据库，不作为远程发布资产或完整灾备。

## 3. 验证结果与证明边界

| 门禁 | 结果 | 不能推导出的结论 |
|---|---|---|
| 最终构建内后端 | 1225 passed，0 skipped，257.48秒；1项既有httpx弃用提示 | 不代表真实钉钉/NX业务完成 |
| 前端 | 332 passed，0 skipped；ESLint、Vite通过 | Vite大于500KB分块提醒仍在，不声称已优化包体 |
| GUI自动回归 | TOTAL FINAL: 142 passed | 不是新候选GUI完整人工运行验收 |
| 旧新接管与外库配对恢复专项 | 14 passed，含真实SQL Server2019/MySQL8随机采集库原生备份、隔离还原、逐字段比较、删除后确认 | 不覆盖外部核心库全部模块同一时点灾备 |
| 版本兼容专项 | 18 passed；含MSSQL/MySQL真实随机核心库只读核验、SQLite不回退、能力不足/坏元数据拒绝 | 不能阻止用户绕过受管入口直接启动任意历史程序 |
| MQTT | 最终回归显式启用真实本地Mosquitto，不跳过Broker测试 | 不代表用户生产Broker验收 |
| 进程中断恢复 | 3/3：目标提交前、目标提交后但进度前、进度后，强制终止精确测试子进程并用新进程恢复 | 是SQLite隔离实验，非外库进程故障或整机断电证明 |
| Web交互 | 实际构建前端+合成只读HTTP夹具，1280×720；来源元数据失效、分型编辑、进度、切换确认/取消/失败返回、未保存退出等已复查 | 不是正式Runtime浏览器E2E |
| 候选完整性/保全 | 程序/依赖/源码hash、版本仓、DB逻辑内容比对通过 | `--help`及DB导入不当作Runtime健康验收 |

进程中断实验每次最终目标恰好5条；目标提交后但水位未落盘窗口重读2条并去重，没有重复插入。来源文件hash保持不变、目标integrity_check为ok、未完成扫描状态最终清除。

## 4. 历史数据保全

来源为当前运行候选`release-20261201-091351`。构建使用`-PreserveTaskConfiguration`，没有业务激活/RecordID回填。新旧两份核心库全部15张表、独立采集库全部1张表执行只读逻辑内容hash与行数比较，全部一致；两库integrity_check通过。

关键表：

| 表 | 保留行数 |
|---|---:|
| kingdee_settings | 26 |
| integration_runs | 52 |
| kingdee_outbox | 5 |
| integration_trigger_claims | 10 |
| integration_trigger_keys | 5 |
| gateway_objects | 4 |
| gateway_logs | 10 |
| DingDingAttendanceRecordTable | 0 |

采集表0行只是现有来源快照事实，不是“已验证真实考勤记录”。候选中保留历史配置，**此本地完整目录不得直接公开上传**。

## 5. 失败记录与修复

1. 第一次构建中文输出编码导致签名策略测试3项失败。构建入口明确UTF-8后完整回归通过；失败日志保留。
2. `release-20261201-143939`完成编译但版本仓验证拒绝新能力名称。旧白名单已同步，新候选使用新ID重新全量构建，不修改旧包冒充通过。旧登记可能已留下manifest/payload，不作为验收版本，不自动选择或删除。
3. 外库兼容测试首次因MySQL驱动返回tuple而断言预期list失败；比较统一为list后18项通过，没有改产品查询行为规避测试。
4. 第一次离线中断实验捕获到Windows venv重定向进程与实际worker PID不同，断言拒绝继续。改用实际解释器后，精确Popen句柄终止/回收通过；不按进程名杀进程。

5. 候选复核发现SQLite的普通只读打开仍会为WAL模式库产生空wal/shm边车，第二次文件集合校验正确拒绝。审计工具对未启动冻结候选改用immutable只读，对运行来源仍保持事务只读。确认候选无进程、wal为0字节且主库SHA256未变后，边车非破坏性移至证据目录audit-empty-sidecars；未删除业务数据。连续两次重新审计均通过，候选不再产生边车。

## 6. 回滚与下一道门禁

### 当前运行保护

- 8766仍为原Runtime PID33404，创建于2026-12-01 09:48:55（本机时间），映像位于`release-20261201-091351`。
- 原Launcher PID292保留；临时UI端口18941已关闭，没有遗留本轮Mosquitto或中断实验worker。
- 未停原服务、未切换默认版本、未在真实配置上执行导入/接管、未修改远程发布。

### 后续顺序

1. **停服/独占验收窗口**：原GUI正常退出并确认Runtime停止后，才使用新候选启动。遵守主机单实例，不为了测试改端口并启；当前未获得对运行服务的中断授权，不擅自停止。
2. 新候选登录、来源连接、目标结构、保存/发布/启停、详情返回及GUI退出停止服务做Runtime浏览器实测；未经这一门禁不宣称可发布。
3. 在明确授权的数据根执行旧配置导入与所有权切换。保留配对manifest、身份/环境、核心库及采集库备份；切换前后核对固定NX读表契约。不能把本地候选现有DB直接覆盖业务主机来绕过预览。
4. SQL Server2012实机、真实钉钉授权/分页/数据更正、NX读表业务验收单列；生产MQTT验收另列。
5. 若需Linux部署或跨Windows用户/主机迁移，再落实密钥提供器与凭据重绑；既有DPAPI边界不能当作跨平台能力已实现。
6. 外部核心全系统配对灾备、真实外库进程/整机故障仍需专门实验；后续HTTP、设备/Modbus、CDC按真实来源契约评估，不提前填充虚假能力。

没有修改原服务，因此当前不需要对业务库执行回滚。未来**一旦新版本执行数据迁移/所有权切换，禁止只回退exe**：须先停止任务和Runtime，再按配对manifest恢复旧程序、核心数据、采集数据、身份和配置；不能让旧计划在新所有权数据上复活。跨库备份不是分布式同一时点快照，须在停用写入的维护窗口内操作。

## 7. 证据与复现

证据根：`backend/dist/evidence/collection-20261201`。

- `candidate-build-final.log`：最终全量测试、编译、登记、压实日志。
- `candidate-final-audit.json`：整包/源码/版本仓/逐表保全结果，仅hash与行数，不导出行内容。
- `source-checkpoint.json`：本地源码快照校验。
- `compatibility-external.log`：18项兼容专项。
- `ownership-pair-external.log`：14项接管/外库还原专项。
- `database-process-crash-final/report.json`：最终3项强制中断实验。
- `ui-metadata-invalidation.json`、`ui-ownership-review.json`及已有UI截图：夹具交互边界。
- `final-process-state.json`：运行保护核对，不含命令行口令。

复现工具（从权威源码根执行，使用backend/.venv/Scripts/python.exe）：

- `docs/development/validation/collection_crash_replay.py --output <新的隔离证据目录>`：独立worker故障恢复，不启动HTTP服务。
- `docs/development/validation/audit_collection_candidate.py --source <来源包根> --candidate <候选包根> --output <审计JSON>`：只读候选审计，不启动/切换任何服务。

**长期目标保持active。自动回归和本地候选门禁已通过，不把受保护运行服务、缺少2012实机或真实业务条件的门禁伪装成完成，也不因此重复等待“继续”才做无依赖工作。**


## 8. 当前交付节点：release-20261201-152537（15:34更新）

### 新增能力

已发布任务明确归档、只读归档历史与详情返回；归档前要求计划停用且无运行/排队/停止中任务。归档保留发布、采集数据、水位、会话和旧考勤接管状态；仍保护历史引用，新增 collection_task_retirement_v1 版本能力。详情见 JEV-COLLECTION-RETIREMENT-20261201.md。

实际Runtime视觉复测发现归档操作列裁切，修复后时间统一UTC+8显示到秒，使用独立紧凑列宽。1280px与480px视口实测，表容器clientWidth/scrollWidth分别725/725和411/411，操作按钮完整可见。

### 身份及回滚记录

| 项目 | 当前值 |
|---|---|
| 本地完整候选 | E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261201-152537\jev-workspace |
| 用户入口 | Jev.Launcher.exe；内部Runtime/jev-runtime.exe，不新增用户入口 |
| Git基线 | c46b49683f52f70f4fee092dca645d83708983eb，保留dirty源码及前序改动，未提交远程 |
| 源码指纹 | 4d20d94a9ee86cb44779bbcd105a4666e010bf1bcc44d4cb9e29621bde9d8f7b |
| 固定输入 | 422文件 |
| 版本仓content_hash | cc8cf6345900a872d23732aeae479aaeafc17e1b5b2db07d400530951459212d |
| 整包校验 | 793文件集合与hash通过，运行实验后再次核验通过 |
| 不可变文件 | 779文件，446662885字节，已硬链接去重，待压实数0 |
| 数据保全 | 与091351核心15张表、采集1张表逐表行数/内容hash一致；两库完整性通过且独立可写 |
| 本地源码快照 | backend/dist/evidence/collection-20261201/source-checkpoint-release-20261201-152537.zip |
| 快照大小/SHA256 | 1323065字节；5a69b99e15868d8de912c01b3e0e8944c159463f53c54afdaa4ec9f6e9fe7231 |
| 签名/发布 | unsigned，本地联调候选；未远程发布、未替换正式安装 |

145247保留为前一关键阶段；151238保留为发现布局问题的中间节点。两者均不冒充最新源码。候选保留历史业务配置，不得直接作为公开资产上传。已迁移数据的回退仍要求第6节配对恢复，不得仅换exe。

### 当前验证结果

- 后端全量 **1236 passed，0 skipped，241.80秒**，1项既有httpx弃用提示。构建显式启用本机MSSQL2019/MySQL8及真实Mosquitto测试。
- 前端 **335 passed，0 skipped**；ESLint/Vite通过，既有大于500KB分块提醒仍在。
- GUI自动回归 **142 passed**；本轮未把自动测试说成真实托盘手动验收。
- 新增归档后端11项、前端3项已纳入全量。
- 真实打包Runtime独立实验：本机认证初始化；匿名拒绝/JWT登录；DDL预览不写入；显式初始化；草稿/发布/归档；归档后不能执行/修改/删除引用；重启保留历史且无自动采集；两次所属Runtime正常停止。最终report passed=true、stopped=true。这是实际exe，不是TestClient；新建隔离数据根，无正式数据拷入、无真实钉钉调用。
- 真实Web连接上述打包Runtime：登录前置及返回采集页、归档详情两级返回、实际保存草稿、确认发布、确认归档及历史列表；未点击执行，不触发合成凭据的外部请求。
- 两轮带浏览器等待的测试会话在续接时未留下完整停服报告，仅作为API/Web证据；随后单独连续执行无等待的生命周期实验，已取得退出码0、最终报告和两次正常shutdown日志。没有用丢失会话推断成功。
- 15:33现场复核JEV Runtime/Launcher/Mosquitto进程列表为空，8766/18941/18942无监听。本轮没有停止原业务服务：开始隔离实验前原进程已不存在。

### 证据（统一位于backend/dist/evidence/collection-20261201）

- candidate-build-retirement-layout.log：最终构建与1236/335/142回归。
- candidate-retirement-final-audit.json：整包/源码/版本仓/数据保全。
- source-checkpoint-retirement-final.json：源码快照复核。
- packaged-retirement-lifecycle/report.json及data下Runtime日志：真实exe完整生命周期。
- ui-runtime-retirement-final-review.json、ui-runtime-retirement-final.png：真实页面与布局证据。
- retirement-final-process-state.json：最后进程与端口核查。
- candidate-build-retirement-first-failed.log：旧UI断言失败保留；ui-runtime-retirement.png保留布局问题原图。

### 尚未闭合

真实钉钉授权/分页/更正及NX固定表业务读取、SQL Server2012实机、用户生产MQTT、正式数据迁移/切换、真实GUI托盘全链路仍不能由本轮隔离测试替代。需求逐项状态见 JEV-COLLECTION-ACCEPTANCE-MATRIX-20261201.md。P4仍按真实协议契约另行展开，不为了宣称完成提前开放HTTP/设备/CDC。


## 9. GUI真实生命周期补验（2026-12-01 15:43）

使用152537的779个不可变文件硬链接构造独立验收根，只写安全本机测试配置；不复制业务数据库、不切换正式安装，不修改开机启动设置。

1. GUI“启动服务”成功：Runtime PID22440，127.0.0.1:18942。
2. 点击窗口X后主窗口从可见列表消失，原Runtime继续监听。
3. 再次打开同一Jev.Launcher.exe，恢复原窗口和原Runtime，没有另启服务。
4. 点击“退出 JEV”，确认框明确说明先停止服务；取消退出后显示“服务状态未更改”，Runtime仍运行。
5. 再次退出并确认，service.log于15:42:12记录正常shutdown和Finished server process；15:42:26复核JEV进程与8766/18941/18942监听均为空。
6. 退出后重新只读审计原候选：793文件hash、779不可变文件、源码指纹、版本仓content_hash和历史库保全均保持一致。

限制：桌面工具未暴露任务栏托盘窗口，本轮没有点到托盘右键菜单；通过重新打开入口恢复窗口后测试了GUI退出。不能将其称为“托盘菜单点击实测通过”，也没有测试系统重启后的开机启动。工具恢复时出现窗口geometry和modal索引不可用，刷新观察并使用当前截图坐标后成功；不归类为产品故障。

证据：backend/dist/evidence/collection-20261201/gui-lifecycle/{report.json,ui-observations.json,after-window-close.json,after-exit.json,.logs/service.log}；candidate-after-gui-audit.json。独立测试数据根保留为证据，不是新候选版本；本次未改产品源码、未重建候选。


## 10. 钉钉来源预览候选（2026-12-01 16:32）

### 本次范围与身份

- 最新候选：`backend/dist/candidates/release-20261201-162425/jev-workspace`，唯一用户入口仍为根目录`Jev.Launcher.exe`。
- 152537不包含来源预览；161007包含首版预览但存在成功提示红色和父错误残留，162425已修正。不能把旧候选当新功能包。
- 预览无需目标库，只读指定一人一天首批最多5条，来源/适配器/目标行三列脱敏，不读通讯录、不翻页、不写目标；范围详见 JEV-COLLECTION-DINGTALK-PREVIEW-20261201.md。
- Git基线仍`c46b49683f52f70f4fee092dca645d83708983eb`，dirty工作树未重置、未提交或远程发布。
- 源码指纹：`4216c807a9c17f6900c925a38e30b1503326e6105fb66fdd9952b9148532d98b`，426个固定输入。
- 版本仓content_hash：`ceba16e62ce7dadc3715e7f82a53c5bdc74d797843d8a0419abc751fad07676e`。
- 不可变内容779文件、446673046字节，已硬链接去重；二次审计待链接数0。整包793清单文件完整、hash一致。
- 核心15表与采集1表相对091351基线逻辑内容/行数完全一致，integrity_check通过；未修改来源库业务内容。

### 分次回归，不合并掩盖跳过

| 轮次 | 结果 | 说明 |
|---|---|---|
| 161007完整构建 | 后端1260通过、0跳过；前端338通过；GUI142通过 | 启用真实本机MSSQL2019/MySQL8及本地Mosquitto |
| 162425最终构建 | 后端1240通过、20显式跳过；前端339通过、0跳过；GUI142通过 | 本次未注入外部测试配置，未重跑20项外部环境用例；不能声称此轮无skip |
| 输入逐文件对比 | 后端源码/测试/依赖/打包输入完全相同 | 两次仅editor.js、styles.css、前端预览测试三文件不同；上一轮外部测试证据可追溯，但不冒充本轮执行 |
| 修正后真实Web交互 | 父错误清空；成功绿/读取灰/失败红；读取中关闭及迟到结果通过 | 源码Runtime+合成钉钉上游，不是真实钉钉授权 |
| 最终打包Runtime | 8组检查通过 | 独立空数据根；匿名拒绝/JWT、预览确认/参数/CAS/无凭据拒绝、DDL预览、初始化、草稿发布归档、重启历史与两次正常停服 |

前端ESLint/Vite通过；既有大于500KB分块提示仍在。后端既有httpx弃用提示1项。首次最终构建调用误把统一JEV_SC输入放入遗留SourceAttendanceDatabase，预检查拒绝，修正为统一核心输入后成功；没有为绕过校验改构建规则。

### 数据、进程与回滚

- 预览UI测试使用全新独立数据根，合成记录未进入任务/执行/采集表；两次report均tasks/runs为空，资源revision仍1。
- 最终打包Runtime的PID25808及22788分别于16:31:01、16:31:04正常shutdown；16:32核查JEV进程及8766/18941/18942监听全部为空。
- 运行后重审原候选793文件、核心和采集库保全未变；未替换正式安装，未迁移真实业务配置。
- 本次仅预览与前端修正，不新增持久数据结构；需要撤回预览可选择152537阶段节点。但若已实际执行旧新接管、创建新能力任务或修改业务库，仍须按本文回滚节点要求，以程序+匹配数据/身份快照恢复，不允许用旧程序直接打开不支持的数据。
- 本地源码快照`source-checkpoint-release-20261201-162425.zip`：426输入、1332404字节，SHA256 `eb489c8613223b51250e6f58f25d79cddc78d1a956931d982a2103e0e4fa38ae`。这是本地回滚证据，不含业务库，也不是完整安装备份。
- 本地候选含保留的历史配置，不能直接上传公开仓库或作为公开便携包。

### 证据入口

以下均位于`backend/dist/evidence/collection-20261201/`：

- candidate-build-preview.log / candidate-build-preview-final.log：两轮构建及分次计数。
- source-checkpoint-preview-final.json：固定输入、两候选差异和快照hash。
- candidate-preview-final-audit.json / candidate-preview-after-runtime-audit.json：前后整包及数据比对。
- preview-ui / preview-ui-final：桌面/窄屏截图、交互记录与合成来源报告。
- packaged-preview-final/report.json / data/.logs/service.log：最终Runtime API、重启和正常停服。
- preview-final-process-state.json：最后进程/端口为空。

真实钉钉/NX、SQL Server2012、生产MQTT、正式数据迁移，以及GUI托盘右键/Windows开机实际验证仍独立待验；不因本地回归通过将长期目标标记全部完成。P4 HTTP/Modbus/CDC须真实来源契约另行评估。


## 11. 在线来源预览候选：release-20261201-171511

### 修正完成度与交付

续审R2第4.1节发现MQTT限时采样和数据库少量行预览之前并未实现，离线JSON解析/字段发现不能替代。现已补齐并通过本机回归；162425及之前候选不包含这些新功能。完整边界见 JEV-COLLECTION-SOURCE-PREVIEWS-20261201.md。

| 项目 | 结果 |
|---|---|
| 候选入口 | backend/dist/candidates/release-20261201-171511/jev-workspace/Jev.Launcher.exe |
| 状态 | 本地未签名联调候选，未远程发布 |
| Git基线 | c46b49683f52f70f4fee092dca645d83708983eb，保留dirty工作树 |
| 源码指纹 | f65074ec0656acc069e4815588614eb1d20e319b72479f68eeec2108018b3df6 |
| 固定输入 | 434文件 |
| content_hash | 20bae193a06489a4de8486f9a5a2c0f4a7b3e76b4350dd333667ed5171c7c866 |
| 程序内容 | 779不可变文件、446692947字节，已硬链接去重 |
| 整包 | 793清单文件前后两次校验一致，文件集合无多余/缺失 |
| 历史库 | 核心15表/采集1表相对091351行数及逻辑内容一致，integrity_check通过 |
| 后端完整构建 | 1298 passed，0 skipped，259.96秒；1项既有httpx弃用提示 |
| 前端 | 345 passed，0 skipped；ESLint/Vite通过，既有大块提醒仍在 |
| GUI自动回归 | 142 passed；本轮未做桌面窗口自动退出测试 |
| 隔离打包Runtime | 9组检查：JWT、三类预览门禁、DDL预览/初始化、保存发布归档、重启保留和两次正常停服 |

### Web与外部环境证明边界

MQTT真实本机Broker的TLS/鉴权/无消息/并存会话测试；SQL Server2019/MySQL8随机测试库只读预览及原流水测试，均在本轮完整构建执行，无skip。Web页面使用实际前端+源码Runtime，MQTT是真实本机Broker，数据库是明确合成传输；不能把不同实验拼成“打包exe真实外库浏览器E2E”。480px两类预览窗口无横向溢出，返回与迟到结果已核对。

最初mqtt-preview-ui跨用户消息中断，无最终报告；source-previews-ui到600秒安全期限后正常结束，其最后一次错误是网络断开而非来源失败。source-previews-ui-final重新核验了真实页面错误/空结果/关闭/窄屏，报告与正常收尾证据齐全，不覆盖历史失败证据。

### 回滚节点和宿主保护

- 源码快照：source-checkpoint-release-20261201-171511.zip，434文件、1350356字节；SHA256 `9d91d4a626366848538717689c723b2213760e4b1defbe9ec68abe2976f3bf63`。快照不含业务库、不是完整灾备。
- 新增预览没有持久化结构变更；若只撤回本轮预览，可回到162425。若已操作真实业务，仍须程序+配套身份/配置/数据库快照恢复，禁止无匹配备份倒退。
- 没有覆盖正式安装、没有迁移生产业务数据、没有提交或远程发布。候选含历史配置，不能直接上传公开仓库。
- 用户反馈Codex退出后已写入AGENTS和用户偏好约束：不得关闭/重启Codex，不按Python/Node/浏览器等通用名称杀进程。此次仅正常停止隔离Runtime及精确Popen子Broker，未关闭浏览器标签。
- 17:40现场核对JEV与Mosquitto进程、8766/18941/18942监听全部为空，未操作Codex退出。用户报告的Codex退出根因仍未查明，不据工具中断猜测。

### 证据

证据根 backend/dist/evidence/collection-20261201/：
- candidate-build-source-previews.log：全量构建与外部测试。
- mqtt-preview-backend-final.log、database-preview-unit.log、database-preview-external.log：专项。
- source-previews-ui、source-previews-ui-final：截图、ui-observations、report、shutdown。
- packaged-source-previews/report.json、data/.logs/service.log：打包Runtime及正常停服。
- candidate-source-previews-audit.json、candidate-source-previews-after-runtime-audit.json：前后完整性/保全。
- source-checkpoint-source-previews.json、source-previews-final-process-state.json：源码回滚和现场状态。

### 未闭合项不能改写为外部阻塞

R2第4.1节“不完整草稿暂存”和“来源结构确认后进入目标区”仍有本机可做的交互/契约工作。现有save严格校验TaskDefinition，来源可以先预览但不能持久化缺少目标的半成品；当前目标区同时可见。凭据独立轮换也尚未作为独立功能验收。继续推进这些实际缺口，不把剩余工作全部推给真实环境门禁。

## 12. 编辑暂存与来源分步候选 release-20261201-182309

本节点替代171511作为最新已验证候选；未覆盖正式安装、未远程发布。

### 交付与身份

- 入口：backend/dist/candidates/release-20261201-182309/jev-workspace/Jev.Launcher.exe。
- Git基线：c46b49683f52f70f4fee092dca645d83708983eb（dirty源码另行固定）。
- source_hash：573937914fc9972ce1f37fa521da3ce11e7c27d101ff810fca56ef5c45d4996e。
- release-store content_hash：82e6b5566763696513a6d2e80492dcb8bc1a5a945d4a1970627545bc95e15e2b。
- 439输入文件；整包793文件前后两次清单/大小/SHA256核对通过。
- 779不可变文件、446708162字节，已硬链接登记去重，待链接数0；业务库无硬链接。
- 相对091351基线，核心15表/采集1表的行数及逻辑内容一致，integrity_check通过。

### 回归

| 验收层 | 结果与边界 |
|---|---|
| 后端完整构建 | 1328 passed，0 skipped，264.14秒；1项既有httpx弃用提示 |
| 前端 | 351 passed，0 skipped；ESLint/Vite通过，>500KB分块提示仍在 |
| GUI | 142 passed；本节点没有新增桌面退出自动操作 |
| 本机外部环境 | 同次构建显式启用SQL Server2019、MySQL8、Mosquitto；无skip；不是生产或2012验收 |
| 源码Runtime Web | 三种来源暂存/恢复/严格转草稿、两步返回、数据库重新发现和字段选择、删除通过；数据库传输合成；三任务均未发布、零执行 |
| 最后UI补验 | 两份独立MQTT暂存、零任务/执行，普通说明灰色；480px窗口clientWidth=scrollWidth=445；显式结束 |
| 打包Runtime | 11组检查：JWT/预览门禁/DDL/保存发布归档/暂存CAS/重启保留/纯来源校验/严格原子转换/三次正常停服 |

首次Web实验1200秒安全期限到期后正常停止；该目录末尾final-target-neutral.png为停服后的网络失败，不计成功截图。checkpoint-ui-final重新验最后代码的颜色/复制/窄屏并显式正常收尾，不覆盖失败证据。

### 回滚节点

- 源码快照：backend/dist/evidence/collection-20261201/source-checkpoint-release-20261201-182309.zip。
- 439文件、1339212字节，SHA256：1103782555164a3c8ace5587fcfdb8c2e16005b7f503194957eaadc6c153cc1e。
- **新增持久暂存能力 collection_editor_checkpoint_v1**。包含暂存的核心库要求相应版本能力；不能拿171511及以前程序直接打开新库。回滚程序与配对身份/配置/数据库快照，不仅回退exe。
- 此源码快照不含业务库、不是完整灾备。候选含历史配置，禁止直接上传公开仓库。

### 证据

backend/dist/evidence/collection-20261201 下：
- candidate-build-checkpoints.log
- candidate-checkpoints-audit.json、candidate-checkpoints-after-runtime-audit.json
- source-checkpoint-editor.json
- checkpoint-ui-observations.json、checkpoint-ui、checkpoint-ui-final
- packaged-checkpoints/report.json、data/.logs/service.log
- checkpoint-final-process-state.json

18:31:36（工具本机+08:00）最终核对：JEV/Mosquitto进程与8766/18941/18942监听均为空。只操作本轮精确子进程；浏览器标签保留，未退出/重启Codex。用户反馈Codex退出的根因仍未确认。

### 未闭合项

R2第4.1节不完整暂存与来源优先分步编辑在本候选落地。凭据独立轮换/运行修订审计仍未完成，已明确下一阶段实施契约，不把已发布引用冻结当轮换完成。真实钉钉/NX、生产MQTT、SQL Server2012、正式数据迁移与托盘右键/Windows开机实际验收继续保留各自门禁。长期目标保持active。

## 13. 凭据轮换候选 release-20261201-190747

本节点为最新完成验证的候选。没有覆盖正式安装、没有迁移生产数据、没有提交或远程发布。

### 身份与数据保全

- 入口：backend/dist/candidates/release-20261201-190747/jev-workspace/Jev.Launcher.exe。
- Git基线：c46b49683f52f70f4fee092dca645d83708983eb；dirty源码按444个构建输入文件固定。
- source_hash：02ee2d8cf00e7a1eded273187f2ff4b8f49691842104cf3b10f1391ad020731e。
- release-store content_hash：be14eb52a8dc15482c2a5521f124364e9a33f0f3d4255d90681754449ce3ed11。
- 整包793文件前后两次清单/大小/SHA256一致；779不可变文件、446730337字节，已硬链接登记去重，待链接数0。
- 091351基线核心15表/采集1表的行数及逻辑内容一致，integrity_check通过；业务库无硬链接。

### 回归结果

| 验收层 | 结果与范围 |
|---|---|
| 后端完整构建 | 1367 passed，0 skipped，264.97秒；1项既有httpx弃用提示 |
| 前端 | 361 passed，0 skipped；ESLint/Vite通过，既有>500KB提示仍在 |
| GUI | 142 passed；本节点没有GUI源码改动或桌面退出动作 |
| 本机真实连接 | 同次构建启用MSSQL2019/MySQL8/Mosquitto；新增随机只读账号及临时Broker密码轮换、旧凭据失败、新凭据成功证明 |
| Web回归 | 双输入/眼睛/确认取消、中断核对、计划门禁、CAS409清空新密码、删除后独立审计、返回与480px布局通过 |
| 打包Runtime | 13组检查：含JWT/来源预览/DDL/保存发布归档/暂存重启保留/凭据确认及CAS/同密码拒绝/审计重启保留/四次正常停服 |

Web使用合成应用、合成中断记录及明确的合成数据库传输；没有真实钉钉调用。首次480px审计表格溢出，证据保留；修复后clientWidth=scrollWidth=445，最后新实例补验通过。两个UI实例均显式ui-done正常结束，不把工具会话终止冒充正常停服。

### 回滚节点

- 源码快照：backend/dist/evidence/collection-20261201/source-checkpoint-release-20261201-190747.zip。
- 444文件、1355616字节；SHA256：ed925306438b6b78afbc0dddb1c6bd56c33d413430b4d2eb76273bf35b71250d。
- 新能力collection_credential_rotation_v1；已产生轮换审计的核心库不能直接交给182309及以前程序打开。按程序+配套核心配置/身份/采集数据库快照恢复，不只换exe。
- 审计不保存旧密码或密文，不提供“一键恢复旧密码”；需要恢复凭据时重新明确轮换，或使用已验证配对灾备流程。
- 候选包含历史配置，不可直接上传公开仓库；源码快照不含业务库、不是完整灾备。

### 证据

backend/dist/evidence/collection-20261201：candidate-build-credentials.log、credentials-real-external.log、credentials-frontend-final.log、credential-ui-observations.json、credential-ui、credential-ui-final、packaged-credentials/report.json及服务日志、candidate-credentials-audit.json、candidate-credentials-after-runtime-audit.json、source-checkpoint-credentials.json、credentials-final-process-state.json。

19:17:18（工具本机+08:00）最终核对：JEV/Mosquitto进程与8766/18941/18942监听均为空。没有关闭/重启Codex，没有关闭用户浏览器标签。

### 持续目标与下一缺口

凭据独立轮换/审计/运行资源修订已在本节点闭合。R2全目标仍未完成：继续核对“确认来源记录结构”的证明链和适配器版本固定，不将纯输入校验当作真实来源验证；真实钉钉/NX、生产MQTT、MSSQL2012、正式数据迁移及托盘右键/Windows开机实际验收仍各自保留门禁。

## 14. 2026-12-02 续接节点

最新本地候选release-20261202-074729；来源确认与适配器契约补齐已通过1422后端/367前端/142GUI（无skip）、13组打包Runtime、793整包双审计及历史数据库保全。完整身份、源码快照、修复过程、外部门禁及Codex保护证据移至同目录JEV-COLLECTION-CANDIDATE-ACCEPTANCE-20261202.md。未远程发布。
