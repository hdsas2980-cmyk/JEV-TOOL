# JEV 开发与交付规则

日期：2026-11-28

## 1. 权威来源

1. 唯一源码权威目录是 `E:\jev狗头军师\Jev-workspace`。
2. `backend\dist` 是候选包，`backend\release-store` 是去重版本仓，`artifacts`/`backend\artifacts` 是验收证据；这些目录都不能反向覆盖源码。
3. 不以 `E:\jev狗头军师\Jev助手-狗头军师`、历史原型或已打包目录作为源码进行修改。
4. 工作区有未提交改动时禁止 `git reset --hard`、`git clean` 和整树覆盖。

## 2. 技术与进程边界

1. 业务后端统一为 Python/FastAPI，不保留或新增 Java 网关后端。
2. Windows 发布布局固定为：

   ```text
   JEV\
   ├─ Jev.Launcher.exe
   ├─ Runtime\jev-runtime.exe
   ├─ GUI\
   ├─ frontend\
   ├─ jev.env
   ├─ sqlite.db
   └─ cache.db
   ```

3. `Jev.Launcher.exe` 是唯一用户入口；`Runtime\jev-runtime.exe` 只作为内部服务组件。
4. 主程序与服务保持独立进程：Windows 由 Launcher 管理生命周期，Linux 可直接托管 Python Runtime。
5. 关闭窗口只收起托盘；“退出 JEV”必须先正常停服。停服未确认时拒绝退出，Launcher 异常退出由 Job Object 清理所拥有的 Runtime。
6. 网关服务按菜单、路由、代码模块、数据表和故障边界隔离，失败不得影响 OCR、考勤、集成等其他模块。
7. 在线引导安装根目录必须取用户下载的 `Jev.Launcher.exe`（包括远程下载时的临时文件名）所在目录；不得静默安装到隐藏的用户目录。
8. 在线更新源默认 GitHub，但必须支持显式 `--update-server` 镜像地址并持久化；远程地址使用 HTTPS，清单大小和 SHA-256 校验不得因换源放宽。

## 3. 配置与数据

1. Launcher 独占主机固定参数（主机、端口、模式、JWT有效期、存储连接和备份策略）的 `jev.env` 编辑；Web 管理考勤、采集、网关、集成任务等模块参数，持久化到统一核心数据库。不得重新提供两处可编辑的主机参数入口。
2. 管理员身份使用用户名/密码与JWT；GUI提供本机密码重置，不提供密码明文查询。废除API-Key和开发免登录；新密码输入支持显隐。
3. 核心持久数据进入 `sqlite.db`；可重建缓存进入 `cache.db`；钉钉记录持久进入独立 `JEV_SC.db` 或外部 `JEV_SC`。
4. SQLite、SQL Server、MySQL 使用统一驱动、连接测试、迁移、备份和回滚框架。模块不得私建重复驱动层。
5. 数据库变更必须保留原库、先做预检和备份、验证完整性后切换，失败保持原运行存储不变。

## 4. 集成与网关业务规则

1. 保存草稿与发布版本分离；普通保存不递增发布版本。
2. 幂等/人工复核锁定必须在界面展示原因、原命令、目标状态和可审计的重置/忽略入口，禁止要求用户每次修改代码解锁。
3. 目标状态未知时禁止自动重投，先查询原命令并核对金蝶。
4. 物料组、组织等层级数据必须覆盖上级字段；发现一项缺失时同时盘点其他同类任务。
5. 数据库 Explorer、SQL 提示和字段补全必须基于当前数据源、库、表/视图和别名上下文，不能返回无关表字段。
6. 网关首版以 dbapi 的视觉交互逻辑为主要参考，但后端执行、存储、权限和发布全部落在 JEV Python 工具集中。

## 5. UI/UX 规则

1. 首版即达到可验收视觉质量；功能完整与视觉交互同时交付。
2. 内容优先、压缩无意义边距，保持 JEV 现有设计令牌、对齐、密度和反馈风格。
3. 去掉 demo 味、AI 味和无效说明文案；标题、字段、操作按钮表达实际业务含义。
4. 所有进入详情、执行记录、目标状态等页面必须有明确返回路径，并验证浏览器前进/后退和直接路由进入。
5. 输入类布局优先“标题在上、输入框在下”；秘密输入框右侧提供眼睛图标或显示/隐藏按钮。
6. 页面结构调整时同步检查相邻模块的边距、宽度、滚动区、高度和响应式行为。

## 6. 候选、清理与版本控制

1. 候选构建放入 `backend\dist\candidates\release-YYYYMMDD-HHMMSS`；验收通过的当前正式程序为 `dist\release-YYYYMMDD-HHMMSS`，对应远端资产为同名 `-remote` 目录。语义版本通过 `dist\RELEASES.json` 映射，不复制一份程序仅用于版本号命名。
2. 完整历史由 Git 提交、标签、验证文档和 `backend\release-store` 去重对象共同表达。
3. 分类整理使用 `scripts\Organize-JevDist.ps1`：先 dry-run 生成清单，再对同一清单 `-Apply`；检查活动进程、限定根目录、拒绝重解析点、前后核对 SHA-256，只移动不删除。旧清理脚本在分类布局下拒绝执行。任何后续删除必须另行明确保留集合与数据备份，不绕过保护。
4. 构建日志归 `dist\evidence\builds\<release-id>`，测试证据按版本归档，旧打包副本归 `dist\archive`。完整包和组件使用同一构建 ID；不改已发布资产。详细流程见 `JEV-RELEASE-LAYOUT.md`。
5. 不把 `release-store`、`.venv`、`node_modules`、数据库、环境文件、日志、`bin/obj`、`dist/build` 提交到 Git。
6. UI-only 候选使用 `backend\build-windows.ps1 -PreserveTaskConfiguration`，切换前后比较任务和数据库快照。

## 7. 验收分层

1. 静态/单元回归、构建、哈希、数据保持、隔离生命周期、真实业务闭环分别记录。
2. 候选健康、浏览器验收和自动化测试不能替代真实 NX -> JEV -> 金蝶 Save/Submit/Audit。
3. 报告必须包含路径、版本、测试数、数据计数、监听端口、进程收尾和未完成边界。
4. 未验证的事项写“待验收”，不得写“已完成”。

## 2026-11-30 JWT与采集存储覆盖规则

- 本节覆盖旧免登录、API-Key和仅缓存约定，不恢复NX投递。GUI本机维护身份/主机/存储；Web维护模块参数。
- 考勤采集成功以目标事务提交为准；MSSQL默认`JEV_SC.dbo.DingDingAttendanceRecordTable`，MySQL无dbo。NX自行读表清洗，JEV到入库即闭环。
- 升级前备份完整旧目录，旧程序必须配旧快照回滚；不把旧运行时指向迁移后的新身份/数据目录。
