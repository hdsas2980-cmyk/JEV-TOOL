# 控制台、采集与弹窗整改（2026-12-03）

## 目标与边界
共用基础能力，保留业务差异。本次不发布、不替换用户运行实例、不调用真实钉钉或写入来源/目标业务库。

1. GUI 新增运行参数：复用 Python MODULE_SPECS、校验与 CAS，数据仍保存在选定核心数据库；服务停止也可维护，外库故障不得回退创建空库。Web 移除系统设置，安全与认证说明进入账户菜单。任务、应用和来源目标仍由 Web 管理。
2. 采集管理接口统一固定路径，资源标识放查询参数，操作数据放 JSON；对外仍通过网关。旧中段路径停止支持，同步前端、授权、接口目录、测试；拒绝重复资源选择参数，防止授权/执行对象不一致。
3. 钉钉来源确认说明改为可见带标签的确认区域；明确确认的是固定结构，不是授权和真实数据验收。提供按部门分页枚举人员，可按姓名选择回填 ID；只有用户明确点击才读取通讯录，不保存人员名单或凭据。预览一天最多5条，不写目标。
4. 公共弹窗两类：普通、步骤。共用标题/关闭/最大化、尺寸、滚动、底部与键盘规则；未保存保护保留，读请求可关闭，写操作不假取消。迁移采集、OCR、集成、网关入口而非只修截图。

## 实施顺序与验收
- [x] GUI 参数读写与停止态维护逻辑、导航切换：Python/桌面隔离测试通过；Web 无重复参数入口，旧链接提示新位置。真实安装包及外库离线维护仍待候选验收。
- [x] 采集固定路径：路由/前端请求/授权/文档同步，固定路径与对象授权测试通过。
- [x] 钉钉人员枚举：合成响应覆盖确认、分页、空结果、错误、配置变化、最小个人信息与取消保护；真实通讯录权限另行验收。
- [x] 两类弹窗：普通与步骤、滚动、Esc/关闭、未保存保护与嵌套选择器已做隔离界面验证。
- [ ] 真实窄窗口视觉验收：本轮浏览器视口覆盖未生效，不计为通过。
- [x] 后端/前端/桌面回归与隔离 UI 验证完成；真实业务与窄窗口验收边界如下。

## 数据与回滚
不改变数据库格式或发布版本。本次 GUI 只是改变运行参数编辑入口，不迁移数据库或复制为 env；保存返回重启生效提示。保留当前用户实例与 v0.3.7 发布资产。候选构建另需重新选定一致性 sqlite.db 快照。


## 实现落点
- Electron：新增 runtime 导航、受限 module-settings / save-module-settings IPC；Python 同库元数据、白名单校验与 CAS。展示 OCR 预热、OCR 线程、网关启用、网关受控写入四项；不恢复钉钉旧 env 参数。
- GUI 读取仅打开已有核心库，不执行 schema 初始化；未初始化、外库不可用时失败，不偷偷创建 SQLite。原系统设置/数据库/密码重置流程不变。
- Web：隐藏 system 主导航，仅保留账户菜单的管理安全与认证说明。旧 #system/settings 归一到安全说明并提示新位置；旧参数 HTTP GET/PUT 在鉴权后返回410，不能作为第二编辑入口。
- 采集管理：固定路由标识改为 Query，授权与执行读取同一参数；禁止重复 identifier/kind/run_id。对外接口文档来自网关动作目录，不复制实现。
- 钉钉：只读部门/人员发现由 Python 适配器处理固定鉴权协议；部门按需展开、人员每页50，浏览器单次最多5000。人员仅返回 name/id；不返回手机号、原始payload或令牌，不写数据库。人员选择和考勤记录预览分开确认；任务多选，预览单选。
- 公共弹窗：ui.js 统一普通/步骤、small/medium/large尺寸、标题与SVG操作、最大化、Esc与焦点返回；dialog-system.css 同时注入网关 Shadow DOM。managed-dialog 与 review/expression 使用统一 discard/busy 关闭判定；集成/OCR保留其业务提交保护。纯选择器可取消不修改父编辑值。

## 接口迁移（调用方必须同步）
```http
POST /g/modules/collection/run
Authorization: Bearer <access_token>
Content-Type: application/json

{"task_id":"实际任务ID","version":1,"request_id":"caller-unique-request-0001"}
```
```http
GET /g/modules/collection/status?run_id=实际运行ID
Authorization: Bearer <access_token>
```
旧路径停止支持，不默默转发或重投；JWT/发布版本/幂等/对象授权不变。

### 管理接口路径清单

| 原路径（不再支持） | 新路径及 Query |
| --- | --- |
| `/applications/{identifier}` | `/applications/item?identifier={identifier}` |
| `/applications/{identifier}/test` | `/applications/test?identifier={identifier}` |
| `/backup-pairs/{identifier}/verify` | `/backup-pairs/verify?identifier={identifier}` |
| `/checkpoints/{identifier}` | `/checkpoints/item?identifier={identifier}` |
| `/databases/{identifier}` | `/databases/item?identifier={identifier}` |
| `/databases/{identifier}/describe` | `/databases/describe?identifier={identifier}` |
| `/databases/{identifier}/query/describe` | `/databases/query/describe?identifier={identifier}` |
| `/databases/{identifier}/tables` | `/databases/tables?identifier={identifier}` |
| `/databases/{identifier}/test` | `/databases/test?identifier={identifier}` |
| `/principals/{identifier}` | `/principals/item?identifier={identifier}` |
| `/principals/{identifier}/archive` | `/principals/archive?identifier={identifier}` |
| `/public-receipts/{run_id}` | `/public-receipts/item?run_id={run_id}` |
| `/public-receipts/{run_id}/archive` | `/public-receipts/archive?run_id={run_id}` |
| `/resources/{kind}/{identifier}` | `/resources/item?kind={kind}&identifier={identifier}` |
| `/resources/{kind}/{identifier}/credentials` | `/resources/credentials?kind={kind}&identifier={identifier}` |
| `/resources/{kind}/{identifier}/credentials/rotate` | `/resources/credentials/rotate?kind={kind}&identifier={identifier}` |
| `/runs/{identifier}/cancel` | `/runs/cancel?identifier={identifier}` |
| `/targets/{identifier}` | `/targets/item?identifier={identifier}` |
| `/targets/{identifier}/backup` | `/targets/backup?identifier={identifier}` |
| `/targets/{identifier}/ddl` | `/targets/ddl?identifier={identifier}` |
| `/targets/{identifier}/initialize` | `/targets/initialize?identifier={identifier}` |
| `/targets/{identifier}/table/initialize` | `/targets/table/initialize?identifier={identifier}` |
| `/targets/{identifier}/table/preview` | `/targets/table/preview?identifier={identifier}` |
| `/targets/{identifier}/test` | `/targets/test?identifier={identifier}` |
| `/tasks/{identifier}` | `/tasks/item?identifier={identifier}` |
| `/tasks/{identifier}/archive` | `/tasks/archive?identifier={identifier}` |
| `/tasks/{identifier}/progress` | `/tasks/progress?identifier={identifier}` |
| `/tasks/{identifier}/progress/reset` | `/tasks/progress/reset?identifier={identifier}` |
| `/tasks/{identifier}/publish` | `/tasks/publish?identifier={identifier}` |
| `/tasks/{identifier}/run` | `/tasks/run?identifier={identifier}` |
| `/tasks/{identifier}/schedule` | `/tasks/schedule?identifier={identifier}` |

## 隔离 UI 验收记录
- 浏览器实际交互：来源确认未勾选时给出具体说明；勾选后进入目标步骤，返回可用。
- 人员选择：显式确认、加载下一页、跨页勾选、姓名/ID选择后回填；单人预览空记录反馈不误报成功写入。
- 关闭：未保存编辑提示、继续编辑保留数据、放弃后返回、普通弹窗Esc关闭、焦点回到入口、最大化/还原。
- 统一外观：采集应用、采集向导、集成来源详情、集成向导、OCR详情、网关调用说明已截图核对。
- Web系统设置菜单不再出现；右上角账户菜单进入管理安全，返回模板列表可用；认证接口说明保留。
- Electron隔离fixture：38项通过（包括运行参数保存、输入保护、导航、原启停/退出保护），无真实Runtime或OS设置变更。
- 窄屏限制：浏览器视口覆盖未实际生效，实测仍1280×720，不声称完成640px视觉验收。已有响应式CSS与测试页面保留，待真实窄窗口验收。

## 交付边界
本次为源码整改；没有生成或切换二进制候选，没有发布/上传资产，没有修改用户当前sqlite.db/env/auth。当前运行实例仍为旧冻结程序，需要后续新候选才能体验本轮修改。真实钉钉权限/组织层级/分页、真实外部核心数据库GUI编辑、NX/金蝶业务验收及新候选安装回归不包含在本次隔离通过声明内。

## 最终回归结果（2026-12-03）

| 检查 | 结果 |
| --- | --- |
| Python 后端全量 | 2111 passed / 87 skipped / 1 warning，361.29秒 |
| Web Node 测试 | 464 passed / 0 failed |
| Electron Node 测试 | 52 passed / 0 failed |
| Electron 隔离 UI | 38 passed，errors=[] |
| Web ESLint / Vite 最终构建 | 通过；保留大于500kB的打包体积提示 |
| 改动 Python 源码 Ruff | 通过 |
| Git diff --check | 通过 |

87项跳过不计通过，含需要显式开启的外部数据库测试；具体原因计数保存在 verification-summary.json。
证据目录：`backend/dist/evidence/console-collection-dialog-20261203`。
测试页面已关闭，专用5188静态测试进程已停止；用户8766实例保留（检查时PID 8660）。
本轮没有新构建候选、Git提交、远程发布或真实业务数据写入。
