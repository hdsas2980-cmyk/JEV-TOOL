# JEV G5 交付与验收报告

日期：2026-11-25。权威源码：E:\jev狗头军师\Jev-workspace。

## 1. 本轮结论

本轮目标已完成：内容寻址去重版本仓、独立可写运行配置、Python统一启停控制、.NET WPF薄控制壳，以及P01日期、P02表单、L02聚合监控。

固定27项的严格已覆盖数由16提升至19（59.3% → 70.4%）；剩余3项部分覆盖、5项未覆盖。这不是DBAPI全产品等价率，也不是生产验收完成率。所有业务仍由Python执行；没有保留或部署DBAPI Java后端。

最终停服核验：2026-11-25 17:37:56 +08:00，未发现JEV服务/启动壳进程，8766、8879、8884、8885均无监听。测试期间只使用8884、8885隔离环境，正式8766未恢复、未切换。没有连接真实SQL Server或触发NX/金蝶写入。17:46:47再次只读复核仍全部停止，当前选中最终候选、修订4；见final-readback.json。

## 2. 可以使用的入口与候选

- GUI唯一入口：E:\jev狗头军师\Jev-workspace\launcher\JEV.cmd。
- 直接EXE：E:\jev狗头军师\Jev-workspace\launcher\dist\Jev.Launcher\Jev.Launcher.exe。
- 最终候选：release-20261125-171947。
- 便携出口：E:\jev狗头军师\Jev-workspace\backend\dist\release-20261125-171947\jev-workspace。
- 受管代码：E:\jev狗头军师\Jev-workspace\backend\release-store\releases\release-20261125-171947\payload。
- 独立验收数据：E:\jev狗头军师\Jev-workspace\backend\release-store\profiles\gateway-qa\data。
- 当前选中最终候选，配置修订4，8884端口，停止状态。gateway-qa是开发免登录的隔离演示配置，含本轮沙箱夹具，不是正式业务配置。

版本身份：
- 内容hash：aae6e89264a9dadc56f9f68dd6bd7d7f8ee9d1211a182f1e1b23fd4ffb7c974a。
- 源码hash：bdd1cf33ab571f20ae8cbe386b098ef76db570176b35866adee5d7bebd292d43。
- Git HEAD：1e50d75a3ab81bef65739b96bfbe045ef1356ae4；dirty=true，218个受选源码/测试/构建输入被锁定；未替用户提交或重置工作区。
- 227个不可变文件。候选未做Authenticode签名；hash校验不能替代代码签名或抵御本机管理员主动篡改。

## 3. 空间：同一批30个历史目录前后比较

| 指标 | 结果 |
|---|---:|
| 原候选目录 | 30个，全部保留 |
| 有来源校验清单并成功去重的旧版本 | 28个 |
| 原范围去重前唯一文件字节量 | 7,741,697,274字节，约7.21 GiB |
| 原范围去重后唯一文件字节量 | 1,107,927,185字节，约1.03 GiB |
| 同口径减少 | 6,633,770,089字节，约6.18 GiB |
| 原可去除重复内容中实际减少比例 | 约93.1%，超过80%目标 |
| 非共享文件复核 | 657个原有文件hash未变 |
| 当前对象仓 | 326个对象，610,490,952字节，约582.2 MiB |
| 当前已登记并逐个通过校验的版本 | 31个：28个旧版本+本轮3个候选 |
| WPF发布目录 | 6个文件，共255,673字节，约249.7 KiB |

这些值按文件唯一(device,inode)身份的文件长度求和，**不是磁盘簇实际分配量或系统剩余空间差值**。资源管理器把硬链接路径相加仍可能显示较大“大小”，不能据此判断没有去重。对象仓统计与历史30目录统计口径不同，不相加宣传节省。

旧版本release-20261120-113025和release-20261120-161639缺少原始SHA256SUMS.json，未登记、未改动，不能伪造历史可信来源。最终全体dist目录为33个，包含这2个和本轮3个新候选。

原范围文件数7393→7395、逻辑字节数增加32768，数量差异集中在release-20261125-102152目录。该目录存在SQLite侧文件，但初始统计未保留逐文件路径清单，不能仅凭汇总确定两个文件的创建时点。657个原非共享文件严格hash不变；不把临时侧文件数量恒定作为数据保留指标。

今后每次构建先复用相同hash对象，版本视图用同卷硬链接组合；便携目录不可变部分也接入共享。成功构建默认清理本次私有build临时目录，失败构建保留诊断；可用-KeepBuildScratch保留。没有自动删除旧候选、旧构建诊断或备份；数据库快照仍需后续显式保留策略，不能声称磁盘增长归零。

另已核对并删除本轮下载且已解压验证的SDK ZIP（301,667,702字节）；安装在LOCALAPPDATA的单份构建SDK仍保留。此数不并入上述6.18 GiB。

## 4. 版本、数据、进程的隔离合同

1. Git管源码，manifest管发布身份，profile管可写数据；不是把完整EXE依赖反复放进Git。
2. 仅共享_internal、frontend和服务EXE。env、数据库、日志、锁和状态不共享；拒绝越界/重复路径/重解析点/跨卷隐式复制。
3. 启动锁定EXE、前端、release ID、内容hash、root和端口。控制器及GUI启动前校验整个payload，清理继承的部署环境。
4. 变更使用profile revision乐观锁和仓库/端口互斥。占端口则拒绝，不杀占用者、不自动漂移端口。
5. 停止核对EXE路径、PID创建时间、root、版本与前端身份，再发原生停止事件；不用“按端口杀进程”。
6. 切换必须先停服，先SQLite backup和env快照，再切程序。回退不会倒灌旧数据。
7. 数据合同外另检查实际网关配置需要的日期/表单能力；即使接口未上线，也拒绝降级到不支持它们的RC1。兼容数据时已实际完成最终候选→RC1→最终候选的启动循环。
8. 三份切换快照PRAGMA integrity_check通过，标记数据逻辑相等；SQLite backup文件头可能变化，不能要求快照与原库字节hash相同。运行目录标记库与env本身的前后hash保持不变。
9. 8766明确拒绝纳管，正式切换及业务数据迁移另行授权。当前是本机单用户控制工具，不是多主机服务编排平台。

## 5. WPF体验与维护边界

- 原生WPF窗口：候选选择、来源/内容hash、运行配置、状态/PID/端口、启停、校验、回退、打开网关、数据目录、操作记录。
- 独立一份薄壳，调用同一Python JSON控制入口；不承担SQL、网关业务、额外HTTP服务。脚本也调用同一入口。
- 原生通知区图标。收起后窗口消失但GUI和服务保持；再次打开入口恢复同一实例，后端PID不变。
- 关闭/最小化窗口只隐藏；明确退出区分“正常停止所有已纳管配置后退出”“仅退出控制台”“取消”。已实测选择“是”后GUI及服务正常退出。
- 没有登记Windows开机自启。默认窗口为1180×820，较小可用高度下通过纵向滚动到达底部退出区；没有改动网关现有导航和视觉风格。
- 依赖本机.NET Desktop Runtime 10；framework-dependent发布，不给每个后端候选复制.NET或Python运行时。构建使用本机独立SDK 10.0.100，未替换系统SDK。
- 本轮SDK首次执行生成了未受信任的标准ASP.NET开发证书；没有执行信任操作。后续构建关闭该自动生成功能。

## 6. 本轮网关增量与明确边界

**P01 日期**：专用date参数、日期控件和默认值；仅YYYY-MM-DD真实日历日期，支持闰年，拒绝时间戳/本地化日期/自动转字符串。缺省与显式null区分。SQLite显式ISO绑定，SQL Server适配层绑定datetime.date已做单元验证，**真实SQL Server仍未验收**。

**P02 表单**：POST选择JSON或application/x-www-form-urlencoded，HTTP测试与Python/cURL文档按配置编码；UTF-8、中文、加号、百分号、空串、0、false已验证。拒绝重复键、畸形编码、Query/body混合、类型不符、超限及内容类型不匹配。暂不含multipart、文件、数组或嵌套对象。

**L02 监控**：应用/API/平均耗时/直连IP Top5与全部筛选使用同一事务数据范围；保留真实小时趋势。HTTP记录与SQL执行通过trace关联，504后迟到的成功不能改写HTTP结果。捕获本模块路由内解析/认证/排队/执行失败，直连IP不信任转发头；旧数据/调试无IP时明示不记录，应用排行排除未认证、匿名和管理调试。

审计为独立有界单worker/64槽位；排队、失败、丢弃、延迟计数在UI可见，当前进程重启后计数重置。保留最近2000条，不承诺网络层、未匹配路由、模块关闭或存储故障下全量审计。审计计数/trace不存SQL文本、参数值或凭证。HTTP与SQL调试默认分开，8次HTTP和1次界面SQL调试分别显示8与1。

## 7. 验收证据

证据根目录：E:\jev狗头军师\Jev-workspace\artifacts\gateway-g5-launcher-20261125。

| 验收 | 实际结果与证据 |
|---|---|
| 全量回归 | build-rc3.txt：前端163通过；后端532通过、1条既有Starlette warning；这些是项目测试数，不是功能覆盖分母 |
| C#控制器完整性 | launcher-integrity-tests.txt：6项通过，无服务启动；正常/EXE漂移/依赖漂移/额外文件/缺失文件/清单漂移 |
| 完整候选 | build-rc3.txt、SOURCE-STATE.json、BUILD-IDENTITY.json；登记、去重、临时目录清理成功 |
| 实际HTTP及SQL | actual-exe-runtime.json：日期、表单编码、0/false、401/415/422/413、8请求8条相关审计、直连IP抗伪造、排行 |
| 故障与登录 | actual-exe-isolation.json：关闭/损坏网关仍核心ready、集成200；正式登录401→登录可用；三个临时实例均原生停止 |
| 负面控制 | actual-exe-guards.json：过期revision、8766、占端口、env漂移、文件集合漂移、不兼容回退全部拒绝；外部占用者仍存活，选择未变 |
| GUI运行与回退 | wpf-final-running.png/txt、wpf-incompatible-rollback.png/txt、compatible-rollback.json、operations.jsonl |
| 托盘/退出 | wpf-tray-hidden.json、tray-processes.json、wpf-exit-confirmation.txt、final-process-check.json |
| 浏览器视觉与交互 | browser-editor.png、browser-date.png、browser-rankings.png及对应DOM；日期默认值保存后接口下线，日志来源/IP筛选通过 |
| 空间与来源 | storage-before.json、legacy-compaction-applied.json、storage-final.json；31个已登记版本逐个校验通过，源码hash和GUI控制器指纹复核通过 |

过程中的失败没有隐瞒：RC2已写入版本仓后因登记结果封装读取错误返回失败；没有盲目重试覆盖旧ID。确认实际状态后去重，修复返回封装并增加dispatch回归，重建RC3作为最终候选。RC2及失败诊断保留，不推荐作为控制器。早期针对性测试日志也保留，最终全量通过以build-rc3.txt为准。

## 8. 未完成事项与下一目标

整体后续方案仍未全部完成。D01真实SQL Server、P03数组/复杂参数、D02额外生产驱动、S01动态SQL、S02多结果集、S03转换/缓存/告警、S04IP策略/限流、S05集群仍按覆盖矩阵保留部分/未覆盖。

下一阶段详见E:\jev狗头军师\Jev-workspace\docs\gateway-dbapi-roadmap-20261125.md的G6节：先按日常收益和风险拆成20/27、21/27、22/27门槛，未实施前不计完成。真实库验收与正式8766切换是独立授权门槛；不为凑100%引入Java、第二套账号或集群。
