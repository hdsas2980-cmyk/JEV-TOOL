# JEV工作台 Web 交付核验报告（2026-11-04）

## 2026-11-04 17:33 发布包交互式服务管控与依赖核验

- 新候选包：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261104-172925\jev-workspace`。当前运行目录仍为 `E:\jev狗头军师\Jev-workspace\backend\dist\release-20261104-123509\jev-workspace`，已原位更新并保留原env与数据库，目录时间戳不是代码版本标识。
- 包内新增 `JEV-Service.cmd` / `JEV-Service.ps1` 交互菜单，以及 `启动服务.cmd`、`停止服务.cmd`、`重启服务.cmd`、`查看状态.cmd` 四个直接入口。菜单支持打开网页、编辑配置和查看日志；关闭菜单不停止服务，后台服务不弹出额外窗口，不依赖现场Python。
- 采用部署目录、PID、进程创建时间、实际EXE路径核验实例；同账户本机Windows命名事件请求Uvicorn优雅退出，没有远程HTTP停止接口，不按进程名批量强杀。停止超时继续等待，不启动第二个实例；管理操作另有跨进程锁。
- 已实测启动、重复启动保持同一进程、重启更换进程、停止退出、重复停止、重新启动、交互菜单查询与退出；每一步只有零个或一个服务进程。当前最终进程为 22604，监听0.0.0.0:8766并已就绪。
- 已修复便携EXE在中文Windows下忽略编码环境变量导致的管控输出乱码；实际PowerShell菜单、命令行JSON和日志显式使用UTF-8。
- 已覆盖误编辑env运行参数时的保护：状态/停止不被错误端口配置锁死；重启参数无效时在停止原进程之前拒绝。
- 七十一项后端回归全部通过；新增管控边界覆盖真实Windows事件、PID身份、过期状态、未纳管旧实例、端口占用、并发管理、等待停止与中文输出。第三方测试客户端仍有弃用提示，不影响断言。
- 已检查实际Python归档和运行依赖文件，未发现Tkinter、CustomTkinter、PyQt/PySide、托盘组件或旧桌面入口。`_internal` 约235MiB，为Python运行时、OCR/图像处理、数据库驱动等后端依赖，不应作为GUI残留删除。包内 `RUNTIME-CONTENTS.json` 提供逐项依赖体积与GUI残留检查结果。
- 现有八个任务仍可读取，管理员env口令真实登录成功；业务SQLite和考勤SQLite全部原有持久化数据行逐表不变，完整性检查通过。本轮没有操作NX客户端或触发金蝶写入。
- 详细证据：`E:\jev狗头军师\Jev-workspace\artifacts\service-control-verification-20261104.json`；回滚点：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261104-123509\jev-workspace\.rollback\service-control-20261104-172058`。
- 边界：提供的是便携包进程管理，不等于已安装Windows系统服务、开机自启或崩溃自动拉起；这些尚未配置，不能标为达标。本轮不更改NX业务闭环与其他生产验收结论。

## 2026-11-04 17:00 管理员明文env口令更新

- 管理员口令改为由运行目录 `jev.env` 的 `JEV_ADMIN_PASSWORD` 明文维护，非空时优先于旧哈希；首次未配置时只生成一次并写回env，不创建初始口令TXT。
- 修改口令只需编辑env并重启唯一服务，不需要清理TXT、计算哈希或修改数据库。旧初始口令核验一致时自动迁移；过期TXT不得覆盖已更换的口令；仅有哈希的旧环境保持原登录，直到维护人员填写新明文配置。
- 新增二十项口令回归，连同既有回归共四十四项全部通过；静态检查通过。第三方测试客户端仍有弃用提示，不影响本次断言。
- 新候选包：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261104-165804\jev-workspace`，通用包不包含填写后的真实管理员口令或接口密钥。
- 已在原运行目录 `E:\jev狗头军师\Jev-workspace\backend\dist\release-20261104-123509\jev-workspace` 原位更新程序，优雅停止旧进程后才启动新进程；当前唯一服务进程为30852，监听0.0.0.0:8766。旧目录名称是原部署位置，不代表仍运行旧认证代码。
- 当前口令已自动迁移到该目录env，真实HTTP登录成功，原密码不变；八个任务保留。逐表核对业务SQLite和考勤SQLite，全部原有持久化数据行未改变；SQLite完整性检查通过。
- 已验证管理员口令不出现在管理设置API、状态API、静态下载和服务日志中。env文件与旧初始TXT的HTTP下载均被拒绝。
- 回滚点位于当前运行目录 `.rollback\admin-password-env-20261104-170032`，包含旧程序、配置、README、基础库和一致性数据库备份；含秘密的备份仅保留本机运行目录，不放入公开测试产物。
- 不含秘密的核验记录：`E:\jev狗头军师\Jev-workspace\artifacts\admin-password-env-verification-20261104.json`。
- 本轮仅更新管理员认证与维护方式，未操作NX客户端、未触发金蝶写入，不更改其他生产验收结论。

## 2026-11-04 11:30 后续核验

### NX 外部接口/表间公式

- 已在 YP 库核对 ApiID=109、方法 115/116、四组表间公式及返回字段映射。
- 已修正提交金蝶公式 RuleID=1044、1046、1048、1050 的动态字段引用：从 `[表].字段` 改为安装目录源码实际解析格式 `[表].[字段]`。
- 已核对返回值映射：`{status}` 仅写入对应 IO 模板的 `kdStatus`，令牌仅写入隐藏辅助字段 `accesstoken`；没有把完整 JSON 写入 `kdStatus`，也没有新增 `kd_status`。
- 已创建数据库回滚点并通过备份校验：`artifacts/YP-before-formula-ref-repair-20261104-111500.bak`。
- 按“先单模板验证”的策略，曾短暂启用其他出库 RTID=106 的 RuleID=1043（保存前获取令牌）和 RuleID=1044（保存后台提交金蝶）验证数据库配置；由于对应 JEV 任务仍停用且预览被待确认门禁阻断，已立即安全回滚为停用，避免现场保存误触发失败投递。采购退货、采购入库、生产退料继续保持停用。
- 已在 YP 新建未使用历史数据的测试单据 `RecordID=900000002`、`toNo=JEVOUT2026110402`，状态为 `ReportStatus=1`、`dStatus` 为空、`kdStatus` 为空，供自动触发验证；回滚记录在 `artifacts/source-new-other-out-20261104-02.json`；公式安全回滚记录在 `artifacts/nx-formula-safety-revert-20261104.json`。

### 本机联调连接状态

- 仅在当前本机运行目录保存了来源库和目标账套的连接密码，发布包本体仍不携带密码；接口返回只显示 `password_saved`，本报告不记录密码。
- 来源库连接和数据库发现已成功，发现到 7 个可访问数据库；目标账套真实登录测试成功，目标组织目录返回 `hf-yp`、组织编码 `100`。该测试不写入金蝶业务单据。
- 四个 `yp-review-20261031-*` 任务仍保持停用。只读核验显示它们分别还存在 9、8、7 项未完成确认，生产状态不能通过“已保存连接”直接推断为可投递。
- RTID=106 新单据预览已实际读取到来源，但被任务自身的待确认门禁拒绝，未生成金蝶请求、未写入投递历史；这证明当前阻断来自任务发布门禁，不是来源库连接失败。

### 当前阻断和边界

- 按 NxCells 安装目录源码，`RunBeforeSave`/`RunSaveBackground` 是 NX 保存生命周期内执行的规则；直接 SQL 插入只验证了数据可写，**不会凭空产生 NX 保存事件**。本次观察到新单据仍无令牌、`kdStatus` 为空，不能误报为自动触发成功。
- 当前工作台候选包中的四个 `yp-review-20261031-*` 任务仍是停用状态，且任务配置保留待确认项；因此即使公式事件发生，也不能在未完成任务发布门禁前宣称生产投递闭环。
- 生产交付仍需先完成 RTID=106 的一次真实 NX 保存事件验证：确认固定 URL 收到请求、任务版本匹配、金蝶 Save→Submit 成功，并由 NX 将 `status` 回填到 `IO.kdStatus`；随后才逐个放开 RTID=160、181、223。

### Web 工作台核验

- 当前端口 8766 只有一个 JEV 工作台进程，服务状态为就绪；没有重复启动窗口或重复服务。
- 正式前端五个 JavaScript 文件静态检查通过，正式目录扫描未发现演示数据、mock 或 fixture 标记；候选包内前端文件与源码哈希一致。
- 通过真实登录后核验 OCR 状态、考勤总览/人员/记录、集成任务、来源、目标和目录接口；未改造为 mock，空数据和服务状态按真实返回展示。
- 后端隔离回归的 24 项业务断言全部通过；仅保留第三方 Starlette/httpx 兼容性提示，不影响业务断言。

## 当前候选发布物

```text
E:\jev狗头军师\Jev-workspace\backend\dist\release-20261104-094838\jev-workspace
```

这是**正式联调候选包**，不是已经完成生产验收的最终包。包内运行时依赖位于 `_internal`；前端、`sqlite.db`、`jev.env` 与程序同级维护。候选包使用经过清理的任务快照：保留八个既有任务配置，所有既有任务仍为停用/待确认状态；未携带本轮 E2E 测试任务及其投递历史。

## 本轮已完成

### 前端与真实契约

- 正式前端已停止使用原型端口；正式服务唯一监听 `8766`。
- `modulebar` 是顶部唯一边界；移除 `topbar`、残留工作区标题层，采用密集型布局。
- 系统设置排第一，固定模块为 OCR 识别、考勤服务、集成服务、打印服务。
- 正式路径未写入 mock、fixture 或演示任务。
- OCR 使用 `multipart/form-data` 的真实接口：上传图片、选择正反面、敏感信息显示由服务端响应控制；图片和识别结果不持久化。
- 考勤使用真实人员/记录查询、日期筛选、人员/记录同步和任务轮询；只有收到完成或失败终态才提示最终结果。
- 集成任务、来源目录、目标账套发现、目标组织、任务配置编辑、校验、预览和连接维护均使用真实 API。
- 前端脚本静态检查全部通过；后端隔离回归全部通过，共 24 项。存在一条第三方 Starlette/httpx 兼容性提示，不影响业务断言。
- OCR 页面只保留服务状态与本次识别，不再伪装成“识别记录”；因为识别结果不持久化，前端不会提供不存在的历史查询。
- 考勤采集按钮在 `queued/running` 阶段锁定，轮询异常统一按 `error_message` 展示，只有 `completed/failed` 才提示终态，避免重复提交和错误字段丢失。
- 候选包构建脚本现会清理旧的管理员凭据哈希、长期接口密钥和首次登录残留文件；首次启动由部署目录生成本机首次登录文件，避免“包内有哈希但没有密码”的不可登录包。

### 新建其他出库样本

没有使用历史归档单据作为成功依据。本轮直接在本机 YP 库创建新的测试样本：

```text
IO.RecordID = 900000001
IO.toNo     = JEVOUT2026110401
IO.RTID     = 106
IO.ReportStatus = 1
IO.dStatus  = 空
IO.kdStatus = 空
IO.wcID     = BM000002
IOD.mID     = 0002
IOD.oQty    = 1
IOD.whID    = 01
```

样本回滚信息：

```text
E:\jev狗头军师\Jev-workspace\artifacts\source-new-other-out-20261104.json
```

### 真实来源读取和预览

独立测试任务：

```text
web-e2e-other-out-20261104
```

固定目标路径：

```text
STK_MisDelivery / QTCKD01_SYS
```

预览结果为有效单据，实际生成的关键目标数据如下：

```text
FMaterialId = 0002
FUnitID     = Pcs
FQty        = 1
FStockId    = 01
FDeptId     = BM000002
FStockOrgId = 100
FStockDirect= OUT
```

预览证据：

```text
E:\jev狗头军师\Jev-workspace\artifacts\preview-other-out-20261104-record-id.json
```

### 真实金蝶 Save→Submit

已通过固定地址触发，不再把动态任务 ID 拼进 URL：

```text
POST /v1/nx/integration/external-executions
```

任务 ID、业务单号和幂等键作为 JSON Body 字段传入。真实结果：

```text
Save：成功
Submit：成功
金蝶 FID：235422
金蝶单号：JEVOUT2026110401
金蝶单据状态：B（已提交）
JEV 命令：kdx-e7e3a29c1f684678accb844d22d7acae
```

金蝶只读回查再次确认了：单据对象、单号、组织、部门、物料、单位、仓库和数量均已落入目标。

证据：

```text
E:\jev狗头军师\Jev-workspace\artifacts\execute-other-out-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\command-other-out-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\kingdee-view-other-out-20261104.json
```

### 幂等和安全门禁

- 使用相同幂等键再次触发：返回原命令，没有重复建单。
- 使用不同幂等键再次触发同一来源单据：返回同一已存在命令，没有重复建单。
- 任务锁定为 `business_no` 时，同时传入 `record_id`：被拒绝。
- 临时将测试样本的 `kdStatus` 设为非空：被拒绝。
- 临时将 `dStatus` 设为“归档”：被拒绝。
- 临时将 `ReportStatus` 设为 `0`：被拒绝。
- 测试结束后已恢复样本：`ReportStatus=1`、`dStatus` 为空、`kdStatus` 为空。

门禁证据：

```text
E:\jev狗头军师\Jev-workspace\artifacts\idempotency-other-out-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\guards-other-out-20261104.json
```

## 明确未达到生产交付的项目

1. **NX 自动写回 `kdStatus` 尚未闭环。** 本次 JEV 返回：`status=submitted`、`nx_writeback_persisted=false`，来源库查询仍为 `kdStatus` 为空。这不是失败，而是准确证明 NX 外部接口/表间公式尚未完成结果回填。不能将 JEV 返回状态误报为 NX 已持久化。
2. **NX 保存/审核事件尚未由现场确认绑定。** 仍需在 NX 中按安装目录源码规则创建外部接口模板和表间公式绑定，由 NX 保存/审核事件触发固定 JEV 地址，再把 `responseJson.status` 映射写入 `IO.kdStatus`。
3. 采购订单、采购入库、采购退货、生产退料尚未分别使用新的 NX 单据完成 Save→Submit 回归；当前八个正式任务仍保留待确认项且全部停用。
4. 本轮只验证了 RTID=106 其他出库，不代表 RTID=223 生产退料已经完成业务验收。
5. 盘点、调拨按照用户决定继续挂起，不应重新启用。
6. OCR 现场身份证正反面样本、考勤现场钉钉凭据和 NX 投递尚未完成业务验收。
7. Windows 守护、HTTPS/反向代理、防火墙白名单、备份恢复和回滚演练仍未完成。
8. PyInstaller 仍提示隐藏模块 `tzdata` 未找到，需要在正式安装前评估是否补入打包依赖。

## 最新候选包核验（2026-11-04 09:48）

```text
E:/jev狗头军师/Jev-workspace/backend/dist/release-20261104-094838/jev-workspace
```

该包已重新编译，包含最新正式前端和配置初始化修复。首次启动实测成功生成管理员首次登录文件，登录后以下真实路由联调通过：工作台状态、OCR状态、考勤总览、人员缓存、考勤记录和集成任务；OCR 使用真实 multipart 请求返回 `RecognitionResponse`，考勤同步在未配置现场凭据时进入 `failed` 终态并返回明确 `error_message`。当前正在运行的唯一服务进程使用该包，端口 `8766` 仅有一个监听进程。

## 候选包核验

候选包内 `sqlite.db` 的 SHA-256：

```text
CDF9120D50ABD107CF1F08658A22A20779B9C7189F32FFA619396905CD1CEE77
```

包内任务快照核验：

```text
任务配置数量：8
启用任务数量：0
待确认任务：8
金蝶投递历史：0
```

包内 `DELIVERY-STATE.json` 已明确标记：供应商和其他出库的真实 Save→Submit 已验证，但 NX `kdStatus` 写回尚未验证；因此状态仍为联调候选，不是生产最终验收。

## 回滚依据

- 本轮新建来源样本可按 `source-new-other-out-20261104.json` 中的回滚 SQL 删除；不删除历史数据。
- 真实测试任务和测试投递历史保留在本机联调运行库，未进入候选生产包。
- 候选包为独立时间戳目录，不覆盖旧候选包或 GUI 包。
- 回滚时只停止唯一 Web 服务，保留当前 `jev.env` 与 SQLite 备份，再切换到上一候选目录；禁止直接删除现场数据。

## 2026-11-04 13:45 三类新单据真实链路核验

本轮没有使用历史单据，直接在 YP 库创建三张全新来源单据，并使用固定地址 `/v1/nx/integration/external-executions`，将任务标识和业务单号放在 JSON Body 中。三项任务均按自身锁定的 `business_no` 定位，不使用模糊的 RecordID 替代。

### 采购退货

- 来源：`RecordID=900000101`，业务单号 `JEVRET2026110401`。
- 目标对象：`PUR_MRB`，采购退货。
- 目标结果：Save 成功、Submit 成功，金蝶 FID `100038`，目标单号与来源业务单号一致。
- 只读回查：组织 `100`、供应商 `GYS00001`、存货 `0002`、单位 `Pcs`、货主/保管组织 `100`，目标单据状态为 `B`。
- NX 写回：尚未持久化，`responseJson.status` 已返回 `submitted`，等待 NX 外部接口/表间公式将 `status` 映射至 `kdStatus`。

### 采购入库

- 来源：`RecordID=900000102`，业务单号 `JEVIN2026110401`。
- 目标对象：`STK_InStock`，采购入库。
- 目标结果：Save 成功、Submit 成功，金蝶 FID `275115`，目标单号与来源业务单号一致。
- 只读回查：组织 `100`、供应商 `GYS00001`、存货 `0002`、单位 `Pcs`、数量 `1`、仓库 `01`、货主组织 `100`，目标单据状态为 `B`。
- NX 写回：尚未持久化，不能把 JEV 返回成功误报为 NX 已更新 `kdStatus`。

### 生产退料

- 来源：`RecordID=900000103`，业务单号 `JEVPRDRET2026110401`。
- 目标对象：`STK_Miscellaneous`，其他入库；没有走简单生产。
- 目标结果：Save 成功、Submit 成功，金蝶 FID `100016`，目标单号与来源业务单号一致。
- 只读回查：组织 `100`、部门 `BM000002`、存货 `0002`、单位 `Pcs`、数量 `1`、仓库 `01`、货主/保管组织 `100`，目标单据状态为 `B`。
- NX 写回：尚未持久化，仍需 NX 侧按已核验源码规则完成返回值填充。

三项任务在测试结束后均已恢复为停用，并保留 `target_save_submit=verified`、`nx_writeback=not_verified` 和待确认项。证据文件：

```text
E:\jev狗头军师\Jev-workspace\artifacts\integration-three-task-regression-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\yp-review-20261031-purchase_return-business-no-save-submit-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\yp-review-20261031-purchase_return-kingdee-readback-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\yp-review-20261031-purchase_in_stock-business-no-save-submit-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\yp-review-20261031-purchase_in_stock-kingdee-readback-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\yp-review-20261031-production_return-business-no-save-submit-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\yp-review-20261031-production_return-kingdee-readback-20261104.json
```



## 2026-11-04 14:15 NX 公式版本同步

三类新任务受控测试后，JEV 任务版本分别变为采购退货 17、采购入库 16、生产退料 17；RTID=106 其他出库当前版本为 12。为避免后续 NX 公式携带旧版本导致并发版本拒绝，已在 YP 库刷新提交公式的 `expected_task_version`：

```text
RuleID 1044 → 12
RuleID 1046 → 17
RuleID 1048 → 16
RuleID 1050 → 17
```

四条规则仍保持停用，没有产生新的金蝶写入。数据库回滚点：

```text
E:\jev狗头军师\Jev-workspace\artifacts\YP-before-nx-version-refresh-20261104-140000.bak
E:\jev狗头军师\Jev-workspace\artifacts\nx-formula-version-refresh-20261104.json
```

完整配置说明：

```text
E:\jev狗头军师\Jev-workspace\docs\nx-external-interface-writeback-config-20261104.md
```

## 2026-11-04 15:08 前端真实契约与候选包复核

- 正式前端 `src/api.js`、`src/main.js`、`src/auth-dialog.js`、`src/task-editor.js`、`src/connection-editor.js` 均通过 Node 语法检查，Vite 正式构建通过。
- OCR 使用 `POST /v1/ocr/recognitions` 的 `multipart/form-data`，字段为 `image`、`requested_side`、`reveal_sensitive`；前端不持久化图片或识别结果。
- 考勤使用真实人员/记录查询、日期筛选、人员同步、记录同步和任务终态轮询；未发现 mock、fixture 或演示业务数据。
- 当前 `8766` 端口只有 PID 1428 一个工作台进程；运行包为 `release-20261104-123509`。最新候选包 `release-20261104-142744` 已完成构建和脱敏核验，但为遵守单进程约束未同时启动。
- 候选包 `sqlite.db` 完整性检查通过，连接密码为空，投递历史和运行历史均为空，前端文件与正式源码哈希一致。
- 本轮证据：`E:\jev狗头军师\Jev-workspace\artifacts\frontend-ocr-attendance-verification-20261104.json`。
- 生产门禁没有改变：JEV 到金蝶 Save → Submit 已验证；NX 保存事件触发和 `status → kdStatus` 持久化仍未验证，因此当前不能标记最终生产交付完成。

## 2026-11-04 15:12 YP/NX 只读现场审计

- 使用 `E:\jev狗头军师\jev-idcard\scripts\audit_nx_trigger_readiness.py` 对本机 YP 库和 hf-yp 目标目录执行只读审计；脚本没有调用 NX 客户端、没有保存来源单据、没有写入金蝶。
- 现场绑定确认：来源为 `127.0.0.1:14333/YP`，目标账套为 `hf-yp`，组织编码为 `100`。
- `dbo.IO` 的 `RecordID` 为非空 `bigint`，`toNo` 为非空 `nvarchar`，`dStatus` 与 `kdStatus` 均为可空 `nvarchar`；当前 `kdStatus` 仍全部为空，符合“JEV 不直接写 NX、等待 NX 回写”的边界。
- 只读审计结果为 `observed_not_released`，不是生产通过。证据：`E:\jev狗头军师\Jev-workspace\artifacts\nx-live-readiness-20261104\live-readiness.json`。
- 审计确认当前不能用历史数据替代 NX 保存事件；最终门禁仍必须由 NX 新建单据保存后，检查 JEV 接收、金蝶 Save → Submit 和 `kdStatus` 回写。

## 2026-11-04 15:25 NxCells 安装资料只读核验

- 只读核对了 `E:\NxCells\7.0\NxCellsWebV2文件更新包7.1.2.5.2.zip` 以及本机 `NxCellsClient.exe`、`NxCellsDesigner.exe`、`NxCellsServer.exe`，未启动或操作 NX 客户端。
- Web 端保存流程证据显示：`RunBeforeSave` 动作先执行，随后调用 `saveReport`，保存后再执行 `RunAfterSave`；同时存在 `JUCmdJsonBuild`、`JUCmdJsonParse`、公式列表执行和 `ReportStatus` 字段选择逻辑。
- 因此直接 SQL 写入只能验证数据结构，不能替代 NX 保存事件；`kdStatus` 回写仍必须通过真实保存生命周期验证。
- 证据：`E:\jev狗头军师\Jev-workspace\artifacts\nxcells-source-trigger-evidence-20261104.json`。

## 2026-11-04 16:08 旧 OCR 外部接口最小修复

只读审计发现 YP 中旧的 `身份证OCR` 外部接口（ApiID=107）仍保留两项旧配置：

- 服务地址仍为 `http://192.168.2.100:8765`；
- 令牌请求头仍为 `X-JEV-IDCARD-API-KEY`。

当前 JEV 后端实际校验的是 `JEV-API-KEY`，服务地址为 `http://192.168.130.2:8766`。已先创建完整数据库回滚点，再将 ApiID=107 的地址和令牌请求头更新为当前 JEV 规范。没有修改业务单据、没有写入 `kdStatus`、没有启用金蝶提交公式。

回滚点：

```text
E:\jev狗头军师\Jev-workspace\artifacts\YP-before-ocr-interface-refresh-20261104-1555.bak
```

变更记录：

```text
E:\jev狗头军师\Jev-workspace\artifacts\nx-ocr-interface-refresh-20261104.json
```

接口复核：

```text
E:\jev狗头军师\Jev-workspace\artifacts\nx-external-interface-audit-after-refresh-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\nx-jev-integration-interface-audit-20261104.json
E:\jev狗头军师\Jev-workspace\artifacts\nx-api-contract-smoke-20261104.json
```

令牌接口实际返回成功；使用短期令牌调用旧 NX OCR 路径时，畸形图片被正确拒绝，说明地址、请求头和鉴权链路已到达当前 JEV 服务，且没有产生业务写入。


## 2026-11-04 16:20 kdStatus 模板字段只读复核

已使用 `inspect_nx_after_save_webapi.py` 对 YP 的 NxCells 模板元数据进行只读复核，确认以下四个当前金蝶业务模板均存在 `kdStatus` 字段：

| 模板 | 字段 | 可空 | 长度 |
|---:|---|---|---:|
| RTID=106 其他出库 | `IO.kdStatus` | 否 | 128 |
| RTID=160 采购退货 | `IO.kdStatus` | 否 | 128 |
| RTID=181 采购入库 | `IO.kdStatus` | 否 | 128 |
| RTID=223 生产退料 | `IO.kdStatus` | 否 | 128 |

同时确认当前模板元数据审计没有写入业务数据；现有 `JUCmdInvokeWebApi` 步骤属于既有人员 OCR 模板，不等同于 JEV 金蝶提交规则。JEV 金蝶提交仍由 ApiID=109 和 `JU_SelectRule` 1043—1050 负责，八条规则继续保持停用。

证据：

```text
E:\jev狗头军师\Jev-workspace\artifacts\nx-after-save-webapi-audit-20261104.json
```

## 2026-11-04 16:27 JEV 规则 Body 只读复核

已核对 ApiID=109 对应的 8 条 `JU_SelectRule`：

- 获取令牌规则：`RunBeforeSave=1`、`RunSaveBackground=0`；
- 金蝶提交规则：`RunBeforeSave=0`、`RunSaveBackground=1`；
- 4 个模板均使用 `toNo` 作为 `request_id`、`idempotency_key` 和 `business_no`；
- 4 个模板均传入对应任务版本和 `accesstoken`；
- 8 条规则 `ISActive=0`，当前没有自动投递；
- 规则审计过程为只读，没有写入来源库或目标库。

证据文件已对长期 Key 做脱敏处理：

```text
E:\jev狗头军师\Jev-workspace\artifacts\nx-jev-rule-body-audit-20261104.json
```
