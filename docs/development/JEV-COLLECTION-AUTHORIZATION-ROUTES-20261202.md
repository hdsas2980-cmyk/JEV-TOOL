# 采集分权路由核对表（2026-12-02）

静态路由枚举辅助人工复核；不是运行结果。所有对象校验在服务端，不以Web隐藏按钮代替。

| 方法 | 路径 | 入口策略 |
|---|---|---|
| GET | /v1/collection/adapters | 已认证采集身份；静态目录或自己的权限 |
| GET | /v1/collection/tasks | 服务端对象read过滤（暂存另核owner） |
| POST | /v1/collection/tasks | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| PUT | /v1/collection/tasks/{identifier} | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| POST | /v1/collection/checkpoints | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| PUT | /v1/collection/checkpoints/{identifier} | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| DELETE | /v1/collection/checkpoints/{identifier} | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| POST | /v1/collection/tasks/{identifier}/publish | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| DELETE | /v1/collection/tasks/{identifier} | task.edit / tasks |
| POST | /v1/collection/tasks/{identifier}/archive | task.edit / tasks |
| POST | /v1/collection/source-contract | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| POST | /v1/collection/preview/dingtalk | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| POST | /v1/collection/preview/mqtt | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| POST | /v1/collection/preview/database | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| POST | /v1/collection/preview/mqtt-json | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| GET | /v1/collection/resources | 服务端对象read过滤（暂存另核owner） |
| PUT | /v1/collection/applications/{identifier} | source.manage / applications |
| PUT | /v1/collection/targets/{identifier} | target.manage / targets |
| DELETE | /v1/collection/resources/{kind}/{identifier} | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| POST | /v1/collection/targets/{identifier}/test | target.use / targets |
| GET | /v1/collection/targets/{identifier}/ddl | target.use / targets |
| POST | /v1/collection/targets/{identifier}/initialize | target.ddl / targets + target.use |
| POST | /v1/collection/tasks/{identifier}/run | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| GET | /v1/collection/runs | 服务端对象read过滤（暂存另核owner） |
| POST | /v1/collection/runs/{identifier}/cancel | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| POST | /v1/collection/applications/{identifier}/test | source.use / applications |
| POST | /v1/collection/tasks/{identifier}/schedule | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| GET | /v1/collection/legacy/preview | 仅管理员 |
| POST | /v1/collection/legacy/import | 仅管理员 |
| POST | /v1/collection/targets/{identifier}/table/preview | target.use / targets |
| POST | /v1/collection/targets/{identifier}/table/initialize | target.ddl / targets + target.use |
| PUT | /v1/collection/brokers/{identifier} | source.manage / brokers |
| POST | /v1/collection/brokers/{identifier}/test | source.use / brokers |
| PUT | /v1/collection/databases/{identifier} | source.manage / databases |
| POST | /v1/collection/databases/{identifier}/test | source.use / databases |
| GET | /v1/collection/databases/{identifier}/tables | source.use / databases |
| POST | /v1/collection/databases/{identifier}/describe | source.use / databases |
| GET | /v1/collection/tasks/{identifier}/progress | read / tasks |
| POST | /v1/collection/tasks/{identifier}/progress/reset | task.execute / tasks |
| GET | /v1/collection/legacy/handover | 仅管理员 |
| POST | /v1/collection/legacy/handover | 仅管理员 |
| GET | /v1/collection/resources/{kind}/{identifier}/credentials | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| POST | /v1/collection/resources/{kind}/{identifier}/credentials/rotate | 分支校验来源/目标/任务/暂存引用；见authorization.py |
| GET | /v1/collection/credential-audit | 仅管理员 |
| GET | /v1/collection/permissions | 已认证采集身份；静态目录或自己的权限 |
| GET | /v1/collection/principals | 仅管理员 |
| POST | /v1/collection/principals | 仅管理员 |
| PUT | /v1/collection/principals/{identifier} | 仅管理员 |
| POST | /v1/collection/principals/{identifier}/archive | 仅管理员 |

共 49 条方法/路径。新增路由没有明确分类时，非管理员默认拒绝；分类完整性由test_every_collection_route_has_explicit_classification检查。

## 下一步Web接入验收清单

- 登录：collection身份建立同源HttpOnly会话；刷新、超时、退出、权限变更后旧令牌失效；gateway登录规则不扩大。
- 路由：采集账号登录后落到采集任务；外部hash/历史回退到其他模块时转回采集，不请求管理员首页/OCR/集成API。管理员原导航不变。
- 展示：账户姓名/角色、实际授予对象，禁用或不展示无权动作；写操作仍由后端最终判定。
- 账号管理仅管理员可见：新增默认禁用/无权限，密码确认/眼睛按钮；编辑明确展示授权对象；归档二次确认；CAS冲突保留输入。
- 编辑器：来源/目标选择只列可用对象，保存、发布、运行、计划与DDL各自按钮匹配独立权限；无授权对象时明确空态，不伪装连接失败。
- 窄屏：卡片/字段标签与现有采集一致；权限矩阵不能溢出遮挡确认与返回；关闭/返回未保存保护。
- 账号权限变化：下次请求以服务端当前权限为准；已打开编辑器不能借旧页面继续越权。
- UI未完成前runtime不注册新身份解析器；不将后端专项回归作为可交付多角色产品。


## 2026-12-02 10:18 分权Web接入复验进展

本条覆盖前述“runtime尚未注册/Web未接入”的阶段状态：采集账户现已接入同一JWT身份服务及Web前置登录；管理员账户管理、按对象过滤、操作权限、仅采集导航、未保存保护和撤权回登录已经隔离浏览器验收。完整后端1623通过（0失败/skip，含本机MSSQL2019、MySQL8、Mosquitto），前端391、GUI142通过。源代码464项输入已固定，旧090223包不变；新候选仍在构建验收，不能提前称正式交付。详细交互证据见JEV-COLLECTION-AUTHORIZATION-BOUNDARY-20261202.md，操作说明见JEV-COLLECTION-ACCOUNT-OPERATIONS-20261202.md。真实业务与Windows托盘/开机门禁不变，不自动迁移或发布。


## 2026-12-02 10:27 分权候选验收收尾

release-20261202-101812已完成完整构建（1623后端/391前端/142GUI）、新包分权与重启验证、既有采集打包回归、最终包Web桌面/390px表单/返回验收及前后793文件hash审计。原核心15表118行、采集1表0行保全；未自动创建真实账号、未迁移正式库、未发布。旧090223复核保留，但新授权元数据要求兼容程序/配对数据回滚，不允许直接使用旧程序。详细固定hash、证据和未完成门禁见JEV-COLLECTION-CANDIDATE-ACCEPTANCE-20261202.md最新附录；账户使用见JEV-COLLECTION-ACCOUNT-OPERATIONS-20261202.md。现场JEV/验收端口已清空，Codex/ChatGPT原进程仍在；退出根因未确认。长期目标继续保留真实业务门禁，不标complete。

## 授权审计容量恢复（2026-12-02）

新增3条管理员专用路由，总计52条采集路由；默认拒绝分类测试覆盖全部路由。

| 方法 | 路径 | 入口策略 |
|---|---|---|
| GET | /v1/collection/principal-audit/preview | admin；只读容量/修订/指纹预览 |
| POST | /v1/collection/principal-audit/archive | admin；cookie须CSRF；显式confirm+CAS；同库原子归档 |
| GET | /v1/collection/principal-audit | admin；50条分页、归档ID限制、完整性检查 |

不授予采集角色任何审计读取或归档权限。归档不是账户归档，不撤销/恢复JWT。详情见JEV-COLLECTION-PRINCIPAL-AUDIT-20261202.md。
