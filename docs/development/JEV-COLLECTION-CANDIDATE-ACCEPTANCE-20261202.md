# 通用采集候选验收：来源确认与适配器契约

记录时间：2026-12-02 07:54（执行主机+08:00）。本节点仍为本地候选，不是远程发布或真实业务验收。

## 候选入口与身份

唯一用户入口：
`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261202-074729\jev-workspace\Jev.Launcher.exe`

| 项目 | 值 |
|---|---|
| 候选 | release-20261202-074729 |
| Git基线 | c46b49683f52f70f4fee092dca645d83708983eb（工作树未提交改动单独固定） |
| source_hash | 4965c4cccf48bebf3bdd84299783154baba7ceb09cec1c7707c2864b52c97238 |
| content_hash | 2052b965d96422978ab1ec6c3d7300c84cc60b0efbd7d9cbda839f5df4311090 |
| 构建输入 | 449文件，构建前后hash一致 |
| 整包复核 | 793文件，打包Runtime验收前后两次大小/hash/文件集合一致 |
| 去重 | 779不可变文件，446737718字节，待链接0；业务库不硬链接 |
| 配置基线 | release-20261201-091351，PreserveTaskConfiguration；核心15表/采集1表行数与逻辑内容一致，integrity_check通过 |

## 本节点实现

1. 钉钉固定协议、MQTT成功临时订阅解码、数据库真实元数据指纹三种来源确认依据。
2. 600秒/256项内存编辑凭证，绑定来源/版本/全局及资源凭据修订；Web保存再校验。返回来源、改变、重开、过期不能沿用结果；暂存不保存凭证。
3. 严格适配器整数v1，旧缺省仅v1；规范化比较避免无修改重复发布、旧新交接误判；运行记录新增适配器身份；未知版本拒绝与受管回滚能力。
4. 更正上一审计：三类Source原本已有adapter_version，不是仅目录有版本。只补实际缺口，不添加重复顶层字段。
5. 来源确认不是JWT/安全授权；旧API无凭证草稿兼容保留，不宣称永久来源验证；旧发布不被强制在线迁移。详细边界见JEV-COLLECTION-SOURCE-CONFIRMATION-20261202.md。

## 回归结果

| 层次 | 结果 |
|---|---|
| 后端完整构建 | 1422 passed、0 skipped；254.72秒；1项既有httpx弃用提示 |
| 前端 | 367 passed、0 skipped；ESLint/Vite通过；既有>500KB chunk提示 |
| GUI | 142 passed；本节点没有修改GUI实现，没有桌面退出动作 |
| 实际本机外部连接 | 同次构建启用MSSQL2019/MySQL8/Mosquitto；新增真实数据库元数据确认和真实临时Broker确认/修订失效测试 |
| 浏览器 | 明确确认门禁、MQTT无消息/未知二进制不放行、JSON成功进入目标、返回重验、暂存恢复、保存未发布草稿；钉钉固定结构提示、数据库来源→目标/暂存通过 |
| 打包Runtime | 13组检查全部通过；包含JWT、来源预览门禁、DDL、保存/发布/归档、暂存重启保留、确认凭证伪造/重启/修订失效拒绝、未知适配器拒绝、凭据轮换/审计重启保留；4次正常停服 |

浏览器曾暴露真实缺陷：请求期间控件禁用导致FormData为空，确认后无法进入目标。已修复恢复控件后同步读取并校验当前来源，修复后重新完成成功与保存路径，不把失败首轮当成功。

UI的数据库传输为明确合成fixture；MQTT为真实本机临时Broker与合成消息；钉钉不发真实请求。真实MSSQL/MySQL由独立外部用例验收。UI报告中的中断记录为此前专门构造的fixture，不是本轮失败采集或重投。

## 回滚节点与数据边界

构建输入快照：
`backend/dist/evidence/collection-20261202/source-checkpoint-release-20261202-074729.zip`

- 449文件，1365476字节。
- SHA256：6ada5437134bbce3a390b6c68f5cb1135216c8014af925585f21d805ebcc53ac。
- 与候选SOURCE-STATE逐文件校验一致；快照不含业务库，不是完整灾备。
- 新写入adapter_contract=1后，受管回滚必须具备collection_adapter_pinning_v1。直接回到190747及以前需要配套恢复程序与核心/采集库备份，不能只换exe。
- 现有190747等关键节点没有删除；本次未清理历史候选，没有复制业务数据到公开仓库。
- 未替换正式安装、未生产迁移、未启用真实计划、未提交/发布远程。候选保留历史配置，不可直接作为公开下载资产。

## 现场收尾与Codex保护

2026-12-02T07:54:30.4914706+08:00核对：JEV/Mosquitto及本轮测试进程为空；8766/18941/18942监听为空；Codex进程仍在（2项）。本轮没有关闭/重启/终止Codex或用户浏览器；保留验收标签页。用户此前观察到退出的根因仍未确认，本记录不推断历史原因。

## 仍未完成，不降低验收标准

- 真实钉钉授权/记录→JEV_SC→NX核对、生产MQTT/ACL、MSSQL2012实机。
- 正式数据迁移需操作者预览确认；Windows开机与托盘右键实测未由本轮替代。
- 细粒度来源维护/使用/发布/执行/DDL分权未实现；当前admin-only，现状矩阵与后续设计见JEV-COLLECTION-AUTHORIZATION-BOUNDARY-20261202.md。没有擅自新增身份系统。
- P4通用HTTP/Modbus/CDC仍按真实需求另定，不伪装已经支持。

长期目标保持active，不能以本候选通过标记R2所有业务目标完成。

## 证据目录

`backend/dist/evidence/collection-20261202/`

- candidate-build-source-confirmation.log：完整前后端/GUI/外部回归和构建。
- candidate-source-confirmation-audit.json、candidate-source-confirmation-after-runtime-audit.json：双次整包/去重/数据库保全复核。
- packaged-source-confirmation/report.json及data/.logs/service.log：13组打包验证及正常停服。
- source-confirmation-ui/observations.json、report.json、shutdown.json及截图：交互与收尾记录。
- source-checkpoint-source-confirmation.json：源码快照身份。
- source-confirmation-final-process-state.json：最终进程与端口状态。

---

## 续接候选 release-20261202-080837：有限任务取消修复（2026-12-02 08:16）

本节为最新候选；前文074729完整保留为上一回滚节点。无Web布局/GUI功能改动，本次不重复声称新的浏览器视觉验收。具体缺陷和边界见 JEV-COLLECTION-CANCELLATION-20261202.md。

### 入口及验证

唯一用户入口：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261202-080837\jev-workspace\Jev.Launcher.exe`

| 检查 | 本轮结果 |
|---|---|
| 后端完整回归 | 1437 passed，0 skipped，261.20秒；比074729新增15项取消回归 |
| 前端完整回归 | 367 passed，0 failed，0 skipped；ESLint/Vite通过 |
| GUI回归 | 142 passed |
| 外部测试环境 | 同次构建提供本机MSSQL2019、MySQL8和Mosquitto测试配置；随机测试数据库/账号与临时Broker，不访问真实业务来源 |
| 打包Runtime | 独立数据根13组检查，4次正常停服；JWT/来源确认/归档/暂存/凭据轮换重启均通过 |
| 包完整性 | 启停前后双审计793文件；779不可变文件以硬链接去重，逻辑446738355字节，待链接0 |
| 历史数据库保全 | 对比091351：核心15表及采集1表的行数、逻辑内容完全一致，integrity_check通过；业务库无硬链接 |
| 最终进程/端口 | 08:16:14 +08:00，JEV/临时Mosquitto及8766/18941/18942监听为空；既有两项Codex进程仍在 |

修复覆盖真实客户端传输路径的合成响应、两类等待、分页/分批、手动取消/服务关闭、保留历史和提交后不误标取消。打包Runtime测试未向真实钉钉发请求，不能替代真实业务验收。

### 源码与回滚身份

- Git基线：`c46b49683f52f70f4fee092dca645d83708983eb`，工作树仍包含未提交的先前改动；不声称已有新远程提交。
- source_hash：`6170db401b39e66c0b51b8c485b61e63652d385b5f17a27c2c2c8d4f9cb97780`，450构建输入。
- content_hash：`779a918e1e5212c4169a4f0015681bc704a8d0bf736ce4c860090b41491e8130`。
- 源码快照：`backend/dist/evidence/collection-20261202/source-checkpoint-release-20261202-080837.zip`，1385940字节。
- 快照SHA256：`678d41bdd0f2e1c70e6b4483502bfbf7b99c8992e6910b2707ebbe9bcc95a3b1`。压缩包校验及每项源码hash复核通过；不含业务数据库，不是完整部署灾备。
- 回滚程序节点：074729保留，数据库契约未变。实际切换仍须先停止当前Runtime、备份当前数据，再经受管兼容性校验切换；不能双版本并启，不能以候选附带数据库覆盖更新后的正式数据。

### 证据及限制

证据均在 `backend/dist/evidence/collection-20261202/`：
- candidate-build-cancellation.log：完整构建；首次误用Windows PowerShell5的入口参数错误单独留存在candidate-build-cancellation-shell-preflight.log，随后以pwsh正确构建成功，未修改构建代码绕过门禁。
- candidate-cancellation-audit.json / candidate-cancellation-after-runtime-audit.json：两次包/数据/去重核验。
- packaged-cancellation/report.json 与 data/.logs/service.log：打包回归、重启与正常停服。
- source-checkpoint-cancellation.json：源码快照身份。
- cancellation-final-process-state.json：最终现场。
- codex-application-event-check.json：有限范围只读事件检查；无匹配不证明用户未经历退出，不归因于采集缺陷。

警告保留：Vite既有大chunk警告、httpx/Starlette弃用警告；targeted Ruff检查另有3处I001导入排序（含既有resources排序），不声称完整Python lint通过，构建冻结期间未作格式化漂移。

本候选为unsigned本机验证节点，没有覆盖正式安装、自动迁移、远程发布或上传历史配置。真实钉钉→JEV_SC→NX、生产MQTT、MSSQL2012、正式迁移确认及真实托盘/开机验收继续独立开放；细粒度分权仍仅设计。长期目标不标全完成。

---

## 最新候选 release-20261202-090223：钉钉恢复与诊断闭合（2026-12-02 09:12）

唯一用户入口：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261202-090223\jev-workspace\Jev.Launcher.exe`。

本节点替代前述080837作为最新本机可验候选；080837保留为前一已完整验收回滚节点。未远程发布，不覆盖正式安装。具体协议行为和官方依据见 JEV-COLLECTION-DINGTALK-RECOVERY-20261202.md。

### 产品改动

1. 固定只读接口的失效token单次刷新、TTL与并发缓存保护；直接测试token不切换身份；预览不超两次请求。
2. 按数值errcode及88的sub_code/subCode判断，移除errmsg模糊重试；权限/额度不重试，限流有限退避，忙碌最多3次重试。
3. 畸形页、非对象行、缺失/重复/非法游标明确失败，不静默丢弃当前窗口；目标历史保持，不fallback。
4. 分类中文提示及有界数字平台码，原始平台文案/秘密不进入摘要。Web结果全文换行，采集页窄屏局部约束，不改变其他模块布局。
5. 目标已提交则仍completed且清除旧停止提示。
6. 构建期间复现空占位共享对象1024链接上限；零字节独立创建，非空继续对象去重，避免靠删除候选解决。

### 最终证据

| 门禁 | 结果与范围 |
|---|---|
| 后端完整回归 | 1513 passed，0 skipped，281.71秒；比080837新增76项 |
| 前端完整回归 | 370 passed，0 failed/skip；ESLint/Vite通过 |
| GUI自动回归 | 142 passed |
| 定向静态检查 | basic/errors/resources/service/preview及取消、恢复、service测试Ruff通过；上一轮3处I001已修复，不声称全仓库lint |
| 外部驱动/Broker | 同次构建配置本机MSSQL2019/MySQL8/Mosquitto，实际隔离测试无skip；非生产来源 |
| 最终浏览器 | 090223自身前后端，1280与480px下处理建议/数字码全文、表内横向滚动、返回/重进/刷新、登录重定向通过；合成adapter记录由源码生成，打包后读取渲染，不是真实钉钉 |
| 打包Runtime回归 | packaged-dingtalk-recovery-final 13组通过，4次正常停服；最终UI实例另1次正常停服 |
| 包完整性/去重 | 启停前后793文件集合/hash一致；779不可变文件中764非空硬链接、15空占位独立；去重逻辑446742976字节、待链接0 |
| 数据保全 | 对比091351核心15表/采集1表逻辑数据一致、完整性通过，业务库无硬链接 |
| 最终现场 | 09:11:59+08:00 JEV/Mosquitto及8766/18941/18942监听为空；原两项Codex进程仍在；未请求Codex/浏览器退出 |

### 失败与重验，不掩盖中间结果

- 082928：后端1512/前端368/GUI142构建通过，但宽屏结果列ellipsis遮住处理建议，视觉不通过；dingtalk-recovery-ui/observations.json为false。
- 083743：后端1512/前端369/GUI142构建通过；宽屏修复，但480px面板859px、结果不可完整滚到，视觉不通过；dingtalk-recovery-ui-fix保留。
- responsive-preflight：083743后端+源码前端，发现并修复上层min-width；仅预验不充当整包证明。
- 085349：后端1512/前端370/GUI142通过，但版本仓登记空文件硬链接上限失败，构建退出1；完整包与失败staging保留，不宣称纳管。
- 最终090223登记/压实及前后hash验证成功。所有旧中间包未删除，不作为推荐交付入口。

### 源码固定及回滚

- Git基线：`c46b49683f52f70f4fee092dca645d83708983eb`；工作树未提交变更按内容固定，不声称新提交或远程同步。
- source_hash：`ce8e436d3b1fe12d11f0784fbb71c719529aee18772888539707cc3603a16720`（452输入）。
- content_hash：`479228f2822185e34f354d17f3ef87ae8d94ed709ab99516f5f845659bad8282`。
- 快照：`backend/dist/evidence/collection-20261202/source-checkpoint-release-20261202-090223.zip`，1392798字节，SHA256 `da54d49975f5ffe33cc1d1cfd7bcedf087a579bd339223ea9e92e8b0d82596b1`；ZIP及每输入hash复核通过。只含构建输入，不含业务库，不是完整灾备。
- 回滚程序节点080837保留；先停当前Runtime、备份当前数据，再执行兼容性核验和切换，禁止双开、禁止候选库覆盖正式最新数据。新失败摘要字段是附加字段，不迁移任务/目标表；旧版展示通用message，不具有本轮恢复/严格页校验修复。

### 证据目录

均位于 `backend/dist/evidence/collection-20261202/`：
- candidate-build-dingtalk-recovery-store-fix.log（最终完整构建）
- candidate-dingtalk-recovery-final-audit.json、candidate-dingtalk-recovery-final-after-runtime-audit.json
- dingtalk-recovery-final-ui/observations.json、report.json、runs-dom.txt、return-dom.txt、wide.png、narrow.png
- packaged-dingtalk-recovery-final/report.json、data/.logs/service.log
- source-checkpoint-dingtalk-recovery.json、dingtalk-recovery-final-process-state.json
- dingtalk-official-source-provenance.json（公共官方文档URL及hash，不是实际API业务结果）

未完成边界不变：真实钉钉应用权限/记录→JEV_SC→NX，生产MQTT、MSSQL2012实机、正式迁移确认、真实托盘/开机验收；细粒度分权仍设计未实施。保留Vite大chunk和httpx/Starlette弃用警告。候选unsigned，无真实业务迁移，无远程发布。长期目标保持active。


## 2026-12-02 分权Web最终候选：release-20261202-101812

本段为最新阶段状态，覆盖此前“runtime未注册/Web待接入/新候选构建中”的记录；保留旧记录作为过程证据。

### 交付与验证

- 唯一用户入口：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261202-101812\jev-workspace\Jev.Launcher.exe`。本机候选，unsigned，未覆盖正式安装、未远程发布。
- 新增管理员Web采集账户管理、分组对象授权、同源登录/退出、角色导航/重定向与操作控件隔离；新账户默认停用且无权限。保留原JWT长度与GUI三菜单职责，不向业务库自动创建账号。
- 新完整构建再次通过后端 **1623**（0失败/0skip，302.35秒）、前端 **391**、GUI **142**。独立源码后端回归亦为1623（298.59秒）。两次同范围回归不相加。
- 本机MSSQL2019/MySQL8随机隔离库、Mosquitto显式启用；不是生产环境验收。GUI首次误用PATH .NET9失败后改用项目固定.NET10，完整构建也使用固定SDK。源码回归日志尾部UTF8读取失败是Windows编码问题，JUnit明确通过，原日志与UTF8副本均保留。
- 新包分权6组检查通过：cookie/JWT、对象过滤、跨模块拒绝、CSRF、停服重启后授权持久化、停用撤销已有令牌/拒绝新登录、归档保留草稿、零来源执行、前端资源字节核验；组数含2次正常停服，不当作6种业务验收。
- 既有打包采集回归13组通过：来源预览保护、只读DDL预览/显式SQLite初始化、保存发布归档隔离、暂存/契约凭证/版本、密钥轮换与审计重启保留；包含4次正常停服，不与测试条数混加。
- 真浏览器：源码隔离环境完成账号创建/编辑/停用/归档/旧会话撤权；最终包另验证前置登录保留账户页、归档审计展示、新增默认零授权、1280px和390px表单、关闭返回和退出。未测试全壳手机适配或真实Windows托盘/开机。
- 793个文件启动前后哈希一致；版本仓779个登记文件一致、去重待链接0。构建实际764文件硬链接去重，逻辑去重446783044字节；不将逻辑量冒充实测磁盘释放量。
- 相对091351原始保全库：`sqlite.db`15表/118行逐表逻辑hash相同，`JEV_SC.db`1表/0行相同，完整性通过，业务库各自独立文件未硬链接。没有真实考勤记录可供本轮业务核对。
- 构建成功后仅清理本次私有编译临时目录；未删除旧候选或失败证据。

### 固定来源与回滚节点

- Git基线：`c46b49683f52f70f4fee092dca645d83708983eb`。工作树仍含本阶段未提交改动，未擅自提交/推送。
- 464项构建输入 source_hash：`4b6857a5baa5e4f1423b99439cd4ac876f73519d6a010d607461b3ce34be8240`。
- content_hash：`5eaaef369eb2625d42fb24b6071ca2d348a36c32ef2c1859bfd2db40256b828d`。
- 源码快照：`backend/dist/evidence/collection-20261202/source-checkpoint-authorization-prebuild.zip`，1433090字节，SHA256 `5320761003d83607de5e7238ec84e9eb14e613c8e09bf1402501e8e3ffd79b2b`；ZIP及每输入hash验证通过，与候选身份一致。不包含业务库/本机凭据，不是完整灾备。
- 前一冻结节点090223保留，793文件再次复核不变；它不支持`collection_object_authorization_v1`。**写入新授权元数据后不能仅换回旧程序**。停服、配对备份，采用兼容程序或经确认恢复升级前配对数据；禁止旧库覆盖当前生产数据、双开或绕过维护控制器。

### 进程安全和外部门禁

最终只读现场：JEV/本轮测试/Mosquitto进程0，8766/18941/18942监听0；原ChatGPT主进程13428、codex26292/28720仍在，启动时间仍为12月1日。没有执行关闭、重启或终止Codex/浏览器；不能据当前存活反推用户过去退出的原因，根因仍未确认。

真实钉钉→JEV_SC→NX、生产MQTT ACL/会话、MSSQL2012实机、正式旧配置迁移、真实托盘/Windows登录启动仍未验。12项真实门禁模板仍全部not_run。P4的HTTP/设备/Modbus/CDC非本次实现范围，不伪装已支持。授权审计10000条容量处置/归档UI为已知限制，见账户操作说明。长期目标不标complete。

### 证据索引（统一在backend/dist/evidence/collection-20261202）

- `authorization-integrated-report.json`、`authorization-integrated-full.xml`、`authorization-integrated-full.log`及UTF8副本。
- `authorization-web-tests-final.log`、`authorization-web-build-final.log`、`authorization-gui-pinned-final.log`。
- `candidate-build-authorization.log`及`../builds/release-20261202-101812/build.log`。
- `authorization-web-ui/observations.json`、`report.json`、桌面/窄屏/撤权截图。
- `packaged-authorization/report.json`、`ui-observations.json`、账户/表单截图、返回DOM；`packaged-authorization-regression/report.json`。
- `candidate-authorization-audit.json`、`candidate-authorization-after-runtime-audit.json`。
- `source-checkpoint-authorization.json`、`authorization-rollback-candidate-check.json`、`authorization-final-process-state.json`。


## 2026-12-02 10:42 后续安全收口更正

新只读探针确认101812及此前采集MSSQL分支忽略tls_ca，encryption=require仅证明加密，不证明服务器证书身份校验。已有测试/包哈希/视觉结果保持为其对应范围的历史证据，不能据此宣称全部R2安全要求完成。正在按JEV-COLLECTION-MSSQL-TLS-20261202.md修复并回归；源码已再次与101812发生预期差异，尚未冻结新包。禁止把旧候选当成远端MSSQL证书校验已通过的版本。


## 2026-12-02 11:04 TLS收口最终候选：release-20261202-105357

本段覆盖此前“105357构建中/旧包可完整满足安全要求”的状态。原101812哈希仍完整，但其采集MSSQL未实施本轮证书校验，不能将加密成功当作TLS身份验收。

### 交付内容与边界

- 入口：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261202-105357\jev-workspace\Jev.Launcher.exe`。本机unsigned候选，未替换正式程序或远程发布。
- 统一驱动增加采集显式CA/证书服务器名校验；缺失/无效/不匹配拒绝，不重试为未校验连接、不fallback。保留TDS7.4，不用TDS8回避MSSQL2012目标。
- 明确的local-encrypted例外只允许回环IP，不能设置CA/证书名，Web保存需二次确认，不称其为证书校验通过。旧核心/OCR/集成/网关/旧考勤不静默改连接策略，只有统一工厂建连锁是共用的；不是全系统TLS升级声明。
- Web来源/目标新增CA、证书校验、证书服务器名，同一组件维护；MySQL隐藏MSSQL专属参数。既有通用采集MSSQL缺策略时默认verify，缺CA不能继续运行，需新合规连接重绑发布。没有自动信任未知证书。
- CA/策略/证书名作为连接身份，变更需新凭据、既有发布引用不得原地改；凭据轮换审计保留TLS身份。tls_contract=1要求collection_verified_mssql_tls_v1，旧程序受管回退被拒绝。
- 修复条件必填错误提示在字段修正/条件解除/表单关闭后仍残留的问题，仅清理对应校验提示，不清除业务失败通知。

### 实测证据

| 门禁 | 结果 |
|---|---|
| 最终完整构建 | 后端1649通过，0失败/skip，299.08秒；前端403通过；GUI142通过；lint/build通过 |
| 独立初轮后端 | 1645通过，0失败/skip，296.59秒；后续4项纳入最终构建，不把两轮相加 |
| 本机真实SQL/TLS | 正常CA+证书名成功，缺CA/无关CA/错名拒绝；源/目标两条路径SELECT-only，本机例外显式成功 |
| 并发/失败边界 | 统一工厂临时配置与环境恢复，旧模块建连等待、不串用策略；显式null不能冒充旧策略；异常不回显密码；回退兼容保护 |
| 新包分权+TLS | 9组检查通过（含3次正常停服），账户权限、CSRF、撤权、重启、证书正负例、目标/来源策略持久化；不混算成9项真实业务 |
| 既有打包采集回归 | 13组检查通过（含4次正常停服），SQLite初始化、保存/发布/归档、来源预览保护、暂存/契约、凭据轮换/审计 |
| Web真实交互 | 源码环境CA必填、回环例外取消/确认/回填、远端例外拒绝、MySQL字段隔离、目标保存回填、未保存保护/返回、390px表单；最终包再验登录、TLS回填、连接按钮与错名错误、关闭/返回/退出 |
| 包/仓/数据 | 793文件前后hash一致；版本仓779文件校验一致，去重待链接0；091351核心15表118行及采集1表0行逐表逻辑hash/完整性保全，DB未硬链接 |
| 进程收尾 | 11:04本机JEV/测试/Mosquitto进程0，8766/18941/18942监听0；原ChatGPT13428及codex26292/28720启动时间未变 |

本次实际硬链接去重764文件、逻辑446790930字节，不等同实测磁盘释放量。仅成功构建私有scratch自动清理，旧候选和失败证据不删。测试中的证书来自明确本机预登录公开观察，作为人工明确选择的本地fixture，不修改SQL Server、系统信任库、注册表，不重启实例；不把未知证书自动信任实现到产品中。

### 回滚固定

- Git基线`c46b49683f52f70f4fee092dca645d83708983eb`，dirty输入468项，未提交/推送。
- source_hash：`92270accdbd8b158d816e26c98502c1d1e0a072bea1af28510bc5799641946cb`。
- content_hash：`a60d144022af0a96f04f431023a6640310752ac35123c9b2b3475a235e373c7a`。
- 源码快照`backend/dist/evidence/collection-20261202/mssql-tls-probe/source-checkpoint-tls.zip`，1442603字节，SHA256 `273ecc27200a037ae3f989fa337ed99d5fea78ac53557fed0e7741b75c77dc7c`；逐文件hash和ZIP通过，只含构建输入，无业务数据/证书/秘密。
- 前一101812的793文件重新核验未变。写入TLS策略后，不能把程序直接换回101812；新受管控制器要求兼容能力。停服后配对备份/恢复，禁止将旧候选sqlite.db直接覆盖正式最新数据。

### 证据与未闭合门禁

统一目录：`backend/dist/evidence/collection-20261202/mssql-tls-probe/`：
`final-report.json`、`candidate-build-final.log`、`backend-full-initial.log/xml`、`unit-initial.xml/unit-final.xml`、`frontend-final.log`、`frontend-build-final.log`、`report.json`、`fixed-driver-probe.json`、`in-process.json`、`official-source.json`、`packaged/report.json`、`packaged/ui-observations.json`与截图、`packaged-regression/report.json`、`candidate-audit.json`、`candidate-after-runtime-audit.json`、`source-checkpoint-tls.json`、`final-process-state.json`。源码Web证据在同级`mssql-tls-web-ui/`。

初轮表单lint失败、证书脚本依赖缺失、旧校验通知残留均已记录后修复，不掩盖。保留Vite大chunk/Starlette弃用警告。观察到旧浏览器tab不可用后新建隔离页，没有关闭/重启浏览器或Codex，用户历史退出原因仍未知。

真实钉钉→JEV_SC→NX、生产MQTT、真实MSSQL2012/组织证书、正式迁移、托盘/Windows登录启动仍未验；12项真实模板均not_run。HTTP/设备/Modbus/CDC仍属P4按真实契约推进。授权审计容量处置仍为已知后续限制，未因本轮TLS修复而宣称全目标complete。

## 2026-12-02 11:30 授权审计容量恢复候选验收

候选：`backend/dist/candidates/release-20261202-111917/jev-workspace/Jev.Launcher.exe`。本轮只补齐授权审计显式归档/历史查看及导航，前一105357冻结候选793文件复核未变。不替换正式安装、不迁移真实数据、不远程发布。此附录将上一节“授权审计容量处置后续限制”更新为已完成本机工程验收，不改写上一阶段历史结果。

### 功能与交互

- 管理员Web显示当前容量/已归档数量；先预览修订范围，再明确确认。同一核心库事务INSERT历史并更新活跃审计，CAS防竞争；取消/失败不丢记录。
- 归档不改账户、权限、密码hash或账户版本；有效JWT不因审计归档失效，已撤销JWT不复活。不允许空归档循环。
- 历史每页50条，批次完整性检查；前进/返回/关闭可达，异步失败不移动返回栈，过期响应不覆盖当前页。
- 桌面历史表格内部滚动、按钮始终可达；390px仅对话框验收，不声称既有全站导航完成移动端适配。
- 首次归档标记`audit_archive_contract=1`，受管启动/回退要求`collection_principal_audit_archive_v1`，旧105357不可直接使用新元数据。回退需程序与归档前数据配对。

### 验证

| 门禁 | 本轮结果 |
|---|---|
| 最终完整构建 | 后端1673通过，0失败/skip，311.10秒；前端410通过；GUI142通过；lint/build通过 |
| 外库专项 | 本机MSSQL2019/MySQL8随机库2项：双写失败回滚、键碰撞、并发唯一提交、重启历史和继续维护；临时库删除验证 |
| 源码浏览器 | 10,000条合成审计容量恢复、取消/确认、账户编辑、分页及返回通过 |
| 打包分权/TLS/审计 | 12组通过（含4次正常停服）；包内56条历史分50+6页、有效/已撤销JWT保持边界、重启维护通过 |
| 打包浏览器 | 登录、分页末页、归档新批次、跨两批历史往返、当前记录/关闭/返回采集任务通过 |
| 既有采集打包回归 | 13组通过（含4次正常停服）；SQLite初始化、保存/发布/归档、来源预览/确认、编辑暂存、凭据轮换 |
| 包与数据 | 793文件运行前后hash一致；版本仓779文件一致，待链接0；原091351核心15表118行/采集1表0行逐表保全，业务DB未硬链接 |
| 收尾 | JEV/Mosquitto进程0；8766/18941/18942监听0。ChatGPT13428、codex26292/28720开始时间不变，未关闭宿主或浏览器 |

首次构建命令误用了Windows PowerShell，参数默认值求值失败，未进入构建；改用本机PowerShell7后完整成功，失败日志保留。Vite大chunk/Starlette弃用警告仍记录，不隐藏。

### 回滚固定与证据

- Git基线：`c46b49683f52f70f4fee092dca645d83708983eb`，dirty输入475项，未提交/推送。
- source_hash：`b5a7c2cf2d79adfc876f14bd8d44421daa669e6a335c7d3d86c03e9361904517`。
- content_hash：`c5d86fff2d33a507ec761a2f075741d61097000afedf7c980a8fd1f1bdf3126c`。
- 源码快照：`backend/dist/evidence/collection-20261202/principal-audit/source-checkpoint-audit.zip`，1454985字节，SHA256 `312b27500400b4529da56e687c674bb01ab3e0b62db56e1a325ba96fc2198f5e`；475构建输入逐文件hash+ZIP完整性通过，不含业务数据/凭据。
- 实际硬链接去重764文件、逻辑446802103字节；不是磁盘释放实测值。构建仅清理本次成功scratch，旧候选不删。
- 统一证据目录：`backend/dist/evidence/collection-20261202/principal-audit/`，含final-report.json、candidate-build.log、external.log/xml、candidate-audit.json、candidate-after-runtime-audit.json、source-ui/截图与交互记录、packaged/report.json及Web记录、packaged-regression/report.json、previous-candidate-unchanged.json、host-diagnostic-readonly.json、final-process-state.json。
- 方案/操作：`JEV-COLLECTION-PRINCIPAL-AUDIT-20261202.md`与`JEV-COLLECTION-ACCOUNT-OPERATIONS-20261202.md`；52路由已分类。

真实验收模板指向111917，但12项仍`not_run`。真实钉钉→JEV_SC→NX、生产MQTT、MSSQL2012/组织证书、正式迁移、托盘/Windows开机未执行，不能据本轮测试标记整个长期目标complete。用户报告的Codex退出原因仍未知；只读Windows事件未找到匹配记录并非反证。

## 2026-12-02 11:57 正式钉钉传输边界候选验收

候选：`backend/dist/candidates/release-20261202-114244/jev-workspace/Jev.Launcher.exe`。原111917的793文件未变；没有覆盖正式安装、迁移业务库、提交或远程发布。

### 修复与实际范围

R2完成审计进一步发现：预览的NoRedirect并未覆盖正式采集默认urlopen。现仅通用采集通过Resources注入CollectionTransport，固定官方HTTPS与5个只读路由、禁止跳转及隐式环境代理、单响应2MiB上限、有界读取/截断检查/取消、脱敏错误。旧考勤默认传输不改；预览保留更紧预算。不存在自行调用真实钉钉的测试。

### 最终门禁

| 门禁 | 结果 |
|---|---|
| 完整构建 | 后端1723通过，0失败/skip，312.32秒；前端410通过；GUI142通过；lint/build通过 |
| 新传输50项 | 实际本地HTTP复现旧302跳转；新301/302/303/307/308拒绝且目标零访问；固定端点、代理隔离、大小/截断、无效JSON、取消/截止、错误脱敏、资源工厂/旧客户端隔离、拒绝后目标零写入 |
| 实际冻结代码 | 从jev-runtime.exe实际PYZ读取新传输、Resources、错误定义3个模块；编译代码对象与固定源码完全相等，PYZ内28个collection子模块；不是只看声明清单 |
| 包内验证 | 最终14组通过（含5次正常停服）；分权、TLS、归档恢复及合成诊断读取，已有采集包内13组通过（含4次正常停服） |
| Web | 新候选显示重定向/2MiB错误全文，返回任务、重进执行记录及刷新通过；使用停服时写入的2条合成诊断，不是平台采集或真实执行记录 |
| 数据与不可变包 | 前后793文件hash一致，版本仓779文件一致、待链接0；091351核心15表118行及采集1表0行逐表hash/完整性保全，DB未硬链接 |
| 收尾 | JEV/Mosquitto进程0，8766/18941/18942监听0；原ChatGPT13428与codex26292/28720开始时间不变，未关闭宿主/浏览器 |

初轮包内验证器误把RUNTIME-CONTENTS.collection.modules的“必审模块子集”当作完整模块目录，导致断言失败；失败report保留且停服成功。改为直接读取可执行文件PYZ后确认模块实际存在并逐代码对象对照，通过后复跑最终14组。只修改验证脚本，没有为修正验证器重复构建或改动候选。原失败不得算作包内通过。

### 回滚固定

- Git基线：`c46b49683f52f70f4fee092dca645d83708983eb`；dirty输入477项。
- source_hash：`3c6bbd0d25915c7086f8ef607b33b83ba6a41e72dc2760797fddc3e347d0e30a`。
- content_hash：`0eefe0f279dd1c39cb3ccbb04192294eb8ec46ee51f0b3d27c2cd1619f00801d`。
- 快照：`backend/dist/evidence/collection-20261202/dingtalk-transport/source-checkpoint-transport.zip`；1460967字节；SHA256 `b981bd5a7a6cd3d015b2631fcb243f330fea6a0c750cf3dd8a79041977e63829`。477文件逐项hash/ZIP完整性验证，不含业务数据/连接秘密。
- 本次实际硬链接764文件，逻辑446805798字节，不等同磁盘释放实测量。
- 111917不含本次网络边界，回退会失去该修复，不可称同等安全能力。原对象授权、TLS、审计元数据能力/配对数据回滚约束继续有效；本项未新增业务schema或自动改库。

### 证据与剩余条件

`backend/dist/evidence/collection-20261202/dingtalk-transport/`：final-report.json、candidate-build.log、unit.xml/log、factory-service.xml/log、transport-observations.json、ruff.log、candidate-audit.json、candidate-after-runtime-audit.json、frozen-transport-code-final.json、packaged/report.json（初次验证器失败）、packaged-final/report.json与Web截图/记录、packaged-regression/report.json、previous-candidate-unchanged.json、source-checkpoint-transport.json、final-process-state.json。

细节：JEV-COLLECTION-DINGTALK-TRANSPORT-20261202.md；完整目标要求审计：JEV-COLLECTION-GOAL-AUDIT-20261202.md。当前真实验收文档和模板指向114244，12门禁全部仍not_run。本机只读注册表确认唯一SQL实例为15.0.2000.5（2019），没有可据以验收P3的11.x实例。真实钉钉/NX、生产MQTT、2012/组织证书、正式迁移与Windows实机验收仍需对应环境/范围/窗口，不能以重复构建代替，也不能标完整目标完成。
