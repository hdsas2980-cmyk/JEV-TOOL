# JEV → NX 共享令牌刷新

日期：2026-12-10。状态：候选实现，尚未连接真实 NX 数据库验收。

## 目标

NX 模板只负责读取共享 `access_token`、核对目标状态并触发已发布任务，不必各自执行登录接口，也不因多个模板并发换取/替换令牌而发生流程竞争。JEV 在后台定时签发 JWT 并更新 NX 的 `JU_VER` 令牌字段；新旧令牌有效期重叠，更新字段不主动撤销旧令牌，使已开始的 NX 请求可完成。

## 配置与行为

配置入口：集成服务 → 来源链接 → 编辑连接 → 右侧「NX 令牌同步」。配置表架构、表名、令牌字段、行定位字段/值、刷新周期（1/6/12小时）。默认表为 `dbo.JU_VER`，令牌字段为 `access_token`，到期字段为 `expires_in`。`expires_in` 应为 SQL Server `DATETIME2`（或 `DATETIME`）以保留时分秒；纯 `DATE` 无法表达精确到期时刻，配置启用时会被拒绝。保存连接后，后台调度器执行首次刷新并按周期继续；「立即刷新」用于人工验证。

写入采用参数化值、受限标识符、事务和行锁：校验令牌字段类型与容量、到期字段为 `DATETIME2`/`DATETIME`；先确认定位条件仅命中一行，再在同一条更新语句中写入 `access_token` 与 `expires_in`，并确认恰好影响一行，否则回滚。到期值写入 SQL Server 本地日期时间，以便与 NX 的 `GETDATE()` 同一时钟基准比较。当前不接受全表更新。失败保留已存在字段值，显示脱敏错误及最近状态，后台短暂退避后重试。JEV 退出时停止调度器。

JWT 有效期固定为24小时；周期可选1、6或12小时。令牌签发依赖已配置的 JEV 管理员身份；更新令牌时不存储或复用管理员明文密码。当前 JEV 集成外部执行及查询接口使用管理员 JWT 权限模型，因此共享值是管理员范围 JWT。若未来引入最小权限服务身份，应保持接口契约不变，并另行迁移令牌授权范围。

## 数据库要求

来源连接仍用于集成只读读取。令牌回写复用连接地址及账号，但仅在本功能配置明确启用时以可写连接访问指定 `JU_VER` 行；该数据库账号须有目标字段更新权限。启用前确认令牌字段容量足以容纳 JEV JWT、定位字段和值只命中一条记录，并确认 NX 模板读取的是同一记录。连接测试本身不写数据库；只有启用后首次刷新/手动刷新/定时刷新会写入。

## 回归边界

候选自动化覆盖 JWT 可验证、令牌重叠、单行 SQL 定位、参数化更新、事务提交/回滚和连接配置保留。未连接真实 NX 库，尚未验证 JU_VER 的实际列名/长度/唯一键、账号权限、NX 公式读取和真实 NX→JEV→金蝶业务闭环。生产上线前须由用户在测试账套确认一次读取及真实业务链路。

## NX 剩余时长计算

在 NX 查询/公式中可直接使用 SQL Server `DATEDIFF`：

```sql
SELECT
    GETDATE() AS current_time,
    expires_in AS token_expires_at,
    CASE
        WHEN expires_in IS NULL OR expires_in <= GETDATE() THEN 0
        ELSE DATEDIFF(SECOND, GETDATE(), expires_in)
    END AS remaining_seconds
FROM dbo.JU_VER
WHERE <唯一定位字段> = <定位值>;
```

`DATEDIFF(SECOND, GETDATE(), expires_in)`适用于当前24小时令牌有效期，返回剩余秒数；过期或空值钳制为0。`DATEDIFF`按指定日期部分的边界计算，作剩余秒数判断时应配合 `expires_in <= GETDATE()`；不要把 `expires_in` 建成只含年月日的 `DATE`。若 NX 公式只需要有效性判断，可用 `expires_in > GETDATE()`。此表达式只读，不要求 JEV 在 NX 数据库创建函数。
