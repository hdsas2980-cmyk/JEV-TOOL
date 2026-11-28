# JEV 回滚节点：Launcher-owned Runtime v2

日期：2026-11-28

## 节点身份

- 功能基线提交：`172b6d49dc87de6b770d24b7200ee56c03d118b0`
- 功能基线提交时间：`2026-11-28T15:08:39+08:00`
- 回滚标签：`rollback/runtime-v2-20261128`
- 最终候选：`release-20261128-143214`
- 最终候选目录：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261128-143214\jev-workspace`
- 配置/数据来源候选：`release-20261128-093001`
- Release Store 内容指纹：`366f7996c9b4d8ade5f2c9312fa334d022282bfef744178666fbe3d9b76f2e5c`
- 包源码指纹：`7ae1e38552d5b3ae55638ed6bf96abebfde0c8663d383117cef74b557510c1a9`

标签建立在本记录提交之上；功能代码、规则、测试和清理工具的固定基线是上面的功能基线提交。

## 已验证状态

| 范围 | 结果 |
|---|---:|
| 前端 Node 测试 | 276 passed |
| 前端 ESLint/Vite | passed，2944 modules transformed |
| Launcher 测试 | 90 passed |
| 后端 pytest | 846 passed，1 个既有弃用警告 |
| 候选哈希 | 725 个文件通过 |
| Release Store | 712 个不可变文件通过 |
| 主数据库 | `sqlite.db` 14 个业务表完整且与来源逐行一致 |
| 缓存数据库 | `cache.db` 2 个业务表完整且与来源逐行一致 |
| 集成任务 | 12 个保留 |

生命周期已验证：登录自启动、无黑色控制台、窗口关闭收起托盘、正常退出先停服、Launcher 异常退出清理 Runtime。最终验收收尾时 JEV 进程为 0，8766/18894 监听为 0。

## 候选保留策略

清理后 `backend\dist` 只保留以下关键阶段：

1. `release-20261120-095403`：早期稳定集成基线。
2. `release-20261123-170344`：集成服务/集成执行并行菜单基线。
3. `release-20261125-171947`：网关与 Launcher 版本仓阶段。
4. `release-20261126-190045`：统一存储/外部数据库基础阶段。
5. `release-20261127-160441`：网关 G7 与外部存储阶段。
6. `release-20261128-093001`：任务发布、导航和命令恢复的数据来源基线。
7. `release-20261128-143214`：单一主程序入口与内部 Runtime 最终候选。

共删除 61 个重复候选和 11 个构建/缓存树，释放磁盘空间 3,443,445,760 字节。完整去重历史继续保存在 `backend\release-store`；清理证据见 `docs/evidence/release-cleanup-20261128.json`。

## 源码回滚步骤

1. 停止当前 JEV，确认 Launcher、Runtime 和目标端口均不存在。
2. 保留现场 `jev.env`、`sqlite.db`、`cache.db` 和备份；这些文件不在 Git 中，禁止被源码回滚覆盖。
3. 查看节点，不改现有分支：

   ```powershell
   git fetch --tags origin
   git switch --detach rollback/runtime-v2-20261128
   ```

4. 如需形成修复分支：

   ```powershell
   git switch -c recovery/runtime-v2 rollback/runtime-v2-20261128
   ```

5. 重新运行前端 276、Launcher 90、后端 846 项回归，再按 `backend\build-windows.ps1 -PreserveTaskConfiguration` 构建新候选。不要把旧候选目录直接覆盖为新源码。

## 发布包回滚步骤

1. 停服并备份当前 `jev.env`、`sqlite.db`、`cache.db`。
2. 验证目标候选 `SHA256SUMS.json`、`BUILD-IDENTITY.json` 和 Release Store 清单。
3. 以新目录部署保留候选，不在原运行目录上覆盖文件。
4. 使用同一配置/数据库快照启动，核对首页、任务数、网关数据源/API 数和数据库完整性。
5. 验证成功后才切换实际入口；失败则停止新目录并恢复原入口，不修改原数据。

## 未闭合边界

- 候选为本机 `unsigned` 联调包，不是生产签名介质。
- 本节点没有执行真实 Apifox -> JEV -> 金蝶或 NX -> JEV -> 金蝶 Save/Submit/Audit。
- 真实业务写入、金蝶状态核对和 NX 回写仍是独立现场验收门槛，不能由自动化测试结论替代。
