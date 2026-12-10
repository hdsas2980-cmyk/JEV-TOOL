# JEV 0.3.10 发布验收（2026-12-10）

## 范围

本版本包含：
- 集成命令查询收敛为三种明确方式：`command_id` 查询 JEV 命令历史（存在原目标绑定时另外核对金蝶当前状态）；`task_id + target_id` 按金蝶内码读取；`task_id + target_number` 按金蝶编码/单号读取。查询接口拒绝 `record_id`。来源 `record_id` 与 `business_no` 投递参数未删除。
- 集成任务列表来源/目标链接筛选、搜索与默认折叠高级筛选。
- 网关目录、Web API说明、OpenAPI 契约与后端路由校准。

## 自动化验收

- 前端：547 passed；ESLint 与 Vite production build 通过。构建提示主 bundle 大于 500 KB，为既有非阻断 chunk-size warning。
- 后端：2568 passed，87 条条件性跳过，1 条 Starlette/httpx 弃用警告。
- Electron：75 passed。
- 查询、网关、投递选择器专项：148 passed（包括 `record_id` 查询返回 422，`command_id` 历史查询保持有效，目标 ID/编号查询组合校验）。
- 新增公开配置导出覆盖：已删除连接的恢复快照不进入公开库；任务契约保留模式执行精确比较；不同迁移模式允许有意的历史清理。
- 隔离冻结候选：20 项启动、认证、管理页、任务可见性、固定网关路由及查询组合检查通过；Runtime 正常停止，18876 端口已释放。未执行任何真实业务投递。

## 候选与交付数据

- 产品版本：`0.3.10`
- release-id：`release-20261210-123948`
- 构建源码提交：`7e73fbe389dec2aee62631be07c36feb2bb7965c`
- 源码哈希：`c10c3ceef2391587056626820454a5f207349d3005fd9cf3c774283ae5b5299e`
- 私有候选：`backend/dist/candidates/release-20261210-123948/jev-workspace`
- 便携包：`backend/dist/release-20261210-123948/release-20261210-123948-portable.zip`
- 远程组件集：`backend/dist/release-20261210-123948-remote`，含 11 个发布资产（manifest、校验文件、启动器、6 个组件包、portable 与校验文件）。
- Portable SHA-256：`25f08e7a10913d052ad22594a65a28bfd415b66f633ff3cf7eae1dfe536691d0`
- Bootstrap SHA-256：`1f62c06bc6106a264e9b6a71b4dae9dc98ba38015f64673bc2e92de5f342c223`
- 脱敏配置库 SHA-256：`49a92489e5c1927ed0fe4f7624b22a315992e1620378f9bf91c38f185f04f3f9`；保留 13 个集成任务定义及应用配置，历史记录 0，凭据值 0，需在新环境重新绑定和发布。
- 6 个远程组件重组为 389 个文件，与 portable 内容逐项一致；388 个内置 SHA256 清单项通过；portable 根数据库与 initial-data 数据逻辑一致。
- 安装/回滚隔离模拟：首次初始化成功、升级/回滚保留数据库、重复创建被拒绝；没有启动或更改用户当前运行库。

## 边界与回滚

- 不等同于 Apifox/NX 真实请求验证，也不等同于 NX→JEV→金蝶真实 Save/Submit/Audit 验收；使用者仍需完成最终 Apifox 与 NX 联调。
- Release 包未进行代码签名。
- 回滚节点：版本 tag `v0.3.10` 指向构建源码提交 `7e73fbe389dec2aee62631be07c36feb2bb7965c`；前一正式 tag `v0.3.9` 保留不变。用户数据升级继续遵循备份与不覆盖策略。
- 机器证据目录：`backend/dist/evidence/v0.3.10-release/`。该目录及私有候选不上传。

## 发布后匿名下载复核

- Release 发布后，不带 GitHub 认证，按 Range 分 35 段下载完整 portable；重组后的 SHA-256 与 Release asset digest 一致。
- 下载文件内 `sqlite.db` 与 `initial-data/sqlite.db` 逻辑内容一致，`PRAGMA integrity_check=ok`，保留13条集成任务。
- 在线 manifest、bootstrap、portable 的 Release asset 大小与 SHA-256 已在发布前与 GitHub 资产元数据比对一致；portable 另经匿名下载复验。
