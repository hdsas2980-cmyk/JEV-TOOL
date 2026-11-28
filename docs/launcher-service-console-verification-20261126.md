# JEV 单实例服务控制台：范围纠正与验收（2026-11-26）

## 结论

已取消GUI候选版本支持，并实现为**只管理当前安装的本机服务控制台**。本轮是隔离环境GUI交付，不是正式8766部署完成，也没有增加DBAPI覆盖率。G6原目标保持暂停；严格覆盖率仍为19/27。

方案：`E:\jev狗头军师\Jev-workspace\docs\launcher-service-console-plan-20261126.md`。
入口：`E:\jev狗头军师\Jev-workspace\launcher\JEV.cmd`。
程序：`E:\jev狗头军师\Jev-workspace\launcher\dist\Jev.Launcher\Jev.Launcher.exe`。
证据根目录：`E:\jev狗头军师\Jev-workspace\artifacts\launcher-console-20261126`。

## 实际变更

- 删除GUI候选列表、切换/回退、新建候选、多profile选择、去重统计、接纳配置漂移等入口及相应GUI事件路径。
- GUI客户端公开服务请求仅允许status/start/stop；重启在同一安装上执行stop→确认停止→start→确认就绪。
- 绑定唯一安装身份、内容hash、地址和数据根；缺失或改变则拒绝控制，不猜测最新版、不默认换实例。
- 主界面显示当前状态、地址、PID、核对时间、只读构建身份；启动/停止/重启、工作台首页入口、托盘、日志入口、诊断摘要。
- 确认停止/重启的访问影响；关闭窗口仅收起托盘；退出可选择停止当前服务、仅退出控制台或取消，不遍历停止其他配置。
- 修复实际回归发现的主按钮前景色、操作过程状态徽标、诊断文本顶端对齐，以及状态轮询期间点击操作被静默丢弃的问题。当前服务操作会等待在途状态核对，期间禁止重复操作。
- README与G5/G6方案/路线图已明确撤销相冲突的多候选GUI设计；开发仓历史产物不删除、不伪装成正式可选版本。

## 验收环境

唯一绑定：gateway-g6-qa / 127.0.0.1:8886 / release-20261126-075155。
内容hash：d57c33a0903892da1118c333626a3a24596de64015f4632709b49915d6ff6c99。
界面明确显示“隔离验收环境 · 非正式安装 · 不承接业务数据”。未切换到已构建但未最终验收的G6 RC2。

## 测试与证据

| 项目 | 实际结果 | 证据文件 |
| --- | --- | --- |
| 编译 | 0警告、0错误；最终发布成功 | compile-final.txt / publish-final.txt |
| 自动测试 | 56项通过；包含文件完整性、安装绑定漂移、禁止候选操作、启动/停止/重启失败序列 | tests-final.txt |
| GUI范围 | 8类旧入口不存在；无候选/多配置事件路径 | scope-check.json |
| 视觉 | 默认1040×780逻辑窗口布局、主要按钮、状态、只读身份可读；修正主按钮对比度 | 01-stopped.png / 08-final-running.png / 10-final-stopped.png |
| 实际启停/重启 | 初次启动PID24848；重启更换为29308；修订后再启动11928；最终全部正常停止 | 02-running-ui.txt / 03-restarted-ui.txt / runtime-final-running.json / 10-final-stopped-ui.txt |
| 托盘与单窗口 | 收起后服务仍为原PID；再次启动入口恢复原窗口，未产生第二服务 | 05-tray-processes.json / 05-tray-restored.png |
| 端口冲突 | 用本次测试自建监听占8886，显示“端口被占用”、启停/重启禁用；占用者仍存活；自行释放后恢复已停止 | 06-port-conflict.png / 06-port-conflict-ui.txt |
| 工作台入口 | 实际按钮启动浏览器JEV工作台；源码固定根路径而非#gateway；8886根页面HTTP200 | workbench-root-http.json / MainWindow.xaml.cs |
| 诊断 | 只显示构建/指纹/环境/本机地址/PID/操作摘要，未读取env、SQL或业务数据 | 04-diagnostics.png / 04-diagnostics-ui.txt |
| 日志目录 | 实际打开当前绑定的data/.logs，无其他目录回退；未打开或复制日志内容 | 09-log-directory-ui.txt |
| 退出 | 服务运行时选择正常停止后退出通过；最终已停止状态退出通过 | final-runtime.json |
| 其他配置保护 | gateway-qa和gateway-g6-qa的profile.json SHA256均与开始时一致；未更改release/revision/端口绑定 | profiles-before.json / profiles-after.json |

说明：08-final-running-ui.txt记录了GUI运行时读回；短暂的启动过程也已观察到“启动中”。截图与辅助树可能跨一个状态刷新瞬间，是否真的运行同时以PID和监听证据交叉核对。

## 最终状态

核验时间：2026-11-26T08:19:32.0129337+08:00。
8766、8879、8884、8885、8886均无监听；无Jev.Launcher.exe、jev-workspace.exe或匹配本项目的Python服务进程。端口冲突测试监听已释放。正式8766未启动、未切换；未访问真实SQL Server/NX/金蝶。

## 尚未完成 / 不夸大范围

- 当前仍借用开发控制合同和唯一验收绑定；**正式单安装包、稳定数据目录、独立升级/失败恢复合同尚待实现验收**，不能直接视为已投产。
- 本次不做Windows Service、开机自启、任意端口编辑、远程部署或集群，不新增Java业务后端。
- 本次没有重新运行业务后端/前端全量回归；没有修改业务后端或网关交互源码。历史G6测试不在本报告中冒充本次测试。
- 默认尺寸视觉已检查；最小尺寸、多显示器/不同DPI、托盘每个菜单项、剪贴板复制和所有退出分支未逐一穷举验收。07-default-layout.png不是最小尺寸验收证明。
- 诊断摘要不含凭证不等于日志全文已经脱敏；日志分享前仍需人工检查。
- 未删除任何历史发布包、profile或业务数据；未提交Git，也未回滚其他未提交开发变更。

## 正确的后续顺序

先完成正式单安装/升级合同，再考虑明确需求下的便捷设置。升级失败恢复材料仅由维护流程使用，不恢复“多个候选供日常切换”的GUI。业务管理继续放在Web工作台；开发版本与去重仓继续留在开发工具中。
