# Electron主机与桌面阶段验证记录（2026-12-03）

状态：S5增量检查点；**不是六阶段完成，不是可发布候选**。S1主计划有效，S2/S3/S4/S5/S6门禁继续保留。

## 本次实现范围

1. 三页Electron主窗口：服务状态、系统设置、数据管理；窗口关闭收至托盘，退出必须确认服务停止。GUI不提供采集参数。
2. 复用Python配置、身份重置、核心数据库迁移/备份/导入，不复制业务实现。导入先显示来源/当前配置数量，再确认覆盖，Python执行指纹复核及备份。
3. 独立读写通道；读不阻止菜单切换，旧完成结果不回写新页面，不用后台快照覆盖正在编辑的revision。写操作和未保存修改保持保护；结束后恢复控件原来的禁用状态。
4. Windows全局租约与Job：只将主机helper自身及新建后代纳入Job；stop前核对PID属于此Job，拒绝停止同目录但非本会话创建的进程。EOF不扫描并停止现有服务，只由内核清理自有Job。
5. 路径绑定、安装标识、清单/内部Runtime指纹校验。拒绝符号链接/重解析路径、跨版本执行、无关自启入口，不自动选择版本。
6. 本地协议、沙盒、contextIsolation、白名单IPC、CSP。构建ASAR时不包含测试入口/测试数据/数据库/配置；安全fuse关闭RunAsNode、NODE_OPTIONS、Node inspect、file额外权限，启用ASAR加载/完整性。

## 实际发现及修复

- 写操作结束后统一启用按钮，会误启用不可迁移/回退等操作：现恢复每个控件原状态。
- 迁移预检返回阻断项并不抛异常：按ready_for_external_migration判定并显示阻断原因，不误报成功。
- 只监视os.getppid在Windows venv中会监视等待自身的Python重定向进程，父桌面退出不能终止服务。新增真实三进程故障测试发现该问题；现在只对已核实的venv重定向父进程上溯一层、核对创建时间并持有父句柄，不按进程名杀进程。
- 协议损坏后晚到hello不能重新取得写权限；超时不会重发或假装解除操作状态。确认helper退出、且fresh服务状态为停止后才允许退出。
- 首次硬件加速截图发生UnknownVizError；仅隔离fixture切软件渲染。生产硬件加速兼容性仍是待验收项，未伪称通过。
- 快速切页截图曾落在上一绘制帧；截图脚本加入双requestAnimationFrame和绘制等待。已人工查看最终系统设置/数据管理截图；缓存DOM延迟不是成品可见切页P95。

## 证据索引

证据根：`E:\jev狗头军师\Jev-workspace\backend\dist\evidence\unified-20261202`。

| 证据 | 结果与边界 |
|---|---|
| desktop-parent-exit-fixed.log | 主机会话/父进程/Job/只读会话/互斥定向58通过，含自有toy进程异常父退出测试 |
| desktop-node-final.log | Node 42通过，0失败/跳过；协议、安装绑定、权限、退出策略、Python设置读写 |
| desktop-real-host-lifecycle-parent-fixed.json/log | 真实Python Runtime隔离7项通过；没有外部业务调用；使用临时安装并清理自有进程 |
| electron-ui-software-final.json/log | Electron实际窗口16项通过；三页切换、未保存保护、密钥遮盖、状态按钮、预检阻断、导入预览/取消/确认与沙盒检查；synthetic fixture、软件渲染 |
| electron-service-status.png / electron-system-settings.png / electron-data-management.png | 上述隔离窗口截图，不是用户生产配置 |
| desktop-stage-wpf-tests.log / desktop-stage-wpf-build.log | 过渡WPF151通过，构建0错误0警告，尚未退役 |
| desktop-stage-frontend.log | Web前端420通过，lint/build通过；既有大于500KB chunk警告保留 |
| desktop-host-local-full.xml/log | 修复父进程重定向链之前：1835通过，17外库项跳过；不能作为最后源码全量结果 |
| desktop-parent-fixed-local-full.xml/log | 修复后最新本地全量1836通过、17外库项跳过、0失败，291.30秒；3条既有警告保留 |
| electron-artifact/artifact-verification.json | 独立Electron产物374406535字节，原生ico与安全fuse已验证；仅桌面，不含Runtime，publishable=false，不能作为portable.zip发布；为构建时检查点，后续已补主窗口单实例提示/销毁窗口退出防护，正式候选必须重建 |

本轮带临时MSSQL/MySQL凭据的全量命令被执行环境拒绝，没有执行；未绕过拒绝。后续本地全量不提供外库配置，明确保留17项跳过。此前1830项含外库无跳过的历史基线不冒充本次新源码结果。

## 交付前必须继续完成

- 下载器交接：不得让下载器启动的、非新GUI Job所属的Runtime被新GUI默默接管。建议新组件显式声明生命周期协议，下载器健康探测后先确认停服，再由GUI创建正式Runtime；安装/更新/失败回退都须覆盖，不仅改首次安装。
- 正式冻结Runtime包含desktop-host-session；Electron替换打包主链，再验收portable和remote安装。过渡WPF仍保留，未经验收不替换用户安装。
- 真实安装三页、托盘、异常退出、登录自启确实启动服务、退出停服、升级/回退保数据配对测试。
- 实际主机设置与数据管理全量字段的UI回归；真实外库连接/备份/迁移验收。
- S3：旧表合同/精确清理及恢复；自定义只读SQL、独立唯一键、日历计划、目标配对自动备份。
- S4：集成/OCR动作接入、回执可视维护和统一公开文档；OCR不套SQL请求体限制。
- S6：完整三引擎回归、保数据候选、安装回滚与源码/数据指纹。真实钉钉/NX/金蝶业务验收仍需明确区分。

本轮未退出Codex/用户浏览器、未更换用户安装、未远程发布、未操作用户JEV_SC数据。

## 2026-12-03 最新源码验收补充（不替代正式候选门禁）
- 新增旧核心/缓存存储维护的四项命名能力：核对、清理、恢复预览、恢复。GUI只承载核心数据维护，不承载采集业务参数。
- Electron Node协议与权限测试现为44项通过；真实Electron隔离界面25项通过，新增精确范围、取消、归档记录、独立恢复预览与防重复恢复。
- 证据：`backend/dist/evidence/unified-20261202/storage-retirement-electron-final/report.json`。实际截图 `electron-legacy-restore-preview.png` 已打开核看；30次缓存DOM切页P95=17ms，仅是synthetic/software-rendering测量，不等于正式候选端到端P95。
- 后端旧表维护专项29通过，包括真实CLI子进程stdin传参，SQLite三文件事务失败回滚、选择性恢复保留后续业务数据。外库原地旧表维护仍未实现，入口明确拒绝。
- 当前源码已远超早期桌面候选，不得用 `release-20261203-101646` 代表最新功能，也不得原地补写旧候选。
- 历史“未闭合门禁”中的S3只读SQL/独立唯一键/日历计划/配对自动备份和S4动作/回执源码节点已由实施账本更新；外库精确退役、正式成品生命周期及最终程序/数据配对升级回退仍待闭合。
