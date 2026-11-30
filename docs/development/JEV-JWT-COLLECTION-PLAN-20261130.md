# JEV JWT 与采集入库改造（2026-11-30）

状态：实现、回归及候选交付完成；候选 release-20261130-123413，未远程发布。权威源码为 Jev-workspace，正式 v0.3.5 不覆盖。真实钉钉/NX/金蝶业务验收单列。

## 目标与约束
- Python/FastAPI 保持业务核心；WPF 只做本机控制、部署和采集存储管理。
- 统一用户名/密码登录签发 JWT；退出旧 API-Key 换 opaque token、免登录、URL token 传递路径。钉钉自己的 access_token 不在废除范围内。
- GUI 管主机/端口/部署/JWT 有效期与密码重置；Web 管模块参数、采集任务、集成配置。
- 考勤仅采集和持久化，不投递 NX、不公开考勤业务 API、不引入考勤计算或导入导出。

## A. 认证契约
- POST /v1/auth/login：JSON username/password，返回 access_token、token_type=bearer、expires_in。所有模块使用 Authorization: Bearer JWT。
- 默认本机管理员用户名 admin。已有管理员密码迁移为不可逆哈希；新安装必须在本机 GUI/CLI 设置密码，不生成默认共享密码。
- PyJWT 固定 HS256、固定 issuer/audience，验证签名及 exp/iat/nbf/sub/jti/ver/type。新密码采用 Argon2id，兼容读取旧 PBKDF2 哈希但登录后升级。
- 主机认证文件 .auth/identity.json 保存用户名、哈希、令牌版本、签名密钥及撤销记录；不存明文密码，不在 HTTP/日志/备份发布资产中导出。文件写入原子化，Linux 0600，Windows 用户保护和安装目录权限边界。
- JWT 默认30分钟（可配置300～86400秒），无自动无限续期；到期重新登录。退出撤销当前 jti；密码重置递增版本并轮换签名密钥，立即拒绝旧 JWT，重启后撤销仍有效。
- Web JWT 仅内存；同源 HttpOnly/SameSite Cookie 用于刷新页面恢复会话，不使用 localStorage。Cookie 管理写入继续校验 CSRF；Bearer 仍检查浏览器来源。模块业务接口仅接受 Bearer，不接受 query token。
- 网关保留应用分组授权、IP规则和限流。应用改用户名/密码登录获取限定 gateway scope 的 JWT，不能进入管理/OCR/集成接口。旧静态凭据失效，历史应用须设置新密码；管理员 JWT 可受控调用网关。
- 旧 /v1/auth/tokens 返回410迁移指引，不能签发；旧 bootstrap-key 不导出；旧开发免登录参数不再生效。
- 本机 GUI 重置须输入并确认新密码，提交时校验配置修订；远程 Web 不提供本机恢复旁路。HTTP生产部署需可信 HTTPS 反向代理。

## B. 采集存储选择与结构
- 默认持久记录写独立 JEV_SC.db 的 DingDingAttendanceRecordTable；cache.db 仅人员缓存/临时数据，sqlite.db 保留任务和模块配置。独立库便于备份、迁移，避免清缓存丢交付记录。
- SQL Server：JEV_SC.dbo.DingDingAttendanceRecordTable；MySQL：JEV_SC.DingDingAttendanceRecordTable（没有 dbo）。仅对明确指定服务器和固定数据库/表操作，不删除、不覆盖已有不兼容表。
- 保持现有 /attendance/list 采集接口（钉钉打卡结果）；字段跟随其原始响应，不宣称包含 listRecord 才有的全部定位/设备字段。保留 payload JSON 以兼容新增字段。
- 默认列包含 id/recordId/userId/groupId/planId/workDate/checkType/sourceType/timeResult/locationResult/baseCheckTime/userCheckTime/approveId/procInstId；毫秒时间保留 BIGINT，不做考勤清洗。扩展 recordKey、collectedAt、updatedAt、payloadJson 与来源命名空间用于幂等和追溯。
- 去重键优先来源空间+原始 id（其次 recordId 和稳定字段）；同记录更新原数据，不累计重复行。不依赖单纯 user/date，因为同日存在多次打卡。
- 人员/任务兼容旧双库，历史 attendance_records 可显式、可重入迁入新记录库，原库保留，不删除记录。
- 采集任务只有目标写入事务成功才完成；外库不可用必须失败，不静默改写 SQLite。失败重试幂等；缓存成功不能被当成交付成功。
- GUI 提供类型/主机/端口/用户名/密码/TLS、连接测试、初始化、保存、状态核验。测试只连接，初始化需确认且不切换运行配置；保存前检查 schema，重启生效。配置修改必须服务停止，避免在途任务跨库。
- MSSQL/MySQL 均复用 db_drivers / storage_external，不引入第二套驱动。TLS遵循已有规范。

## C. 验收与交付
- 认证：错误密码/限流/篡改/过期/错误issuer与audience/重置/退出/重启/旧key/query与免登拒绝；逐模块路由测试。
- 采集：字段/时间/重复/更新/事务失败/重试/原始JSON/迁移可重入/双库不破坏/外库建库建表及非破坏性复用。
- GUI/Web：用户名密码登录、错误可见、重置确认、菜单清理、采集配置操作顺序、返回和未保存提示。
- 全量后端/前端/GUI/Bootstrap测试，隔离端口、合成记录、外库隔离账号/库做运行回归；不触发真实钉钉/NX/金蝶写入。
- 源码与文档冻结后构建 candidates/release-YYYYMMDD-HHMMSS，保留2来源/2目标/12任务配置并核验快照；记录正式包未改、回滚节点和开放业务验收项。
- 本轮不自动提交/推送/发布。认证为破坏性API迁移，NX/Apifox应先切到登录+Bearer再验收。

## 阶段清单
- [x] 方案与目标落文件
- [x] JWT、迁移、旧旁路退出
- [x] GUI密码重置/部署及Web登录/文档
- [x] JEV_SC存储、初始化、幂等、历史迁移
- [x] GUI采集配置、手动/定时任务接入
- [x] 自动化、隔离数据库及UI回归
- [x] 候选、快照与回滚记录

## 技术依据
- FastAPI OAuth2/JWT 官方指南：PyJWT、密码哈希与 Bearer（2026-11-30核对）。
- PyJWT API：固定 algorithms、issuer、audience 和 required claims。
- 钉钉字段以现用 /attendance/list 原始响应为准；未获取到真实返回的扩展字段仅保留JSON，不猜测业务意义。

## 实施补强（候选构建前）
- 新密码Argon2；兼容旧短密码迁入但重置执行新强度要求。跨Windows账户DPAPI不可解密时仅允许本机显式重置恢复，不降级验证。
- 采集既有表验证列、类型、主键、空值约束和字符串容量，拒绝短字段静默截断。换引擎/主机/端口/用户名必须重填密码。
- 停服等待已执行采集结束再关闭数据库；目标失败不回退。独立记录库备份失败明确标记不完整，不伪报整次成功。
- 新版本声明JWT/持久采集能力；版本控制器拒绝把不支持版本指向新身份/采集数据。跨代回滚使用完整旧目录和旧快照，不原地降级。
- 验证范围与回滚交付记录已在 docs/acceptance/JWT-COLLECTION-20261130.md 汇总；同名 JSON 为脱敏验收摘要。
