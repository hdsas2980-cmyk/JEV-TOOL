# 统一架构完整候选验收（2026-12-03）

状态：六阶段总目标继续有效，**未全部闭合、未远程发布**。本记录为最新源码/候选依据，不把旧候选或先前测试数字混入当前输入。

## 冻结输入与交付物

- 602个源码输入，SHA256：`ee1fb51b46a2bbaa2a7c3a90117274ac19528242af477ab56f69e7d86f0327d6`。构建前后相同。
- 完整候选：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261203-151423\jev-workspace`。
- 完整便携包：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\alignment-packages\release-20261203-151423-portable.zip`。
- ZIP 285944990字节；展开643226297字节（小于1GB），384文件逐项hash核验，Electron74文件齐全；不含历史sqlite.db/cache.db/身份口令/采集目标数据。
- ZIP SHA256：`70b626bbc7ac123fc6391a4be03d1db1b15bc7cb752f00aecf309abfca5c9df7`。
- 本地远程组件验收目录与完整包同级：`release-20261203-151423-remote`；没有上传GitHub。继承源码产品版本仍为0.2.0，不冒充v0.3.6正式发布；正式发布前版本元数据需统一。

## 回归结果

|范围|实测结果|
|---|---|
|完整后端|2076通过、87跳过、0失败，426.97秒|
|MSSQL/MySQL显式补测|原87个跳过testcase逐一匹配，87全部通过，254.94秒|
|不同后端用例合计|2163；不是单轮2163|
|Web|459通过，lint/build通过|
|Electron Node|45通过|
|实际Electron隔离界面|36通过，含对齐/撤销/取消/中断状态|
|NativeAOT下载器合同|43通过；二进制6683648字节|
|冻结Runtime安装应用层|5通过：失败首次安装清理、所有权交接、失败升级回退、成功升级保留marker、普通打开不自动启服|

外库清单：MSSQL24→24、MySQL5→5；无新增/缺失数据库，临时凭据删除。警告仍有Starlette弃用及Vite大chunk提示，不声称零警告。

## 真实成品验收

1. 真NativeAOT下载器通过本机回环源拉取六个实际组件，打开真实打包Electron，随后由其启动8766服务。不是fixture或GUI替身回调。
2. 安装内容在下载器目录下的`app`、`data`、`.installation`，不使用开发候选仓当用户目录。首次7个HTTP请求，此后普通打开与多实例恢复仍为7个，不检查网络渠道。
3. 停服后系统设置、数据管理仍可读取。普通再次打开保持已停止，不暗中启服。
4. 系统设置/数据管理最后连续30次切换成功。Windows UIA点击到标题/字段可读的P95=212ms，包含OS/工具开销；不能写成纯渲染P95≤200ms。早先1次UIA点击后5秒未变页，重取现场后恢复；原因未归属，保留截图/失败样本。原fixture30次缓存DOM测量P95=8ms，两种口径不得混用。
5. GUI自启开启/撤销及注册命令已实测，原注册项已还原。**执行登记的`--startup --config`命令被工具策略拒绝，未执行；没有改工具绕过，没有注销Windows或关闭Codex。** 不将注册成功当真实自启成功。
6. 正常GUI启动服务后，尝试打开旧候选101646，被提示“未启动第二个JEV主程序”；原Runtime PID保持32592，旧候选进程退出。
7. 关闭主窗口收至托盘；原Runtime PID不变。再次打开恢复同一主程序，不创建第二个服务。
8. 运行中选择“退出JEV”显示先停止服务的确认；确认后Runtime、主程序和8766监听均已退出。自建HTTP源也按父子PID、完整脚本路径、创建时间核验后停止，无遗留端口。
9. UI工具出现过原生对话框索引/坐标不可用，均重新观察唯一JEV窗口后操作，不按旧索引重试，不触及其他应用。普通备份间隔的UIA set_value不支持，未保存配置；未保存保护仍以36项隔离UI证据为准，不伪造实机编辑验收。

## 剩余门禁

- S2：一次先前UIA未确认输入及纯界面性能口径归因，真实未保存编辑补验。
- S5：登记自启参数执行（环境策略拒绝）、成品renderer异常后的退出；这些门禁通过前不退役WPF默认构建。
- S6：不同真实程序版本与真实核心库配对升级/回退最终验收。当前5项冻结安装测试保留marker，但不能替代所有业务数据配对验收。
- 真实钉钉、NX→JEV→金蝶、OCR识别质量、SQL Server 2012真机、生产TLS仍是独立业务/环境验收，不冒称通过。
- 总目标active；没有生产数据操作、没有覆盖已发布安装、没有远程发布。

## 证据入口

`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\alignment-candidate-checkpoint.json`

同目录的`native-navigation.json`、`native-first-start.jpg`、`native-offline-data-management.jpg`、`native-cross-version-refusal.jpg`、`native-running-exit-confirmation.jpg`、`native-final-state.json`、`alignment-owned-install-regression.log`及`alignment-http-cleanup.json`可交叉核对。源码与维护明细见主实施账本及外库退役文档。

## 后续增量（2026-12-03，以上151423证据不被覆盖）

真实不同版本配对回退已通过，详见`backend/dist/evidence/unified-20261202/frozen-pair-retry/report.json`及主实施账本。S6对应的配对升级/退役拒绝/显式快照恢复/旧程序重启门禁已有证据；仍需与最终候选输入核对，不把本项当六阶段整体完成。

源码新增Renderer原生恢复流程和测试，Node52项、Electron隔离UI36项通过；新605输入hash为`da0bf7091e6f7591c86ed3cd02a16886d1d422866fbd7b22419e9894e7a7a48c`。新候选160135构建中，成品故障恢复尚未验收。151423完整包保留为已验证检查点，不原地修改。

## 最新候选160135验收（2026-12-03）

本节覆盖前文“160135构建中/Renderer待验收/S2编辑待验收”的状态；早期证据保留不改写。

### 输入与产物
- 605项源码输入，hash `da0bf7091e6f7591c86ed3cd02a16886d1d422866fbd7b22419e9894e7a7a48c`；Git HEAD `c46b49683f52f70f4fee092dca645d83708983eb`，保留dirty工作树。
- 候选：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261203-160135\jev-workspace`。
- 完整包：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\recovery-packages\release-20261203-160135-portable.zip`。
- 包285946534字节，展开643230270字节；384文件hash与74项Electron清单通过。SHA256 `bf41fa87e50d6c96aebdddc03b3b6e3626004428ef9eff02e5a700670ca1409c`。无历史数据库/账户身份；同级remote组件目录已生成，仅本地资产，未上传。
- 继承源码版本0.2.0，unsigned，未发布；不得称为正式v0.3.6。

### 新增回归
- 本次完整构建：后端2076通过/87跳过（374.87秒），Web459通过及lint/build，Electron Node52通过。独立实际Electron fixture36通过。
- 后端源码、测试、打包输入与151423逐文件hash完全相同；之前87个MSSQL/MySQL显式补测结果继续适用于相同后端输入，但**本次没有重新执行这87项**。差异只有桌面主进程、恢复策略/测试及配对验收脚本，详见`recovery-source-delta.json`。
- 新160135和旧101646真实冻结Runtime再次完成30项配对升级/退役/拒绝旧程序/备份/显式恢复/旧程序重启检查，最终stopped/pid=null；证据`frozen-pair-recovery-final/report.json`。
- 真成品Renderer两次故障注入均仅终止已核实完整路径、父PID和创建时间的本次renderer。第一次原生提示→重新加载，Runtime PID22796保持不变；第二次原生提示→退出→停服确认，主程序与所属Runtime全部退出，8766监听为0。证据`recovery-native-result.json`及四张recovery截图。
- 151423真实未保存编辑补验通过：切页先提示、取消保留输入、显式放弃才离开；既有配置修改时间未改变，未保存合成值。相关UI文件在160135未改动。
- 两项验收脚本诊断错误保留说明：辅助请求误用`/health`得到404，不当作业务失败；CIM创建时间精度为微秒，第二次故障注入最初严格ticks比较拒绝，确认精度差4个100ns单位后在同一精确归属下比较微秒再执行。
- 构建后误用带写入副作用的identity CLI核对导致BUILD-IDENTITY时间戳变化，已从此前审计过的完整包精确恢复原文件；SOURCE-STATE未变，原包/组件从未改写，修复记录`recovery-metadata-postcheck.json`。后续只读核对调用source_state，不使用`--bundle`。

### 当前六阶段与唯一桌面外部门禁
- S1/S2功能、S3源码及本机三引擎、S4源码及本机回归完成。S2真实UIA端P95=212ms，保留口径限制，不宣称纯渲染200ms达标。
- S5真实成品恢复/托盘/停服退出/单实例/离线管理/安装交接已通过。**Windows自启登记执行仍因工具策略拒绝未验证；没有绕过、没有注销Windows。WPF默认构建因此仍保留。**
- S6当前候选全量构建、本地完整包/组件审计、真实配对回退已完成；最终桌面替代和交付受S5自启门禁影响，总目标未标完成。
- 需在测试机由操作者验证一次登录Windows后JEV主程序与所属服务自动启动，再通过“退出JEV”确认服务停止；不要求为本验收注销当前Codex会话。
- 生产钉钉/NX→JEV→金蝶/OCR质量/SQL Server2012真机/TLS部署属于独立业务环境验收。没有触碰生产数据或远程发布。

最新机器可读入口：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\recovery-candidate-checkpoint.json`。

## 最终范围审计入口

详见`E:\jev狗头军师\Jev-workspace\docs\development\JEV-SIX-STAGE-FINAL-AUDIT-20261203.md`。28项逐需求审计没有将自启登记当实际启动；当前未完成R23及依赖它的R24。六组件与完整包385归档文件（含SHA256SUMS）重建一致，证据`recovery-component-reconstruction-audit.json`。重复的外部策略阻塞已明确，等待操作者测试机自启验收；总目标不得标完成。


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

