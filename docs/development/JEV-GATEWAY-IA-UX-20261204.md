# 网关信息架构与视觉整理（2026-12-04）

## 结论与本轮范围

统一调用入口不等于统一业务编辑界面。网关负责公共调用治理；OCR、采集、集成仍分别负责业务配置、授权、发布及执行。用户创建的 SQL API 与系统提供的业务动作不混排。

本轮没有修改后端路由、权限、响应结构、调度、幂等或人工复核规则，没有写入或发布业务配置。

## 页面职责

| 页面 | 职责 | 编辑能力 |
| --- | --- | --- |
| 网关 / SQL API（原 API管理，路由保持 `#gateway/apis`） | 用户创建的 SQL 查询/命令接口、分组、上下线、导入导出 | 保持原能力 |
| 网关 / 模块接口（`#gateway/modules`） | 只读调用目录，所属模块筛选、动作/路径/方法搜索、调用说明 | 不编辑 SQL，不执行任务 |
| 各业务模块 | 原业务配置、任务和就近接口说明 | 不变 |
| 应用授权 / 访问策略 / 调用日志 | 网关公共治理 | 不变 |

目录复用 `/v1/gateway/workspace` 的 `module_actions`，没有新增手写接口列表或第二份后端实现。路径冲突提示独立为共用函数，在 SQL API 和模块目录均保留，避免分离页面后丢失风险提示。

## 实际路由盘点

依据 `backend/src/jev_workspace/gateway/actions.py`、`business.py`、`api.py`、`public_contracts.py` 与 `app.py` 的实际注册，非根据截图推断。

| 范围 | 数量 | 结论 |
| --- | ---: | --- |
| OCR 公共业务动作 | 5 | 状态、模板、模板识别、裁剪、身份证识别，均经 `/g/modules/ocr/...` |
| 采集公共业务动作 | 2 | `/g/modules/collection/run` 与 `/status` |
| 集成公共业务动作 | 3 | 执行、命令查询、运行记录，均经 `/g/modules/integration/...` |
| 旧业务地址兼容 | 8 | 复用网关路由类，仍受网关开关、JWT、IP策略、限流、审计约束；不是绕过入口 |
| 用户创建的 SQL API | 动态 | `/g/<用户路径>`，与模块动作隔离，`modules/` 保留路径仍做冲突保护 |
| 登录 / Web 管理 / 健康 / 本机控制 | 不计入业务动作 | 保留专用入口；不依赖网关才能登录、维护或恢复服务 |

准确表述：当前登记的三个业务模块共 10 个对外动作已统一网关治理；不是所有 HTTP 路由都归到 `/g`，也不是把模块管理接口公开。网关关闭时旧业务地址同样拒绝调用，Web 内部管理继续工作。

已有 `/g/modules/integration/runs/{run_id}` 仍是路径参数契约，与采集的固定路径规则不同。本轮不借 UI 整理擅自改变已安装调用方契约；如统一固定地址，应另做新地址、兼容期及消费者迁移测试，不能仅修改目录文案。

## 视觉与交互

- 去掉重复 `JEV · GATEWAY` 英文眉题及“统一查看”误导文案。
- 页面标题、按钮、表头、表格单元格、边框、背景、字体、间距改为引用现有设计令牌；不修改生成的 `tokens.css`。
- 紧凑工具栏与表格，保留 32px 控件、可见焦点、长路径换行、窄屏工具栏换行。
- 移除网关独有的弹窗背景模糊；继续复用普通/步骤窗口契约和 Lucide 图标。
- 公共输入框增加可配置的内边距变量，修正搜索图标与文字挤压。
- 模块搜索支持按钮和 Enter，筛选有计数、空态、清除；切换页面再返回恢复筛选。
- 业务目录仍为原生 HTML 表单/表格，加共享视觉与窗口组件，不宣称本轮完成所有 Element Plus 迁移。

## 验证边界

本轮检测到用户正在运行 `release-20261204-101038`（8766），不停止、不热替换、不另启完整 JEV 服务。界面回归使用 5188 的合成数据预览，挂载真实前端模块和权威动作目录，禁止 API 写操作与 Runtime 转发；不等同于新成品登录或端到端业务验收。

构建与测试结果在本文末尾追加。当前版本不自动提交或发布远程；新候选必须携带所选 sqlite.db 并核对配置数量。

## 最终构建与成品回归

后续复查时旧实例已经退出；确认没有运行中的 JEV 和占用端口后，使用新候选的冻结 Runtime 在隔离安装目录、18866 端口补做实际浏览器回归。未主动终止用户实例，未并行运行两个 JEV。测试使用已审核公开 seed 和合成账号，不使用私有任务执行真实业务。

### 交付与一致性

- 新候选：`backend/dist/candidates/release-20261204-105041/jev-workspace/Jev.Launcher.exe`。
- 版本基线：v0.3.8，本地未签名候选；未提交 Git、未发布远程，不能将含私有配置的候选整体上传。
- 回滚点：`release-20261204-101038`，保留原程序及配套数据库，不覆盖。
- 构建选项：`-PreserveTaskConfiguration -ProductionAuth`，数据库来源为上述回滚点的 `sqlite.db`。
- 源码指纹：`e2dda8f75cd1930fe5229e434b65cfa22dbaf78cd46c92264fff3d967bff1216`；构建后逐项核对633个文件，漂移0。
- 程序对象哈希：`4dbfeb2e3df9e4a768ec9bcd65d6e07e21a384c98c6373cfd396c27135725497`。
- 候选 `sqlite.db` 完整性检查为 `ok`；配置数量与所选来源一致：

| 配置类别 | 数量 |
| --- | ---: |
| collection-workspace-v1 | 1 |
| collection_applications | 1 |
| collection_checkpoints | 0 |
| collection_targets | 1 |
| collection_tasks | 1 |
| gateway_endpoints | 1 |
| gateway_groups | 2 |
| gateway_sources | 1 |
| integration-config | 12 |
| integration-target | 2 |
| integration-write-policy | 1 |
| ocr-templates | 1 |
| source | 2 |
| suspended-integration-config | 2 |
| workspace-module-settings-v1 | 1 |

### 测试结果

- 前端：487 passed。
- 后端：2122 passed，87 skipped，1条既有 Starlette/httpx 弃用提示。
- 桌面 Node：70 passed。
- 前端构建存在超过500KB分块提示，不影响本次构建成功。
- 合成界面：1366/700宽度下无宿主水平溢出，控件高度32px，搜索左内边距32px；筛选、搜索按钮及Enter、空态、清除、调用说明、SQL编辑器返回通过。
- 冻结成品：登录深链、刷新保留登录、SQL/模块页面分离、后端10动作目录、模块筛选、Enter搜索、调用说明开关、返回恢复筛选、六个网关子页、数据源弹窗开关通过；最终控制台错误0。
- 未保存/发布配置、未执行SQL、未进行真实 NX/金蝶/钉钉调用；本次并非跨机器局域网实测，也不替代完整 Electron 手工验收。
- 已关闭本轮测试页并正常停止测试 Runtime：`stopped_confirmed=true`；收尾查询5188、18866均无监听，未发现运行中的JEV实例。

证据位于 `backend/dist/evidence/gateway-ux-20261204/`：`build-output.txt`、`browser-report.json`、`candidate-browser-report.json`、`runtime-stop.json`、`final-delivery-check.json`及页面截图。实际成品截图包括 `candidate-sql-api.png`、`candidate-module-directory.png`、`candidate-source-dialog.png`、`candidate-access-policy.png`、`candidate-logs.png`。
