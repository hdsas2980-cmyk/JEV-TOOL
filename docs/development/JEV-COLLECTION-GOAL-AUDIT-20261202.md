# 通用采集长期目标完成审计（2026-12-02）

## 结论

**长期目标尚未完成。本轮发现的正式钉钉传输缺口已修复并完成新构建，剩余真实环境条件不因工程测试通过而消失。**

中间审计曾只检查预览的NoRedirect，误以为该边界覆盖正式采集。实际Resources.application_client默认使用DingTalkBasicClient._request_json，后者urlopen默认跟随重定向且response.read无体积限制。此项违反R2网络边界，现已仅在通用采集注入固定来源/禁止跳转/有界响应传输，不改变旧考勤传输。受控真实HTTP复现/修复与新完整回归1723/410/142已通过，候选114244；证据以新候选验收附录为准，不沿用111917证明新代码。

111917仍为已冻结上一候选，793文件未改；新源码477项对应114244。网络边界补齐不是钉钉平台业务验收。SQL Server2012和真实业务门禁仍保留，不标完整目标完成。

## 要求与权威证据对照

路径以源码根`E:\jev狗头军师\Jev-workspace`为基准。后端证据属于114244固定输入的完整构建，不代表真实业务运行。所有未执行的真实门禁仍保留，不通过改标题、修改状态或降低验收口径关闭。

| R2要求 | 直接实现/可复核证据 | 判断 |
|---|---|---|
| P0来源优先，三种契约/载荷/生命周期分型 | collection/catalog.py、contracts.py、三个独立Web编辑器；test_collection_contracts.py | 工程通过。目录只有三种已实现来源，MQTT未知二进制/不支持版本拒绝 |
| 钉钉无需来源DB/SQL，专用鉴权/人员/日期 | collection/dingtalk.py、dingtalk_preview.py、core/integrations/dingtalk/basic.py；contracts/service/preview测试 | 工程通过；实际应用/权限/人员日期待授权验收 |
| 不完整暂存与来源结构确认后进入目标 | checkpoints.py、source_confirmation.py、Web分步编辑；checkpoints/source_confirmation测试与Web证据 | 工程通过。固定钉钉结构不冒充平台授权；MQTT取实际样例；数据库实际元数据 |
| 来源/解析/目标三列脱敏预览 | mqtt_preview.py、database_preview.py、前端对应preview-model；真实本地Broker/数据库专项 | 工程通过；生产数据样例另验 |
| 草稿保存、发布、执行、计划隔离 | repository.py、service.py，publication/service/retirement测试，包内13组 | 工程通过。未发布任务不能运行，修改保存不无限新增发布版本 |
| P1钉钉token刷新、权限/分页/限流/更正/重复 | basic.py、dingtalk/errors.py、CollectionStore；test_collection_dingtalk_recovery/service/pipeline | 真实客户端合成传输与三引擎写入工程通过；不等于钉钉平台端到端 |
| 手动/计划、协作取消及重启 | service.py、execution_authority.py；service/cancellation/execution_authority测试 | 工程通过；在途网络调用不是强制瞬间中断，重启不偷偷续跑未授权任务 |
| NX读表固定且JEV不清洗/投递 | collection_store.py固定19列，DingDingAttendanceRecordTable；只读SQL隔离验证 | 表契约工程保留；NX真实读取和业务清洗仍由用户核对 |
| Web目标配置、DDL预览/明确确认 | resources.py、target_schema.py、record_store.py；database_management/record_store测试 | 工程通过；连接/预览/保存/发布不代替DDL确认 |
| 历史配置预览/备份/确认，防旧新双跑 | legacy.py、ownership.py，test_collection_legacy/ownership.py | 隔离回归通过；真实配置未自动迁移，需操作者确认 |
| 程序+核心/身份/采集数据配对回滚 | legacy._backup、ownership、release/data_compatibility；pair_external测试与配对manifest | 隔离SQLite核心+MSSQL/MySQL目标原生恢复通过；正式数据恢复/新记录处置未授权 |
| P2持续订阅，而非定时HTTP | mqtt.py有限队列/独立线程/持久会话、service.py持续生命周期；真实Mosquitto测试 | P2受控实验工程通过；生产Broker/ACL/消息仍单列验收 |
| QoS1提交后ACK、背压、停止、崩溃重放 | mqtt._consume先sink后ack；代际校验；真实Mosquitto中断/重放与SQLite独立崩溃脚本 | 本机受控证据通过；不承诺exactly-once、任意QoS/二进制或真实断电 |
| P3只读全量/增量、复合水位/上界/漂移 | database_source/reader/job.py；database_external真实SELECT-only账号及多页/更新/漂移 | MSSQL2019和MySQL8通过；轮询不捕捉删除/所有游标以下更正，不伪装CDC |
| **P3 SQL Server2012实际验证** | R2第八节明确要求；真实验收模板mssql2012仍not_run | **未完成：无获批准的11.x实例及隔离测试条件。2019兼容级别110不能替代** |
| Python核心、共用驱动、GUI不管采集 | db_drivers.py、collection读写器、Launcher无采集表单、包内模块清单 | 工程通过；未引入Java。Windows DPAPI不代表Linux/跨账户秘密保管已实现 |
| JWT/CSRF、来源维护/使用、任务发布/执行、目标DDL分权 | principals.py、authorization.py、execution_authority.py、jwt_api.py；52路由分类及运行中撤权测试 | 工程通过；真实账户/资源授权范围待管理员填写，不再写“admin-only未实现” |
| 明确地址、默认TLS、无任意脚本执行 | Broker/DatabaseProfile限定IP；钉钉固定端点/禁止跳转；统一mssql_tls与paho严格校验 | 数据库/MQTT正反例通过；正式采集现注入固定来源/禁止跳转/禁隐式代理/2MiB上限传输，新增50项测试。域名解析扩展未开放，生产CA/身份另验 |
| 凭据保管/轮换、脱敏、失败不fallback | credentials.py、resources.py、共享驱动；真实本地DB/Broker凭据轮换测试 | Windows本机工程通过；外库失败不写SQLite/cache.db兜底 |
| 审计容量可恢复，不丢历史 | principal_audit.py、同库事务CAS；三引擎与Web/包内验收 | 工程通过，归档不改账户/JWT；新metadata要求兼容能力 |
| 入口/返回/快速切页与错误可见 | navigation代次、三个编辑器与预览/审计对话框；源码及包内截图/操作记录 | 对应流程工程通过；未声称全站移动端适配或真实业务视觉验收 |
| 停止重启/同主机单Runtime/宿主安全 | host_instance、ExitLifecycle、142GUI回归、打包正常停止证据 | 工程通过；真实托盘右键/Windows登录单独待验，绝不借此关闭Codex |
| 候选/源码固定/数据保全/去重/回滚节点 | BUILD-IDENTITY、SOURCE-STATE、SHA256SUMS、release-store、candidate-after-runtime-audit | 114244本地通过；旧111917保留，不自动覆盖正式库或远程发布 |
| P4通用HTTP/设备/Modbus/CDC | R2第八节规定按真实契约另行扩展 | 后续范围，不把未授权来源加入当前可运行目录，也不以它们无限延长P0–P3 |

## 本轮发现并纠正的交付漂移

1. 总验收矩阵仍写“细粒度分权未实施”，与当前服务端和Web不一致，已更新为工程已验证/实际主体授权待验。
2. 真实验收说明仍指向105357，已统一为111917。模板原12项not_run全部保留。
3. authorization_roles真实门禁标题混合“机制实现”和“真实主体配置”，已明确为真实人员/服务账户范围验收，附工程证据说明，不伪造passed。
4. 初轮只读收集核对111917的1673条；传输修复后复核114244的1723条，与相应最终全量通过数量相符。**收集不是重新执行**，不增加测试次数或通过数。

## 解锁下一步所需最少条件

- **SQL Server2012**：一个明确批准的真实11.x实例及隔离测试库/账号权限，或用户明确授权另行安装隔离2012实例。不能擅自降级/替换现有2019，也不能把compatibility_level=110当真实2012。
- **钉钉/NX**：在本机Web配置有效应用，指定允许读取的1名人员和1个历史日期；批准隔离目标写入及期望记录核对，随后由用户在NX读表验证。秘密无需发到聊天。
- **生产MQTT**：批准的Broker、CA/身份、主题/ACL、样例和可中断窗口；不能向生产主题擅自灌测试消息。
- **正式迁移/恢复**：明确当前正式数据根、配对备份和维护窗口，操作者确认预览；新记录保留策略需要决定，不能直接覆盖。
- **真实Windows验收**：可准确识别的本轮JEV托盘窗口和允许的Windows登录测试窗口；不得重启主机或关闭Codex来腾环境。

这些条件在10:27/11:04/11:30连续阶段记录中一直未满足，当前再次确认未提供新的实例、授权范围或维护窗口。本轮仍发现正式传输的本机缺口，因此继续修复/回归是必要工作；修复后也不能用重复构建或新增非必要功能代替这些真实条件。

## 当前状态和证据

当前完整目标仍**未完成**；本轮传输缺口闭合后，后续推进依赖下列真实环境条件。不得再把旧中间判断“预览已安全等于执行也安全”作为证据。不删除候选、不撤销代码、不重写成功条件。用户补齐对应条件后从该门禁继续，不必重做已完成工程。

只读复核证据：`backend/dist/evidence/collection-20261202/r2-completion-review/`。产品运行证据：`backend/dist/evidence/collection-20261202/dingtalk-transport/`；正式传输受控实验与1723/410/142是新代码证据，前一principal-audit目录保留为历史节点。真实验收记录仍为模板，不是业务通过证明。
