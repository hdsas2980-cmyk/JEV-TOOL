# 打印服务按 JEV 架构迁移

> 历史记录：此集成已按用户要求于 2026-11-16 撤回，不是当前启用说明。活动代码、发布和现场状态以 `print-removal-20261116.md` 为准；原源码/测试/打印数据保留，重集成须另行批准。

## 目标与边界

完整迁移 `Z:\D\deep-harness\imgtool\nxcells-webprint-integration` 的活动打印源码、模板制品、合同和测试。正式源码在 `Jev-workspace`，打包助手目录不是代码权威。不修改运行实例、不写业务库、不复制原项目打印机绑定、任务或会话、不触发物理打印。

范围包括：模板目录/不可变版本、发布/回滚/退役、回收站/审计、纸张目录、pdfme 可视化设计、中文字体/条码/二维码、主明细/分页/页头页尾、PDF 渲染/下载/会话、NX WebView2/CefSharp 桥和 JSON 适配、Windows 设备/配置/作业队列/幂等/重试/取消/Spooler/GDI 栅格化。

## 架构

- 复用 JEV 同源 FastAPI + 模块栏 + 管理员会话/CSRF；不是另一个登录系统。
- `printing/` 保留 TypeScript/pdfme 服务和 .NET Agent，不重写核心算法。
- JEV 生命周期管理两项 loopback 子进程，动态内部端口、每次启动随机凭据，不接管现有 5200/5201，不按进程名停服务。
- `/printing/` 提供页面、资产和模板 API，`/printing/agent/` 提供设备/作业 API，`/v1/print/service` 提供状态。机器业务接口沿用短期 token；NX token 不能管理模板或设备绑定。
- JEV AppShell 嵌入完整模板库与设计器；旧轻量模板 API 仅兼容保留，不充当新版本目录。
- `printing-runtime/` 保存可重建依赖，`print-data/` 保存本部署数据。仅空目录首次初始化模板基线，构建不覆盖现场模板/绑定/任务。

## 完成门槛

1. 源清单/指纹/适配差异可追溯，原模板字节与发布指纹有效。
2. 原 TS 单测/类型检查/构建、.NET API/栅格化测试、合同验证、构建工具回归通过。
3. JEV 鉴权/CSRF/机器权限分离、路径与 URL、错误/超时、PDF、生命周期清理与发布依赖测试通过。
4. JEV 前端测试/静态检查/生产构建和后端完整回归通过。
5. 使用独立临时目录和当前构建真实启动 JEV 与两项子进程，通过版本/发布/PDF/会话/NX 适配/作业幂等/中文字体/停服清理 HTTP 回归，不触发物理打印。
6. 浏览器检查 JEV 打印模块、设计器、模板操作和 PDF。物理出纸、现场驱动、真实 NX 宿主明确列为现场验收，不冒充已验证。

## 证据

迁移前相关文件在 `artifacts/print-migration-20261115/baseline/`。迁移于 2026-11-15 开始，最终发布链路回归于 2026-11-16 收尾；证据目录沿用任务开始日期。

### 范围与实现对应

| 范围 | JEV 实现与保留策略 |
| --- | --- |
| 完整原引擎 | `printing/src/print-server` 与 `printing/src/print-agent`；保留原测试、构建工具、合同、中文字体、样例与全部活动模板制品 |
| 工作台 | `frontend/src/print-workspace.js`；嵌入模板库、设计器、回收站、队列；本机设备/策略使用真实目录选择器 |
| 鉴权与网关 | `backend/src/jev_workspace/printing_api.py`；JEV Cookie/CSRF 与 NX 短期 Token 分权，业务头/幂等语义、PDF Range 和制品 URL 保留 |
| 进程与数据 | `printing_runtime.py`、`printing_windows.py`；随机私有凭据/动态端口、包指纹、部署独立目录、首次初始化、精确子进程句柄与 Job Object |
| 发布 | `printing/build_runtime.py`、`backend/build-windows.ps1`；包内 Node、生产依赖、字体/PDFium、自包含 Agent 和分发许可证 |
| 旧版兼容 | 原轻量 `/v1/print/templates` API 保留；旧编辑入口不再冒充完整模板版本库；原 `Project.ps1` 仅供上游独立开发回归 |

### 自动化与浏览器结果

| 验证层 | 结果 | 证据 |
| --- | --- | --- |
| 上游源清单/指纹 | 236 项全部有对应：217 项字节不变、19 项适配、缺失 0；模板/配置/合同/字体改动 0 | `source-manifest.json` |
| JEV 后端完整回归 | 223 项通过，含打印网关、权限隔离、生命周期与异常关闭仍释放其他服务/部署锁；1 项既有 Starlette 弃用警告 | `release-build-final.log` |
| JEV 前端 | 58 项通过；ESLint、脚本语法与生产构建通过；包含打印接口外部/管理目录分类回归 | `frontend-tests-final.log`、`frontend-build-final.log` |
| TypeScript/pdfme | 205 项通过，无跳过；类型检查、生产构建通过 | `release-build-final.log`、`build-runtime-final.log` |
| .NET Windows Agent | 15 项通过，无跳过；含真实 PDFium 栅格化，物理打印器使用原测试替身 | `release-build-final.log` |
| 原 Python 构建工具 | 15 项通过；保留原断言 | `release-build-final.log`、`upstream-build-tests.log` |
| 原合同验证器 | 通过；这是原项目 stdlib 合同/目录一致性验证，不冒充额外 JSON Schema 全引擎认证 | `release-build-final.log` |
| Python 静态检查 | 新增/改动 Python 文件 Ruff 通过 | `ruff-final.log` |
| 真实源码 HTTP | 15 个检查点通过；独立临时目录中启动真实 JEV + 两项引擎 | `http-source-final/http-regression.json` |
| 最终冻结包 HTTP | 15 个检查点全部通过；从发布目录运行 EXE，未设置 PYTHONPATH，使用最终包内前端/Node/Agent；含两次正常停服和实际服务强制终止后的清理 | `http-release-final/http-regression.json` |
| 浏览器交互/目视 | 源码部署与最终冻结包均完成；未触发物理打印，两轮捕获到的控制台 warning/error 均为 0 | `browser/browser-regression.json`、`browser/01`～`17` 截图 |

所有证据相对路径均位于 `artifacts/print-migration-20261115/`。

真实 HTTP 覆盖：服务归属、真实前端资产、登录/CSRF/Origin、原目录与发布制品指纹、中文字体、PDF/固定会话/下载、草稿/发布/回滚/退役/回收/还原/审计、纸张 CRUD、实际 Windows 设备目录、禁用绑定持久化、渲染器到 Agent 的 PDF 作业/Range/幂等重放与冲突、NX 扁平适配头、NX 短期 Token 与管理权限隔离、中文文本提取/栅格化、正常停服、重启保留数据、异常退出清理。没有调用物理 `action=print`。

浏览器实际操作：JEV 同源会话进入模板库，打开原 60×40 标签的 pdfme Designer，修改字段位置并保存为 `v1.0.1` 草稿，核实原发布 `v1.0.0` 未变；打开模板 PDF 与 Agent 作业 PDF，核实中文和条码可见；读取实际 Windows 打印机并保存**禁用**绑定，刷新后份数保留；检查队列“未提交 Spooler”和回收站页面。所有编辑只发生在随后删除的临时部署中。

### 适配差异和排错记录

- 原引擎算法没有重写；19 项源文件适配集中在同源路由/鉴权、动态端口、嵌入样式、发布 RID/锁文件和说明。新增适配器/测试由迁移目录独立保存。
- `contract-validation.test.ts` 唯一原测试逻辑改动是把夹具目录 `fs.cpSync` 替换为逐项 `mkdir/readdir/copyFileSync`，规避本机 Node 22 在中文路径下的原生崩溃；断言没有删减、跳过或放宽。
- 原始清单 API 会排序并添加 `thumbnail:null`；HTTP 检查同时核对磁盘种子原始字节和规范化后的 API 项，未要求服务改变原语义。
- 冻结 EXE 的控制台宿主 `C:\Windows\System32\conhost.exe` 不是打印引擎。回归按精确路径核验 Node/Agent，并将隐藏控制台辅助进程也纳入退出核对，而非把全部子进程数写死为 2。
- 浏览器收尾发现打印接口目录仍沿用旧版“模块冻结”分组提示；只将 `print` 纳入已有外部/管理接口分组，新增分类测试。重新执行前端 58 项/ESLint/构建后更新候选包的外置静态前端；EXE 与两项引擎无改动，再以更新后的完整候选执行冻结包 HTTP/浏览器核验。
- 中间失败证据保留在 `http-initial/`、`http-packaged/`、`http-packaged-final/`、`http-packaged-diagnostic/`，不计为通过；最终通过记录另列。

### 重跑

在源码根目录使用已配置项目依赖的 Python：

```powershell
python scripts/audit_print_migration.py --source 'Z:\D\deep-harness\imgtool\nxcells-webprint-integration' --output artifacts/print-migration-audit.json
python printing/build_runtime.py --output <新的运行依赖目录>
python scripts/test_print_runtime.py --bundle <运行依赖目录> --output <新的证据目录>
& backend/build-windows.ps1 -SourceDatabase <明确选择的隔离测试库> -RealTargetWriteTest not_applicable_print_migration_no_physical_print
python scripts/test_print_runtime.py --jev-executable <新发布目录>/jev-workspace.exe --bundle <新发布目录>/printing-runtime --output <新的冻结包证据目录>
```

构建输出目录已存在时拒绝覆盖。冻结 EXE 回归从发布目录启动、移除 `PYTHONPATH`，使用包内前端和两项包内引擎；Python 只用作外部测试驱动，不是发布服务的运行依赖。

## 交付结论

**源码迁移与测试回归完成；生产/现场验收保持 `audit_pending`。**

- 正式源码：`E:\jev狗头军师\Jev-workspace`。
- 最终测试候选：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261116-000019\jev-workspace`。
- 启动入口：候选目录内 `jev-workspace.exe`，本次没有替换当前使用中的助手或运行实例。
- 汇总证据：`artifacts/print-migration-20261115/final-audit.json`；候选目录同时附带 `PRINT-MIGRATION-REGRESSION.json` 和本报告。
- 候选使用单独新建的**空白测试库结构**，不含现场任务、连接凭据或业务数据；不是已经继承现场任务的升级部署，不应直接覆盖现有工作目录。
- 运行依赖包含在候选 `printing-runtime/`；实际回归已验证正常停服和父进程异常退出后清理所有测试子进程，临时测试目录已释放。

正式切换应另行在维护窗口选择目标部署、备份现场数据库与完整 `print-data`，确认连接凭据/管理员配置和 NX 调用入口后再启用所需设备策略。本任务没有执行该切换。

## 现场验收边界

迁移和测试回归不是生产切换授权。本任务不替换当前运行实例、不迁移现场 `print-data`，不写 NX/Kingdee 业务库、不启用设备策略、不提交物理打印。实际 WebView2/CefSharp 宿主交互、现场打印机驱动/纸张/方向/精度/双面及真实出纸仍需现场验收。原桥协议已有测试，不等于实际 NX 宿主已经实测。首次安装的设备绑定不会从源机器复制，后续升级必须停服备份并保留完整 `print-data`。
