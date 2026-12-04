# 采集网关接口契约（2026-12-03）

状态：源码实现、隔离回归中；不是已发布安装包。依据JEV统一六阶段主计划。

## 身份与边界
- 登录仍使用既有用户名/密码JWT流程，Authorization: Bearer <access_token>。
- 管理员或授权采集账户可调用；仅有网关SQL应用授权不能使用采集凭据。
- 触发需task.execute及对应source.use/target.use；查询需任务read；非管理员仅查自己发起的回执。
- 不开放管理免登录回退、不允许body指定actor、不信任X-Forwarded-For绕过IP规则。
- 网关关停阻止公共入口，但不影响内部采集计划、Web管理和GUI恢复。

## 触发
POST /g/modules/collection/run
Content-Type: application/json

```json
{"task_id": "已发布任务ID", "version": 1, "request_id": "nx-document-unique-request-0001"}
```

HTTP 200返回`run`和`replayed`。受理不等于成功，必须查`run.status`。
请求号16至80位ASCII字母/数字/下划线/连字符。同一次调用的重试不换请求号；有意新采集才使用新编号。
首次请求必须为当前发布版本。相同编号不可改任务或版本；草稿修改不影响执行定义。
原请求被拒绝也保留回执，不因重试自动执行；修改配置后需明确新请求号。

## 状态
GET /g/modules/collection/status?run_id={run_id}
仅接受 run_id 查询参数，禁止重复参数。

状态包括reserved/queued/running/cancelling/completed/cancelled/failed/rejected/interrupted。
completed才表明执行完成；interrupted表示结果需核对，不能理解为没有写入。
回执独立于近期采集日志保留窗口，不存来源记录和凭据。

## 限制与审计
- 公共网关512KB请求上限，现有限制队列、IP策略、JWT检查与trace审计。
- 每身份60次/分钟、突发10次，429附Retry-After；限流为单进程状态，重启重置。
- 回执持久化不自动过期，不保证跨任意手工删库/损坏/未配对恢复的恰好一次行为。
- 记录与业务核心一同备份。旧候选不具备collection_public_invocation_v1时拒绝回退。

## 待闭环
回执可视查询/留存维护、整体配对恢复、OCR与集成模块动作迁移、候选安装回归。不可用本接口局部通过替代这些验收。

## 2026-12-03 固定路径修订
旧中段拼接地址不再支持；外部调用方必须同步调整。触发任务标识 task_id 放入 JSON，查询 run_id 放入 Query；JWT、版本和幂等编号保持原约束。
