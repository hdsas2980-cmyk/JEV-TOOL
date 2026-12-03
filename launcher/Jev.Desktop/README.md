# JEV Electron桌面主程序

核心原则：共用基础能力，保留业务差异。Electron只负责桌面交互和OS集成，Python保持唯一业务核心。

本目录是唯一受支持的当前桌面实现，正式构建由 `backend/build-windows.ps1` 默认选用。单独桌面产物不包含 Python Runtime，必须通过完整构建配套交付；不得将fixture或孤立桌面产物放入稳定渠道。WPF仅历史回滚留档。

## 实现

- `src/main.mjs`：本地协议/三页窗口/托盘/当前用户自启/命名IPC；默认启动不联网。
- `src/host-session.mjs`：私有持久Python主机会话，固定根目录、单项写入、超时不重发；损坏协议不能重新握手恢复权限。
- Python `jev_workspace.desktop_host`：全局主程序租约、Windows Job及父进程监视。只管理本会话创建的Runtime，不接管发现的已有进程；退出/失连不遗留自有子进程。
- `src/read-session.mjs`、`navigation-cache.mjs`：独立只读通道、缓存/合并请求/旧结果丢弃。读取不阻止导航，修改仍保留未保存保护。
- `src/security.mjs`、`preload.cjs`：主文档/主frame/调用方校验，沙盒、contextIsolation、本地资产白名单、CSP；无任意命令或文件访问桥。
- `src/installation.mjs`：portable/受管安装固定绑定、组件SHA256、身份/路径/符号链接校验，不挑选候选版本。
- `ui/`：服务状态、系统设置、数据管理。密码在输入框显隐；数据库导入须先预览再确认；所有业务操作仍由Python处理。
- `src/commands.mjs`：早期一次性通道只保留回归用途，正式main不使用它启动Runtime。

## 验证命令

在本目录运行 `npm test`：协议/导航/安装边界测试（包括隔离Python读写，不等于业务全量回归）。

隔离UI：`npm start -- --fixture --smoke-report <绝对JSON证据路径>`。仅未打包开发方式接受fixture；不修改自启/真实配置、不启动业务Runtime。项目新增测试后以本轮JSON报告计数为准，历史16项通过，截图与测试数据不代表生产验收。因本环境GPU截图失败，fixture明确使用软件渲染；保留最初失败日志，不推断生产GPU兼容性。

开发安装：`npm start -- --dev-root <包含jev.env的独立安装绝对路径>`。使用真实主机租约，不能绕过已有JEV。不会自动启动服务；不要指向用户的生产安装进行测试。

`tests/manual-host-lifecycle.mjs <证据绝对路径>`：显式真实Runtime隔离测试，只在主机没有其他JEV时执行。已验证7项，包括全局单实例、正常启停、配置重载、运行中拒绝close、断管不遗留自有Runtime。测试端口不是绕过全局互斥。

`node scripts/package.mjs <新的绝对输出目录>`：生成独立Electron测试产物，不覆盖已存在目录。固定Electron版本、原生ico、ASAR及安全fuse；不打入tests/scripts/node_modules/数据库/配置，不远程发布。

## 未闭合门禁

1. 下载器目前先启动Runtime再打开GUI；新主机会话拒绝接管已有Runtime。正式替换前必须完成安装/更新健康探测与停服交接，不能删掉所有权校验图省事。
2. 冻结Runtime编译、正式Electron打包链替换、原WPF退役、安装/更新/回滚配对验证。
3. 发布程序的托盘、Windows登录自启、渲染异常退出、跨版本互斥真机验证；现有测试不能替代这些门禁。
4. 真实设置元数据全量布局、外部核心库连接/迁移/备份/导入的成品交互验收。
5. 六阶段总目标其他未闭合项继续保留，以主计划和实施账本为准。

主计划：`E:\jev狗头军师\Jev-workspace\docs\development\JEV-UNIFIED-ARCHITECTURE-20261202.md`。
证据说明：`E:\jev狗头军师\Jev-workspace\docs\development\JEV-ELECTRON-HOST-ACCEPTANCE-20261203.md`。

## 历史阶段记录：2026-12-03 进度补充

旧核心/缓存维护入口已加入数据管理；不包含采集业务参数。Node测试44通过、隔离UI25项通过；旧表预览、清理取消/确认、恢复预览/取消/确认和维护记录已覆盖。这里只更新源码验证进度，仍未替换正式WPF，也没有宣称正式安装/生命周期门禁已闭合。

最新维护证据：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202\storage-retirement-electron-final\report.json`。

## 历史阶段记录：2026-12-03 用户自启验收之前

- 已完成真实NativeAOT下载六组件、健康探测停服交接、Electron所属Runtime启动；不再将上方“下载器先启动Runtime无法交接”列为当前阻塞。
- 完整151423候选已验证普通启动不联网/不暗启服务、托盘收起、退出确认停服、跨版本互斥、离线管理和真实未保存编辑保护。真实不同版本配对存储回退已通过，未操作生产数据。
- Renderer恢复增量：Node52项、实际Electron隔离UI36项通过，160135全新候选构建中；不能把151423当作包含该增量的成品。
- 当前仍不替换默认WPF：新成品Renderer恢复待验收；登记自启命令执行受环境策略阻止。没有绕过策略或注销Windows，不将登记成功冒充真实登录启动成功。
- 详情与证据以`docs/development/JEV-UNIFIED-CANDIDATE-ACCEPTANCE-20261203.md`及实施账本为准；没有远程发布。

160135最新补充：全新候选与完整包已生成，Node52/UI36、实际成品Renderer重新加载保留服务及异常退出停服通过，新旧冻结程序配对回退30项通过。当前未完成项已缩小为自启实际执行环境门禁与其后的默认WPF退役；不是Renderer待验收。完整结果见主验收文档最新章节。


## 当前状态与验收来源（覆盖上方历史阻塞描述）

2026-12-03 用户确认Windows登录自启主程序及服务、托盘打开、退出同时停服。来源为用户真机验收，非代理执行登录。新候选完整构建、组件审计及配对回退结果以 `docs/development/JEV-SIX-STAGE-FINAL-AUDIT-20261203.md` 的最新记录为准，保留上文阶段性证据历史。

当前构建入口已经统一Electron；历史自启阻塞由用户验收解除。不指定桌面类型已完成release-20261203-164115完整候选回归：后端2079+外库87、Web459、Node52、UI36、下载器43、配对回退30全部通过。新包真实启动及退出停服通过；继承证据范围见最终审计，不远程发布。
