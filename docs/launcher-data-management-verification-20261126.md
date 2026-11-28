# JEV GUI安全参数、双库与数据管理验收（2026-11-26）

## 结论

最终候选 `release-20261126-143810` 已完成隔离环境实际验收。Python仍是唯一业务后端，WPF GUI只作为当前安装目录的本机管理外壳，不引入Java、ADO.NET或第二套业务存储实现。

已完成：

- SQLite核心/缓存双库布局、遗留分库安全整理、手动与自动备份、备份指纹及完整性核验。
- GUI管理管理员密码、部署模式、开发免登录、JEV-API-KEY及数据管理参数，全部写回当前安装根目录 `jev.env`。
- 敏感值默认遮盖；本机显式确认后显示，30秒或失焦隐藏；最终包实测33秒后窗口自动关闭且GUI未崩溃。
- GUI和可执行文件使用JEV ICO；标题栏图标、托盘收起、单实例恢复均完成实际检查。
- SQLite、pymssql、PyMySQL驱动由同一个Python运行时统一提供。

未完成且界面保持禁用：MSSQL/MySQL业务仓储切换、业务数据迁移、真实业务库读写回归、外部数据库原生备份/恢复。保存目标连接或 `SELECT 1` 连接成功都不能解释为业务存储已切换。

本轮未切换正式8766，未访问真实NX、金蝶、考勤或外部业务数据库。

## 包目录职责

| 目录 | 职责 |
| --- | --- |
| `_internal` | Python后端及打包运行依赖，是唯一业务运行时的一部分。 |
| `frontend` | Web工作台静态前端。 |
| `GUI` | WPF本机管理外壳及自包含.NET桌面运行时；通过本地桌面控制入口调用Python，不承载第二套业务后端。 |

## 最终交付

- 版本：`release-20261126-143810`
- 包：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-143810\jev-workspace`
- GUI：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-143810\jev-workspace\GUI\Jev.Launcher.exe`
- 无命令窗口入口：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-143810\jev-workspace\JEV.vbs`
- 隔离主验收目录：`E:\jev狗头军师\Jev-workspace\artifacts\launcher-data-20261126\installed-final`
- 自动备份隔离目录：`E:\jev狗头军师\Jev-workspace\artifacts\launcher-data-20261126\installed-final-auto`
- 源码hash：`af102b26d62ee322df96c38166a4407d7ad19c027bdbddc264239fa4408b4696`
- 内容hash：`03d329fefc7ab5e97059f9bf188c1c30fe877acfa05c44eceda8e2e7024490d6`
- 签名状态：未签名development联调包。

当前源码指纹与 `BUILD-IDENTITY.json` 一致。包内 `SHA256SUMS.json` 的728项全部核对通过；709个不可变文件全部进入硬链接去重仓。`requirements-production.lock` 和CycloneDX SBOM均包含PyMySQL 1.2.4。

## 存储布局

### sqlite.db：核心业务状态

- 集成任务、执行状态、幂等、outbox及核心设置。
- 网关数据源、分组、API、版本、访问策略和审计。
- 考勤同步任务状态。

### cache.db：采集数据

- 考勤人员。
- 考勤采集记录及NX导入状态。

`cache.db` 包含业务追踪状态，不能视为可以随意清空的普通缓存；默认纳入备份。

旧 `attendance.sqlite3` 和 `gateway\gateway.sqlite3` 不会在服务启动时静默合并。GUI只允许停服后执行整理：先创建迁移前备份，再逐表复制、核对行数与自增高水位、检查冲突和完整性，最后切换双库；旧文件永久保留，冲突或未知业务表会阻止覆盖。

## GUI安全参数

GUI共28项：Web原16项加本机“登录与部署”3项、“数据管理参数”9项。Web仍只开放原16项，不新增明文密钥查询接口。

| 参数 | GUI行为 |
| --- | --- |
| `JEV_ADMIN_PASSWORD` | 可重新设置；旧哈希密码不可逆时只能重设。 |
| `JEV_DEPLOYMENT_PROFILE` | 可选择production/development。 |
| `JEV_DEV_AUTO_LOGIN` | 仅development且监听回环地址时允许启用。 |
| `JEV_API_KEY` | 在接口参数页可设置；用于服务间换取短期Token。 |

敏感值留空不修改，保存使用revision防并发覆盖、跨进程锁和同目录原子替换。实际运行值在服务重启后生效。

## 最终包实际验收

| 项目 | 最终结果 | 证据 |
| --- | --- | --- |
| 包身份与完整性 | 源码hash一致；728项包SHA全部通过；709个不可变文件入去重仓；PyMySQL在锁文件和SBOM中 | `final-package-integrity.json` |
| ICO | EXE关联图标提取为32×32非白板JEV图标；标题栏实际显示 | `final-143810-icon.png`、`final-gui-runtime.json` |
| 敏感值限时查看 | 显式确认后可见；33秒后自动隐藏；GUI继续运行，无重入崩溃 | `final-gui-runtime.json` |
| 托盘与单实例 | 收起后窗口数0；再次启动同一路径恢复一个窗口，未产生第二GUI实例 | `final-gui-runtime.json` |
| 遗留库整理 | `sqlite.db + attendance.sqlite3 + gateway.sqlite3` 整理为 `sqlite.db + cache.db`；人员、记录、NX导入状态、同步任务、网关对象和集成设置保留；旧库hash不变 | `package-acceptance.json`、`fixture-original-hashes.json` |
| 手动备份 | GUI实际创建manual备份并通过指纹、SQLite完整性核验 | `package-acceptance.json` |
| 自动备份 | 新隔离安装启动服务后由Python服务产生automatic备份；不依赖GUI常驻 | `final-automatic-backup.json` |
| 密码重启生效 | 修改后重启：旧密码401，新密码200 | `final-runtime-security.json` |
| API Key重启生效 | 修改后重启：旧Key换Token 401，新Key 200 | `final-runtime-security.json` |
| 模式约束 | production+自动登录被422拒绝且配置文件不变；production重启不免登录；development+回环+自动登录重启后会话已认证 | `final-runtime-security.json` |
| 目标数据库隔离 | 保存MySQL/MSSQL目标配置后，状态仍为engine=sqlite、switch=false；未连接真实业务库 | `final-runtime-security.json` |
| SQLite连接测试 | 内存SQLite执行连接测试成功 | `final-runtime-security.json` |
| 备份核验 | 主验收目录2份备份均通过校验 | `package-acceptance.json` |
| 历史保护 | 开始登记的114个旧包配置、数据库和旧GUI绑定文件全部hash不变 | `preservation-before.json`、`preservation-after.json` |
| 最终清理 | 无本轮Jev.Launcher.exe/jev-workspace.exe；8766、8892、8893无监听 | `cleanup-final.json` |

证据根目录：`E:\jev狗头军师\Jev-workspace\artifacts\launcher-data-20261126`。

## 自动回归

- 后端全量：686 passed，1 warning。
- 前端：213 passed，lint/build通过。
- GUI控制合同：62 cases passed，未启动服务。
- 数据管理专项：31 passed，1 warning。
- GUI编译：0警告、0错误。

完整构建与回归日志：`release-build.txt`、`data-tests.txt`、`gui-tests.txt`、`gui-build.txt`。`backend-tests.txt` 是修复前的中间失败记录，不是最终结果；最终全量通过结果记录在 `release-build.txt` 和 `ui-fix-build.txt`。

## 备份准确边界

- SQLite在线备份使用SQLite backup API，每个数据库自身一致；不承诺两个数据库处于完全相同的业务时间点。需要跨库同一时间点时应停服备份。
- 备份包含业务数据库，不包含 `jev.env`。恢复需要保留安装配置及相同账号下的本机密钥上下文。
- 历史备份不自动删除，必须监控磁盘空间。
- 当前完成备份创建和核验，未提供自动恢复按钮，也未把恢复链路表述为已验收。

## MSSQL/MySQL边界与后续目标

当前只完成：

1. Python统一驱动发现与状态显示。
2. 目标主机、端口、库名、账号、密码配置。
3. SQLite本机测试，以及MSSQL/MySQL受控 `SELECT 1` 连接测试能力。
4. GUI明确显示“目标连接不改变运行库”，并禁用“切换运行数据库”。

后续必须独立完成：仓储方言抽象、全量schema迁移、主键/自增/冲突语义、事务和并发回归、迁移校验、切换/回退、真实MSSQL/MySQL业务库验收、外部数据库原生备份与恢复。路线见 `E:\jev狗头军师\Jev-workspace\docs\storage-backend-roadmap-20261126.md`。

## 最终状态

验收结束后GUI和两套隔离服务均已停止；8766、8892、8893无监听。正式8766未部署或切换。本轮没有删除旧发布包，没有覆盖已登记候选，没有提交Git，也没有回滚工作区中其他未提交开发内容。
