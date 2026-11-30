# JEV v0.3.6 发布验收与回滚节点

日期：2026-11-30。Git tag：`v0.3.6`，发布标题：`JEV 0.3.6`。

## 版本身份

- 最终构建：`release-20261130-173533`。
- 正式程序：`backend/dist/release-20261130-173533/jev-workspace`（本地保留配置，禁止公开上传）。
- 公开资产：`backend/dist/release-20261130-173533-remote`，共11个文件。
- 完整包：`release-20261130-173533-portable.zip`。
- 下载引导入口：Release中的`Jev.Launcher.exe`；安装完成后的同名程序为本地WPF主程序。内部服务为`Runtime/jev-runtime.exe`。
- 源码内容指纹：`888eff994d3dbc1ba6e9316cca57d77d9928df263427bfbe44994d51b3127892`（371个构建输入）。
- 本地去重仓内容hash：`a90acedfc1aeb8d0feee07dcfd8dd117d1e3cb12cf9484ba8db06b5c40a69497`。
- 构建时HEAD为`f99d63a8445c97cb414a1fb8e236a8b0591d6b9b`加未提交变更，不能把旧HEAD当成本版本源码。发布提交以`v0.3.6^{commit}`为准，提交后再次核对上述内容指纹。
- 便携打包PowerShell脚本不在旧构建指纹选择范围内；本轮另行执行语法检查、拒绝覆盖测试、临时目录边界检查、公开metadata及逐文件hash审计，并随发布提交版本化。

## 本次及累计范围盘点

|模块|交付范围|边界|
|---|---|---|
|登录|独立登录页、HTML初始隐藏壳、Cookie恢复、登录后回原深链、退出/401清理、30秒可见页会话检查|不接受外站returnTo；403不是登录过期|
|鉴权|用户名/密码获取现有JWT，模块Bearer调用；网关专用账户范围隔离；注销/重置撤销|当前管理员样例339字符，保持现状；csrf_token不是access_token|
|GUI|服务状态/系统设置/数据管理；LAN开关；8位及大小写数字符号密码策略；配置职责文案修正|退出停服，关窗收托盘；本轮不拆采集顶级菜单|
|集成|来源/目标查看编辑删除、发现账套交互、引用/修订/未决命令保护|不改NX和金蝶业务链；真实Save/Submit/Audit仍待业务验收|
|OCR|现有识别、归一化、图片处理及调用范围回归|未新增业务识别类型；不宣称新增真实样本验收|
|考勤|已完成的钉钉采集范围冻结、独立JEV_SC持久存储、统一数据库驱动|不恢复NX投递/导入导出；通用采集仅文档评估|
|网关|JWT账户范围、配置API、合成SQLite查询发布与调用回归|不接触真实来源数据|
|发布|正式/候选/remote目录清晰、同release-ID命名、公开干净首装metadata|不覆盖既有资产；公开包不包含本机历史配置|

## 回归结果

|项目|结果|
|---|---|
|Python后端|1028 passed；1条Starlette弃用warning|
|Web|305 passed；lint和生产构建通过|
|WPF控制台|130 passed；构建通过|
|NativeAOT下载器|32 passed；系统.NET 9构建通过|
|最终打包API|24通过：账户/JWT/撤销/角色隔离/网关查询/备份等|
|最终包LAN与密码|15通过：loopback→LAN→loopback、弱密码拒绝、CSRF不能代替Bearer|
|MSSQL/MySQL采集存储|各6项真实临时库测试通过；临时库删除确认；未改业务库|
|浏览器全流程|13场景通过；最终包frontend与此验收逐文件hash完全相同，最终包另做3项登录冒烟|
|最终GUI|真实启动服务、修正文案、退出确认、停止服务及关闭进程通过|
|完整包安装回归|PASS integration-first-install-health-rollback|
|六组件安装回归|PASS integration-component-install|
|公开包审计|782个文件hash通过，8个被manifest引用的资产hash通过；六组件并集与portable完全相同|
|打包安全|已有ZIP拒绝覆盖且hash不变；临时stage无残留；不含DB/.auth/备份/日志和本机env凭据|

浏览器13场景涵盖：深链接前置登录、错误口令、Escape不可绕过、返回任务页、刷新恢复、退出清空、前进后退保护、网关编辑深链、撤销后401、卸载网关、再登录返回、外站returnTo拒绝。

初版候选`release-20261130-172424`用于发现GUI旧文案；修复后重新完整构建最终173533版。没有用初版二进制冒充最终包。
最终GUI隔离端口18776，退出后无监听/进程。用户原先运行的155833版8766实例未停止、未切换、未覆盖数据。

## 数据与升级

1. **公开包是干净程序，不含历史sqlite.db。** 新目录首次安装显示空任务是预期；已有安装更新应保留自己的数据根，不能用干净模板覆盖历史库或.env。
2. 本地最终程序核心库与运行实例在线快照14张表逻辑一致；保留2来源、2目标、12个任务配置及2个停用配置。不将这些私有数据发布到GitHub。
3. 升级前停止旧服务，备份完整数据根：`jev.env`、`.auth`、`sqlite.db`、`cache.db`、`JEV_SC.db`、相关附件/备份以及外部数据库原生备份。运行中只复制.db文件不能替代一致备份。
4. 旧API-KEY换短期Token调用不再可用；客户端改为用户名密码登录，再传`Authorization: Bearer <access_token>`。Cookie写操作仍需要CSRF。开发模式不绕过登录。
5. 首次安装在本机GUI设置账户密码；密码至少8位且同时有大写、小写、数字、符号。LAN访问需GUI外部访问配置和部署主机网络/防火墙策略，公网应部署HTTPS。
6. GUI负责主机参数和本地身份；Web负责模块数据库配置。账户重置会撤销旧令牌。

## 回滚

- 旧公开程序节点：`v0.3.5`及`release-20261130-092521`；当前用户本机155833候选继续原地保留，不纳入此次远程更新动作。
- 程序回滚必须配合**该程序升级前**的数据和身份快照；禁止把迁移后的库直接交给旧认证/存储合同程序。
- 新最终程序仅从候选目录移动到正式目录，786文件逐一hash前后相同；去重仓只修正source_bundle元数据，保留原manifest备份并验证content_hash不变。
- 本轮没有主动切换用户实例，因此不声称已完成用户生产实例升级或真实业务回滚演练。

## 仍需用户业务验收

- Apifox→JEV→金蝶及NX→JEV→金蝶真实Save/Submit/Audit。
- 钉钉真实返回、真实权限和NX读取采集表。
- 另一台主机跨防火墙LAN访问（本轮仅本机连接自身LAN IP）。
- 二进制未签名；下载器组合测试不等于所有真实网络、代理和Windows安全策略验收。
- 第4项通用采集服务仅评估；后续任务/调度/表结构变化需要单独授权、迁移与回归。

## 文档与证据

- `docs/development/JEV-V036-PLAN-20261130.md`
- `docs/development/JEV-SHORT-TOKEN-ARCHIVE-20261130.md`
- `docs/development/JEV-NX-MSSQL-BRIDGE-ASSESSMENT-20261130.md`
- `docs/development/JEV-GENERIC-COLLECTION-ASSESSMENT-20261130.md`
- 本地详细证据：`backend/dist/evidence/v0.3.6/`，最终包证据在其`final/`子目录。
- 公开远端核验结果另记发布回执；本文测试通过不替代远程发布成功回执。

## 正式发布回执

- GitHub已正式发布（非草稿、非预发布），latest为v0.3.6，标题JEV 0.3.6。
- 版本源码提交：`e9546d61741943475f4df837cfec3fce85bcbe2b`；提交后源码内容指纹与最终构建完全一致。
- 11个远端资产名称/大小/SHA-256一致；匿名latest清单、下载器、完整portable下载校验通过。
- portable SHA-256：`ee9f163cbd33b7515889060173d0f69d9c1a3c7171dd5d03e31b27113b8015e2`，197607479 bytes。
- 下载器SHA-256：`2f2789a839b6dde036a1c560629eb4f98a43cafb17f2f21482915b9c18e41b2d`，6652928 bytes。
- 完整包安装测试同时通过配置漂移拒绝、显式恢复、升级流程：`PASS integration-drift-refusal-explicit-recovery-upgrade`。
- 可复核的脱敏回执：`docs/acceptance/JEV-V036-PUBLICATION-20261130.json`。发布后回执提交仅补充文档，不改变v0.3.6二进制及其源码tag。
