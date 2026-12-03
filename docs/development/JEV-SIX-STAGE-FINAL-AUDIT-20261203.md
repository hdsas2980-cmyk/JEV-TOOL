# JEV六阶段最终范围审计（2026-12-03）

## 最终交付结论（2026-12-03 17:01 后更新，覆盖下方历史状态）

**六阶段本机工程范围闭合**。28项需求中27项有实现/本机回归证据，R23按用户真机确认通过。不是28次新端到端测试，也不代表真实外部生产业务已验收。用户未提供自启验收的精确包ID，不补造该信息。

### 本轮完成
- 默认且唯一正式桌面构建改为Electron，不指定`DesktopShell`完成新候选构建；传入Wpf在参数绑定时拒绝。通用`launcher/build.ps1`、`launcher/package.ps1`统一委托Electron。
- WPF源码和两个`*-wpf-legacy.ps1`仅保留历史回滚维护，需显式`-HistoricalRollback`；不继续发布第二套GUI。`launcher/JEV.cmd`拒绝启动旧产物。
- 新候选：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261203-164115\jev-workspace`。产品版本按源码仍为0.2.0，unsigned，本轮不远程发布。
- 固定607项输入，SHA256 `9aac27734ac2da2da9eb5379f6f4e07a04af3d11b6657679e7455f3e93f3f57e`；构建后只读核对一致，没有用metadata写入命令刷新旧包。

### 本轮回归
|项目|结果|证据|
|---|---|---|
|后端完整|2079通过，87外库跳过|default-electron-backend.xml|
|MSSQL/MySQL补测|对应87项全部通过，逐testcase精确匹配；本轮真实重跑|default-electron-external.xml|
|后端不同case合计|2166通过；不是单轮2166|default-electron-checkpoint.json|
|Web|459通过，lint/build通过|default-electron-build.log|
|Electron Node / 隔离UI|52 / 36通过|default-electron-build.log；default-electron-ui/report.json|
|下载器合同|43通过|default-electron-bootstrap.log|
|不同程序版本配对回退|30项通过，最终stopped/pid=null|frozen-pair-default-electron/report.json|
|新完整包真实GUI|普通打开不启服、离线两页、启动所属服务、退出确认停服均通过|default-electron-native-result.json|

隔离UI缓存导航P95=12ms，不等同真人点击或纯成品响应承诺。上一轮UIA端P95=212ms保留原口径。新包真实服务PID14592，退出后所有JEV进程及8766监听为0。未关闭宿主、用户浏览器或数据库服务。

### 完整包与组件
- `E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\default-electron-packages\release-20261203-164115-portable.zip`
- 压缩285,947,827字节，展开643,232,187字节（小于1GB）。
- ZIP SHA256：`6361b1ae7bb2afb267470a7064e3c768efc7bc8b5d4a4893ca07ce75a79b32c0`。
- 384项内容hash验证；加SHA256SUMS共385归档文件，74项Electron文件齐全，6组件并集逐文件等于完整包，8资产大小/hash通过。
- 没有WPF GUI目录、旧VBS/CMD用户入口、历史sqlite/cache/JEV_SC或身份数据。首次干净安装自动初始化不代表历史配置已随包迁移。
- 同级`release-20261203-164115-remote`仅本地资产；manifest的stable/GitHub模板不是发布证据。

### 外库环境处理与留存状态
- 补测发现MSSQLSERVER停止；启动用户此前授权的本机服务后，其自签名回退证书变化，旧测试pin正确拒绝。仅观察回环公钥并为本轮隔离测试固定新pin，仍用verify；没有更改生产/Windows信任或关闭校验。
- 外库测试前后数据库清单一致（MSSQL24/MySQL5），临时凭据删除；MSSQL/MySQL服务保留运行。
- **现有Windows自启登记仍指向release-20261203-160135**。本轮未改用户登记，也未将隔离验收目录登记为自启；交付新候选不等于已切换用户安装。

### 继承证据与明确边界
- 151423真实下载器6组件安装交接证据继承：对比相关源码hash一致，本轮重跑43合同与新包真实启动退出；不声称重做下载全链。
- 160135真实Renderer故障恢复证据继承：主进程/UI生命周期源码不变，本轮52/36回归通过；不声称本轮再次注入故障。
- Windows真实登录链由用户2026-12-03确认，不冒充代理登录。真实钉钉、NX→金蝶Save/Submit/Audit、OCR识别质量、SQLServer2012/Linux真机、生产TLS、防火墙、签名和远程发布均不在此次本机工程完成声明中。

证据根：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202`。最新机器审计：`default-electron-requirement-audit.json`；最新汇总：`default-electron-checkpoint.json`。历史审计和候选保持不变，可追溯。

## 历史推进状态（用户解除阻塞后）

2026-12-03 用户已确认 Windows 登录自动启动主程序和服务、托盘打开、退出JEV同时停服生效。R23按用户真机验收通过，证据为 `backend/dist/evidence/unified-20261202/startup-user-acceptance-20261203.json`；未提供精确包ID，不虚构代理登录实测。R24默认Electron构建切换与新候选完整回归正在推进。下文保留解除阻塞前审计历史，最终结论以本轮完成记录为准。

## 原阻塞时结论

总目标未完成。28项需求审计中，26项具有当前实现及本机范围证据，R23自启实际执行受外部策略阻塞，R24默认Electron替换依赖R23。这里的26项不是26次新的端到端测试，也不将生产业务或Linux真机能力标为已验证。

- 当前源码hash：`da0bf7091e6f7591c86ed3cd02a16886d1d422866fbd7b22419e9894e7a7a48c`。与160135冻结输入一致，未重新构建或修改产品源码。
- 151423后端完整XML的87个跳过testcase与外库补测87个case逐项完全匹配，合并2163个不同case无失败；160135后端输入逐文件完全相同，本次只核对证据，不冒称重新跑外库。
- 160135完整包与6个组件逐文件重建比对一致：385项归档文件（384个内容文件加SHA256SUMS），8个资产大小/hash通过，无重复路径；没有上传远程。

## 需求与证据矩阵

|编号|阶段|需求|判定|后端关联通过case数*|
|---|---|---|---|---|
|R01|S1|核心原则、规则优先级和六阶段范围存档|本机/实现范围有证据|见专项证据|
|R02|S1|Python唯一业务核心；桌面为可选主机入口|本机/实现范围有证据|见专项证据|
|R03|S3/S4|数据库驱动共享、来源只读、目标写入保留业务边界|本机/实现范围有证据|55|
|R04|S2/S3|公共SQL编辑器、弹窗、CRUD图标及忙状态复用|本机/实现范围有证据|见专项证据|
|R05|S2|快速导航、读失败不锁页、离线管理与未保存保护|本机/实现范围有证据|见专项证据|
|R06|S3|API来源仅钉钉，自动鉴权/人员/分页和受限请求|本机/实现范围有证据|87|
|R07|S3|来源/目标SQLite、MSSQL、MySQL和指定库表|本机/实现范围有证据|50|
|R08|S3|结构预览、确认建表和默认钉钉表契约|本机/实现范围有证据|63|
|R09|S3|字段映射、类型转换、默认值及唯一键upsert|本机/实现范围有证据|66|
|R10|S3|参数化只读SQL预览、稳定增量与游标提交顺序|本机/实现范围有证据|53|
|R11|S3|草稿保存/发布分离；测试、定时、间隔和公开触发|本机/实现范围有证据|42|
|R12|S3|五菜单、公共网关目录、日志详情与返回|本机/实现范围有证据|见专项证据|
|R13|S3|旧考勤/MQTT入口、配置、执行与调度退役|本机/实现范围有证据|28|
|R14|S3|旧记录精确备份退役/恢复及外库副本协调|本机/实现范围有证据|93|
|R15|S4|网关静态模块动作、JWT与资源权限、限流审计、幂等回执|本机/实现范围有证据|53|
|R16|S4|兼容旧调用也受网关保护；管理/健康不依赖网关可用|本机/实现范围有证据|24|
|R17|S4|集成未知状态不重投、OCR既有业务契约保留|本机/实现范围有证据|30|
|R18|S5|GUI主机配置单一Python写入者、无采集业务设置|本机/实现范围有证据|22|
|R19|S5|本地打包UI、沙盒与精确白名单IPC|本机/实现范围有证据|见专项证据|
|R20|S5|单主机实例、托盘管理和退出停止所属服务|本机/实现范围有证据|23|
|R21|S5|Renderer故障可恢复或确认停服退出|本机/实现范围有证据|见专项证据|
|R22|S5|启动本地优先、下载器安装交接、独立持久数据|本机/实现范围有证据|见专项证据|
|R23|S5|Windows登录后主程序和服务自动启动|外部阻塞，未完成|见专项证据|
|R24|S5|通过替代回归后默认Electron，退役正式WPF路径|依赖未满足，未完成|见专项证据|
|R25|S6|完整源码回归、冻结输入和本地三引擎补测|本机/实现范围有证据|见专项证据|
|R26|S6|命名一致的完整包/组件、hash、体积及数据排除|本机/实现范围有证据|见专项证据|
|R27|S6|真实不同程序版本与核心/缓存/身份配对升级回退|本机/实现范围有证据|见专项证据|
|R28|S6|不触碰生产、不关闭宿主、无遗留测试进程/监听|本机/实现范围有证据|见专项证据|

*各行case存在交叉，不可累加；无case数量的行用文档、静态边界、桌面或包体证据，不能解释成未执行测试自动通过。

## 逐项可追溯依据

### R01 核心原则、规则优先级和六阶段范围存档
- 源码/测试：`E:\jev狗头军师\Jev-workspace\AGENTS.md`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\docs\development\JEV-UNIFIED-ARCHITECTURE-20261202.md`

### R02 Python唯一业务核心；桌面为可选主机入口
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\app.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\runtime.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\cli.py`
- 边界：代码边界审计；没有Linux真机运行证据，不冒称跨平台验收。

### R03 数据库驱动共享、来源只读、目标写入保留业务边界
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\db_drivers.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\database_reader.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\record_store.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_database_external.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_sqlite_source.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_mssql_tls.py`

### R04 公共SQL编辑器、弹窗、CRUD图标及忙状态复用
- 源码/测试：`E:\jev狗头军师\Jev-workspace\frontend\src\shared\sql\sql-editor.js`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\frontend\src\shared\managed-dialog.js`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\frontend\src\shared\busy-controls.js`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\frontend\tests\shared-capabilities.test.mjs`
- 边界：统一基础组件；领域连接表单不强行合并成同一个业务表单。

### R05 快速导航、读失败不锁页、离线管理与未保存保护
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\src\navigation-cache.mjs`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\ui\renderer.js`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\native-navigation.json`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\native-unsaved-report.json`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\renderer-recovery-ui\report.json`
- 边界：UIA端P95=212ms；fixture缓存DOM P95=4ms，口径不同；早先点击未确认样本保留。

### R06 API来源仅钉钉，自动鉴权/人员/分页和受限请求
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\dingtalk.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\dingtalk_transport.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_dingtalk_transport.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_dingtalk_preview.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_dingtalk_policy.py`
- 边界：合成API/本机传输测试；未调用生产钉钉。

### R07 来源/目标SQLite、MSSQL、MySQL和指定库表
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\database_source.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\target_schema.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_database_external.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_target_database.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_record_store.py`

### R08 结构预览、确认建表和默认钉钉表契约
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\target_schema.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\frontend\src\collection\schema-editor.js`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_database_preview.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_target_database.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_pipeline.py`

### R09 字段映射、类型转换、默认值及唯一键upsert
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\field_values.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\record_store.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_mapping_values.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_target_keys.py`

### R10 参数化只读SQL预览、稳定增量与游标提交顺序
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\sql_query.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\database_job.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_sql_query.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_sql_query_external.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_database_job.py`

### R11 草稿保存/发布分离；测试、定时、间隔和公开触发
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\repository.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\scheduling.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_contracts.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_schedule.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_public_runs.py`

### R12 五菜单、公共网关目录、日志详情与返回
- 源码/测试：`E:\jev狗头军师\Jev-workspace\frontend\src\collection\editor.js`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\frontend\src\collection\receipt-navigation.js`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\frontend\tests\navigation.test.mjs`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\frontend\tests\collection-gateway.test.mjs`

### R13 旧考勤/MQTT入口、配置、执行与调度退役
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\runtime.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\mqtt_retirement.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_attendance_retirement.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_mqtt_retirement.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_mqtt_retirement_external.py`

### R14 旧记录精确备份退役/恢复及外库副本协调
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\storage_retirement.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\storage_retirement_external.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\collection\storage_retirement_alignment.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_storage_retirement.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_storage_retirement_external.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_storage_alignment_external.py`
- 边界：测试隔离库已验收；生产清理需操作者预览确认，不以目标完成为由自动清理生产。

### R15 网关静态模块动作、JWT与资源权限、限流审计、幂等回执
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\gateway\actions.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\gateway\business.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_gateway_module_actions.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_gateway_business.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_public_runs.py`

### R16 兼容旧调用也受网关保护；管理/健康不依赖网关可用
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\public_contracts.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\gateway\business.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_gateway_compatibility.py`
- 边界：保留受控迁移别名，不保留独立无保护入口。

### R17 集成未知状态不重投、OCR既有业务契约保留
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\gateway\business.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_gateway_business.py`
- 边界：合成业务服务验证调用契约，不证明真实金蝶Save/Submit/Audit或OCR识别质量。

### R18 GUI主机配置单一Python写入者、无采集业务设置
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\desktop_control.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\src\security.mjs`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_desktop_settings.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_collection_attendance_retirement.py`

### R19 本地打包UI、沙盒与精确白名单IPC
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\src\security.mjs`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\src\preload.cjs`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\tests\security.test.mjs`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\renderer-recovery-ui\report.json`

### R20 单主机实例、托盘管理和退出停止所属服务
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\src\jev_workspace\desktop_host.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\src\exit-lifecycle.mjs`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_desktop_host.py`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\tests\test_desktop_parent_watch.py`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\native-cross-version-result.json`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\native-final-state.json`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\recovery-native-result.json`

### R21 Renderer故障可恢复或确认停服退出
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\src\renderer-recovery.mjs`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\tests\renderer-recovery.test.mjs`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\recovery-native-result.json`

### R22 启动本地优先、下载器安装交接、独立持久数据
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\src\installation.mjs`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\alignment-candidate-checkpoint.json`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\alignment-owned-install-regression.log`
- 边界：151423真实安装证据；160135仅主进程恢复增量，后端安装/下载器输入未变；新版完整便携包另行实测。

### R23 Windows登录后主程序和服务自动启动
- 源码/测试：`E:\jev狗头军师\Jev-workspace\launcher\Jev.Desktop\src\main.mjs`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\native-startup-registration.json`
- 边界：登记/撤销已验证；执行登记命令被工具策略拒绝；未绕过或注销Windows，不能用静态分支或fixture冒充。

### R24 通过替代回归后默认Electron，退役正式WPF路径
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\build-windows.ps1`
- 边界：当前默认仍Wpf；依赖R23，不伪报已替换。

### R25 完整源码回归、冻结输入和本地三引擎补测
- 源码/测试：`E:\jev狗头军师\Jev-workspace\backend\packaging\release_identity.py`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\recovery-source-delta.json`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\recovery-candidate-checkpoint.json`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\alignment-candidate-external.xml`
- 边界：本次2076通过/87跳过；此前87项外库与相同backend输入配对，不声称本次重跑。

### R26 命名一致的完整包/组件、hash、体积及数据排除
- 源码/测试：`E:\jev狗头军师\Jev-workspace\scripts\New-JevPortableRelease.ps1`
- 源码/测试：`E:\jev狗头军师\Jev-workspace\scripts\New-JevOnlineRelease.ps1`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\recovery-package-audit.json`
- 边界：本地候选0.2.0 unsigned，未远程发布。

### R27 真实不同程序版本与核心/缓存/身份配对升级回退
- 源码/测试：`E:\jev狗头军师\Jev-workspace\scripts\verify_frozen_paired_rollback.py`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\frozen-pair-recovery-final\report.json`
- 边界：30项；合成业务行与显式测试操作者快照恢复，不是GUI自动恢复或生产业务验收。

### R28 不触碰生产、不关闭宿主、无遗留测试进程/监听
- 源码/测试：`E:\jev狗头军师\Jev-workspace\AGENTS.md`
- 专项证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\recovery-final-machine-state.json`
- 边界：以本轮最终机器状态补核对；数据库服务与用户应用不停止。

## 自启门禁：人工测试机验收清单

这不是通过替换工具绕过已拒绝命令的方案。不要注销/重启当前运行Codex的工作会话。请由操作者在独立测试机或下一次正常登录时进行真实Windows登录验收。

1. 使用独立目录中的160135测试包，先确认没有其他JEV运行；不能拿生产数据做本项测试。
2. 普通打开确认服务保持停止；在“服务状态”勾选“登录Windows后自动启动JEV和服务”。
3. 保存手头工作，按正常使用流程在测试机重新登录Windows（由操作者执行）。不需要以管理员权限运行或修改安全策略。
4. 不手动打开JEV或启动服务：确认托盘存在JEV，通过托盘打开控制台，记录版本、数据目录、服务运行状态和PID。
5. 确认运行的是所选测试目录的唯一Runtime，端口为预设值；不得同时启动另一个版本证明互斥失效。
6. 选择“退出JEV”，确认停服后主程序、所属Runtime和监听均消失。
7. 再次普通打开，确认没有暗中启服；如测试结束不保留自启，取消勾选并记录撤销成功。

交回的最小证据：测试时间/Windows版本、所用包release-id或SHA256、登录后未手动启动的说明、控制台状态截图、单实例PID/路径与退出后的端口结果。截图不要包含密码、JWT或业务数据。状态当前为NOT_RUN，不预填通过。

## 门禁通过后的精确下一步

- 核对人工证据属于本候选及真实登录，而非仅注册成功或手动点击启动。
- 将构建默认切换到Electron并更新文档/发布断言；WPF只保留历史回滚源码，不作为第二个正式桌面持续发布。
- 生成新的时间戳候选，不原地修改160135；跑受影响的构建、桌面/安装合同与退出回归，并核对配套数据和包体。
- 更新六阶段最终交付状态。远程发布、生产数据迁移、真实钉钉/NX/金蝶/OCR业务验收仍需各自授权或实际证据。

## 原始证据索引

- `E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\six-stage-requirement-audit.json`
- `E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\recovery-component-reconstruction-audit.json`
- `E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\recovery-candidate-checkpoint.json`
