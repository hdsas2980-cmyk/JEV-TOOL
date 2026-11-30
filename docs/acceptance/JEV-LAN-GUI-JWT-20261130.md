# JEV LAN / GUI / JWT 候选验收（2026-11-30）

## 结论与交付边界

实现、自动化回归、隔离实际包 API/LAN 回归已完成。候选尚未远程发布。GUI 服务状态页和三项主导航已观察；进一步桌面点击验收遇到 Windows 防火墙权限弹窗，未自动批准，完整视觉/点击验收待人工取消该系统弹窗后继续。不得将单元/契约测试等同于所有 GUI 人工路径已通过。

- 权威源码：`E:\jev狗头军师\Jev-workspace`。
- 最终候选：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261130-155833\jev-workspace`。
- 用户入口：候选根目录的 `Jev.Launcher.exe`；内部服务仍为 `Runtime\jev-runtime.exe`。
- `release-20261130-155302` 为中间构建，尚有本机重置入口12位限制，不作本轮交付。
- 当前工作树含此前未提交变更；没有 reset/clean、提交、推送或替换用户实例。
- 候选不复制原 `.auth` 和主机 env；首次使用需通过 GUI 设置本机账户，不使用验收脚本中的测试口令。

## 已实施

1. GUI 外部访问开关直接读写 `JEV_HOST`，不增加第二配置源。关闭=127.0.0.1；开启=0.0.0.0，仍允许手工指定本机网卡。开发转生产需确认，保存并重启生效。认证不关闭，Windows防火墙不自动修改。
2. 左导航为服务状态、系统设置、数据管理。账户与部署归入系统设置；采集存储为数据管理内的二级页。保留返回、未保存保护和退出停服逻辑。
3. 新密码为8～256字符，必须含ASCII大小写、数字、符号；空格不算符号，控制字符拒绝。GUI、本机 `auth-reset`、网关新建/轮换一致。旧账户可继续登录，不因升级被强制锁出。
4. JWT v2 删除冗余 role/type/app_id/csrf 等声明，完整HS256签名、issuer/audience、时间、身份/账户版本和撤销仍保留，角色由签名后的账号身份推导。旧v1有效令牌仍接受到期；重置、退出、网关轮换按既有语义撤销。
5. MSSQL桥接只形成评估，没有部署SQL过程、扩展或实际业务调用。

## 验证记录

| 验证层 | 结果 |
|---|---|
| 后端全量 pytest | 1028 passed，1条第三方Starlette弃用警告 |
| 前端测试 | 299 passed，0 failed |
| WPF导航/密码/访问策略/生命周期契约与单元测试 | 130 passed |
| 实际包API验证 | 24 passed |
| 实际包LAN/密码/监听切换 | 15 passed |
| 源码指纹复核 | 370文件与SOURCE-STATE相符 |
| 配置快照比对 | 2来源、2目标、12任务及2停用任务内容完全一致 |

实际包使用独立目录与18776端口，程序硬链接复用，数据独立为空白合成环境；候选原目录不用于启动验收。先回环启动确认LAN不可连，再通过本机设置入口切生产和0.0.0.0、重启，验证本机LAN地址可登录及携带Bearer访问，匿名拒绝。切回127.0.0.1后LAN监听消失。服务已停，未改用户8766实例。

最终清场：18776监听和本轮隔离进程均为0。原127.0.0.1:8766仍由PID15420监听。因系统弹窗阻挡，确认隔离服务停止后仅清理了本轮GUI进程；不声称已验证GUI点击退出路径。

实际包还覆盖：8字符复杂密码重置、弱密码拒绝且身份不变、旧JWT撤销、CSRF不能代替Bearer、Query token拒绝、网关角色不能访问管理/OCR/集成、备份包含独立采集库。

实际管理员JWT：v1 440字符 → v2 339字符，缩短23.0%；签名43字符，CSRF32字符。不能通过截短签名或复用CSRF实现32字符JWT。需要32字符访问凭据属于另一种服务端有状态凭据方案，不在本次偷偷切换。

## 本机LAN与真实外部访问的区别

本次只证明本机绑定自身LAN地址可以访问，不代表另一台NX主机穿过Windows防火墙已验收。正式使用须由管理员仅放行可信网段的指定TCP端口，并确认路由、网段隔离；不建议直接暴露公网。HTTP测试用于隔离验收，生产应通过HTTPS或受保护通道传输密码与Bearer。

Windows对隔离程序首次外部监听出现权限询问；未操作系统安全弹窗，不以关闭防火墙规避验收。

## 溯源与回滚

- Git HEAD：`f99d63a8445c97cb414a1fb8e236a8b0591d6b9b`，dirty=true；此HEAD不是本轮完整源码，必须以候选SOURCE-STATE/文件指纹为准。
- source_hash：`c2775357bf82832ab493f729fd35cf6de99503b2a2585a4e4717e77073d2df30`。
- release-store content_hash：`6fdbc21e5de532e2ae9a5c45812c793539a1d20ac6cfc445917848ca99ca09da`。
- 回滚节点：`release-20261130-123413`及其原数据目录，本轮不更改该运行实例。程序与配套身份/数据快照一起回滚，不能把旧程序直接指向已升级数据根。
- 本轮输入快照仅备份sqlite.db/cache.db，并非完整生产回滚备份；正式切换前仍须停服备份整个数据根（含jev.env、.auth、JEV_SC.db及外部存储备份）。
- 本机包包含历史配置，禁止作为公开远程资产直接上传。

## 证据和相关文档

本地详细证据：`E:\jev狗头军师\Jev-workspace\backend\artifacts\lan-gui-jwt-20261130`，包含candidate-final-build.log、package-api-acceptance.json、package-lan-acceptance.json、candidate-verification.json和输入快照证明。

脱敏摘要：本文件同目录 `JEV-LAN-GUI-JWT-20261130.json`。

评估：`E:\jev狗头军师\Jev-workspace\docs\development\JEV-NX-MSSQL-BRIDGE-ASSESSMENT-20261130.md`，含Microsoft官方依据及2012/2019兼容边界。

尚未执行真实NX→JEV→金蝶Save/Submit/Audit、真实钉钉采集、SQL2012实际引擎验收及存储过程部署。用户已验证NX支持Bearer，此事实来自用户反馈，不冒充本轮业务验收。

附：`git diff --check` 在本轮未涉及的 `backend/src/jev_workspace/core/deployment/environment.py:150` 报告末尾新增空行，未为此改动已冻结候选或清理其他历史改动。
