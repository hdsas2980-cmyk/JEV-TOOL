# JEV 打印集成撤回与回归记录（2026-11-16）

## 结论与范围

按用户要求撤回打印集成，当前 8766 部署已切换为无打印版本。独立打印工程、历史适配代码和现场数据保留，待独立调优、验收及重新批准后才讨论接入。pdfme 风格复用只出待审核方案，现有设计令牌未改。

正式源码：`E:/jev狗头军师/Jev-workspace`。操作前对 32 项相关文件建立定点副本与 SHA-256 清单；未进行 Git reset/clean 或整目录恢复。

## 当前目录结构

```text
Jev-workspace/
  backend/src/jev_workspace/     当前 JEV API、生命周期与管理控制，无打印适配模块
  frontend/src/                 当前管理前端，无打印导航/API客户端/pdfme依赖
  design/                       既有令牌源与规则，本次未换肤
  printing/
    src/print-server/           独立 pdfme/TypeScript 服务，保留调优
    src/print-agent/            独立 Windows Agent，保留调优
    tests/                     原始独立打印测试
    jev-integration-archive/   已撤回的 JEV 适配层及历史专用测试，不参与默认构建
  artifacts/print-removal-20261116/
    baseline/                  撤回前定点源码副本
    live-backup/data/           现场配置、打印数据和业务库快照（含敏感配置，不对外分发）
    live-backup/program/        旧程序及 printing-runtime，可恢复备份，不自动运行
    live-cutover.json           当前切换/HTTP/逻辑数据指纹证据
```

运行目录保持不变：`backend/dist/release-20261116-000019/jev-workspace/`。目录时间戳仍为旧交付目录名，内部程序已替换，不能据目录名判断当前版本。

```text
jev-workspace/
  jev-workspace.exe             无打印版本
  _internal/                   Python、OCR、图像和数据库运行依赖
  frontend/                    无打印管理前端
  docs/                        当前说明
  jev.env                      既有配置，未改
  sqlite.db, attendance.sqlite3 既有数据，逻辑指纹未变
  print-data/                  全部保留，但当前 JEV 不读取/不初始化/不重种
  .logs/                       既有日志保留并追加
```

活动运行目录没有 `printing-runtime/`。历史版本、源码开发依赖和回滚备份可能仍有打印文件；未把保留备份误算成“已释放磁盘”。

## 撤回项与保留项

- 撤下 Node/.NET 子进程启动与关闭链路、同源网关、新旧 `/v1/print/*` API、打印页面/导航/设备保存动作。
- 恢复 `X-Frame-Options: DENY` 和严格 iframe/object CSP，去掉打印专属 `wasm-unsafe-eval` 等例外。
- 从 JEV 前端依赖声明与 lockfile 移除全部 `@pdfme/*`；独立打印工程仍保留这些依赖供调优。开发缓存是否留在 `node_modules` 不等于成品依赖。
- 默认 Windows 构建不再调用打印构建工具、不复制运行依赖、不捆绑旧打印说明；新增拒绝打印模块/Node/Agent/WinForms 的包审计。
- 保留上轮有用的带时间启动分阶段日志、昂贵初始化前的唯一实例登记，以及 OCR 预热。
- 保留 OCR `print_mode`：这是图像灰度增强参数，不是打印服务。
- 所有 `print-data`、旧 SQLite 模板设置、连接配置、业务记录与独立打印源/测试不删除、不重种。

## 实际部署与关机异常处置

原 JEV PID 22464，Node 37428，Agent 33572；均按路径和创建身份核验，不按进程名停止其他软件。

对旧 JEV 只发出一次正常停止请求。旧程序关闭监听后长时间停在 `Shutting down`，日志有 Windows Proactor 连接重置异常。关闭已核验的待撤下 Node 后，旧 JEV 仍未退出；不能据此把唯一根因武断归于打印流。

处置前再次确认：8766 无监听、无对外业务连接，金蝶 outbox 0 行、integration_runs 0 行，现场打印作业文件 0；先对两份 SQLite 执行在线 backup 并通过 quick_check，已有配置和打印数据亦已备份。随后仅强制结束核验过的旧 PID 22464，其 Job 对象释放后旧 Agent 同时退出。旧停止等待失败、探测失败及安全检查证据均保留，没有抹去失败记录。

之后才将旧程序和打印依赖移入 `live-backup/program/`，安装已测试候选，在原目录**只启动一次**新版本。当前 PID **24444**，端口 **8766**，ready=true，printing_available=false；唯一普通子进程为隐藏控制台宿主 `conhost.exe`，无 Node/打印 Agent。

新版本控制器就绪耗时 **5.115 秒**（单次现场样本，含进程启动与 OCR 预热，不是多轮性能基准）。业务日志：核心服务 0.220 秒，OCR 预热 1.873 秒，生命周期 ready 2.094 秒。

EXE SHA-256：`120228113d6b35fc6bfcb8a3684455dd5ce72d40555753a332885c93fe5613ae`。

## 回归结果与证据层次

| 层次 | 结果 | 证据 |
| --- | --- | --- |
| 前端单元/交互模型 | 54 passed，0 skipped | `frontend-tests.log`、`build.log` |
| 前端 Lint + 生产构建 | 通过 | `frontend-build.log` |
| 后端全量 | 构建时 220 passed；补充 5 项打印载荷拒绝测试后最终 225 passed，1 条既有 Starlette/httpx 弃用告警 | `build.log`、`backend-final-tests.log` |
| 修改文件 Ruff | 通过 | 撤回时定点检查及最终检查 |
| 冻结包构建/运行依赖审计 | 通过；无打印载荷/旧 Tk/Qt 入口 | 包内 `RUNTIME-CONTENTS.json` |
| 一次隔离 EXE 启动 | 4.714 秒 ready，OCR 日志完成；后续探测失败，不能说隔离 HTTP 全通过 | `frozen-regression/startup-regression.json` |
| 隔离探测失败后清理 | 源控制器身份限制和 conhost 断言问题已修正；原隔离实例已关闭，未再启动 | `frozen-regression/resumed-regression.json` |
| 现场新版本完整 HTTP 检查 | 管理登录、集成/考勤读取、首页 200；新旧打印路由 404；严格 CSP | `live-cutover.json` |
| 现场数据保护 | 两份 DB 各表行数/逻辑内容指纹相同；配置哈希相同；25 个打印文件全部相同 | `live-cutover.json` |
| 真实浏览器 | 无打印导航；旧 `#print` 回退 `#system`；控制台无 error | `browser-system.txt/png` |
| 设计令牌保护 | 源 JSON、schema、生成 CSS 哈希不变 | `integrity-and-size.json` |

所有证据文件相对 `artifacts/print-removal-20261116/`。测试数量变化来自打印历史专用测试被归档与新增负向回归，不把被撤回接口对应的旧正向用例算作现有能力。隔离失败不作通过上报；实际 HTTP 验收是在新部署唯一一次启动后完成。

## 包体与 GUI 运行依赖

无打印候选 `backend/dist/release-20261116-084436/jev-workspace/`：含交付说明约 **245.15 MiB、248 个文件**。此前含打印包约 927.27 MiB，当前候选减少约 682.12 MiB、约 73.6%。

主要剩余组成：`_internal` 235.16 MiB / 222 文件；前端 0.28 MiB / 3 文件；其余主要为 EXE 与说明。未打包 Node、打印 Agent、WinForms 或 pdfme 服务资源。

仍保留 OCR 所需 OpenCV 发行版的 Win32 UI/FFmpeg 能力，不能声称严格 headless 或所有 GUI 能力均消失。`conhost.exe` 是 Windows 无窗口控制台支撑进程，不是打印服务或 WinForms GUI。独立打印源码与可恢复备份的体积仍占磁盘，本次未销毁它们。

本次完成的是打印撤回回归，不是 NX→JEV→Kingdee 真实业务写入验收、物理出纸验收或 pdfme 换肤验收；这些操作没有执行。

## 后续边界

pdfme 视觉复用见 `pdfme-jev-token-reuse-proposal-20261116.md`，待用户审核后才做样张与令牌落地。打印重集成另行批准，先在独立工程调优启动、停止、包体与真实设备行为；旧进程停止挂起也应列入未来回归，不通过恢复入口掩盖问题。
