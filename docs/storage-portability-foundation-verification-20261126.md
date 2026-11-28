# JEV可移植存储合同与迁移预检验收（2026-11-26）

## 本轮目标

在不连接真实MSSQL/MySQL、不改变现有SQLite业务行为的前提下，完成第二阶段的基础安全层：显式记录全部业务表合同，识别SQLite专用语义，提供只读迁移预检，并继续锁闭业务存储切换。

## 已完成

1. 新增 `backend/src/jev_workspace/storage_portability.py`。
2. 建立合同版本1，覆盖14张表：核心库12张、缓存库2张。
3. 合同核对内容包括：
   - SQLite `quick_check`；
   - 预期表、缺失表、未知表；
   - 完整列集及额外列；
   - 主键顺序；
   - 每表行数，仅记录数量，不读取或导出业务字段值。
4. 初次合同审计明确3个隐式顺序阻断表，继续检索全部业务排序后确认实际共4张：
   - `gateway_objects`；
   - `integration_runs`；
   - `kingdee_outbox`；
   - `integration_test_evidence`。
5. 新增桌面控制动作 `data-preflight`，并纳入冻结EXE的CLI允许列表。
6. GUI数据管理页新增“迁移预检”，显示合同版本、14表范围、阻断项数量及关闭状态。
7. 状态接口新增 `portability` 摘要，但 `external_switch_available` 继续为 `false`。

## 安全门

迁移预检当前不会：

- 创建、修改或删除外部数据库对象；
- 自动翻译SQLite SQL；
- 写入目标连接；
- 修改运行引擎；
- 启动服务；
- 打开“切换运行数据库”。

显式顺序键完成后，即使源库14/14表全部通过，仍固定保留以下阻断项：

1. Kingdee、Attendance、Gateway三类业务仓储的MSSQL/MySQL方言尚未实现；
2. 专用空目标schema、权限、排序规则和事务语义尚未实库核验；
3. 实际迁移必须停服并取得独占维护锁；
4. 保存目标连接不等于业务切换；目标仍为SQLite时另有目标引擎阻断。

## 显式顺序键子阶段

已为4张表增加单调递增的 `sequence`：

- 旧SQLite表首次打开时按原 `rowid` 回填，随后建立唯一索引；
- 新写入通过辅助高水位计数器分配；删除当前最大记录后也不会复用旧顺序值；
- 更新 `gateway_objects` 只更新业务载荷，不改变原顺序；
- 同一 `created_at` / `started_at` 的记录改用 `sequence DESC` 稳定排序；
- `KingdeeStore` 内的运行记录写入收敛到统一入口，预览、准备、历史导入和只读任务不再各自维护插入SQL；
- 业务查询不再使用 `rowid` 排序；仅旧SQLite迁移回填保留 `rowid`。

统一数据库导入流程同时增加“仅对新复制的统一布局目标执行当前加法schema升级”。来源文件保持不变；遗留布局仍走原启动迁移路径。该修复用于保证候选在不启动服务前即可通过14表合同预检。

## 基础联调候选

- 版本：`release-20261126-181001`
- 包：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-181001\jev-workspace`
- GUI：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-181001\jev-workspace\GUI\Jev.Launcher.exe`
- VBS：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-181001\jev-workspace\JEV.vbs`
- 源码hash：`d37c144181beddc8f4e8546d287423cdc9ee03b558b4bb419e95c718aa3b9b8d`
- 内容hash：`29da642e4f675bba2cd6cb99f9b9e70de7039616020dfcb9e041d887e7274dfb`
- 状态：未签名development联调候选，未切正式8766。

第一次构建的 `release-20261126-180601` 发现冻结EXE的CLI动作白名单遗漏 `data-preflight`，因此不作为本轮候选。修复CLI白名单并增加解析回归后重新构建181001；不得以180601进行验收或部署。

## 显式顺序键联调候选

- 版本：`release-20261126-183851`
- 包：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-183851\jev-workspace`
- GUI：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-183851\jev-workspace\GUI\Jev.Launcher.exe`
- VBS：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-183851\jev-workspace\JEV.vbs`
- 源码hash：`9c1e3c77d6eb1f654b8d764ac55d73b8e843be31aab7d8ffdefe444d52132b25`
- 内容hash：`36ecfe36c35138e4642e899dc4d18f19d0f4095c0f7653bbe6abeee1d6dbcaca`
- 状态：未签名development联调候选，未切正式8766。

中间候选 `release-20261126-182425` 暴露出构建导入只复制数据库、未执行当前加法schema升级，导致候选预检缺少4个 `sequence` 列。该候选未启动服务、未切换，不作为验收或部署候选。修复统一布局导入升级后生成182904；继续高水位审计发现“MAX+1”在删除最大记录后会复用顺序值，因此182904也被后续候选取代。最终改为持久高水位计数器并重建183851。

## Schema合同与只读方言计划联调候选

- 版本：`release-20261126-190045`
- 包：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-190045\jev-workspace`
- GUI：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-190045\jev-workspace\GUI\Jev.Launcher.exe`
- 源码hash：`693599ce4965afcf7f7db6e81f3c873f7361d57c95b36f4342e5f48bfc4a4fa3`
- 内容hash：`f1c384b15ad0a647b64ddee68bc37ee1291fcb4cc26bc1e28fc76b51a8571a57`
- 状态：未签名development联调候选，未切正式8766，未连接或写入外部数据库。

本子阶段新增 `backend/src/jev_workspace/storage_schema.py`，将既有14表合同扩展为版本2的引擎中立Schema计划：

- 14张表、128列、28个显式二级索引、2个外键；
- 6个生成列，其中2个业务自增主键、4个单调顺序键；
- 明确整数、布尔、浮点、JSON、长文本、日期、时间戳、NULL、默认值、主键、唯一约束、索引和建表顺序；
- MSSQL使用方括号、`IDENTITY(1,1)`、`NVARCHAR(MAX)`、`BIT`及OFFSET/FETCH分页；
- MySQL使用反引号、`NOT NULL AUTO_INCREMENT`、`LONGTEXT`、`TINYINT(1)`及LIMIT/OFFSET分页；
- 两个渲染器各生成35条只读DDL计划，输出稳定合同/DDL摘要，不打开数据库连接；
- JSON/长文本默认值明确交由仓储写入层负责，避免依赖不同MySQL版本的LONGTEXT默认值行为；
- 迁移骨架固定列出停服独占锁、空目标核验、建表、顺序复制、生成值重置、数量/内容指纹、仓储回归、原子切换和回退演练；执行和切换标志始终为false。

只读迁移预检已接入上述Schema计划，但GUI只接收摘要，不返回完整DDL。MSSQL/MySQL冻结EXE预检均核对14/14表，未缺少行数，未发现未知行数，且没有发起外部连接。`repository-adapters`、`target-schema-verification`、`service-stop-required` 三项阻断继续保留。

中间候选 `release-20261126-185257` 已通过基础回归，但在最终验收前继续收紧了MySQL生成列声明顺序并增加精确测试，因此由190045取代，不作为当前源码对应候选。

## 测试与实际验收

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 后端全量 | 691 passed，1 warning | `portability-build-final.txt` |
| 前端 | 213 passed，lint/build通过 | `portability-build-final.txt` |
| GUI控制合同 | 62 cases passed | `portability-build-final.txt` |
| 新专项 | 6项：14表覆盖、未知表拒绝、配置缺失、CLI动作及关闭安全门 | `backend/tests/test_storage_portability.py` |
| GUI编译 | .NET 10，0警告、0错误 | 构建日志 |
| 包完整性 | 源码hash一致；728项SHA全部通过；709个不可变文件进入去重仓 | `portability-package-final.json` |
| 冻结EXE预检 | 14/14表、两库完整性通过；合同可导出，业务迁移和切换为false | `portability-preflight-final.json` |
| GUI实际操作 | 数据管理页显示合同v1/14表；点击迁移预检后显示14/14、阻断项5；切换按钮仍禁用 | `portability-package-final.json` |
| 最终清理 | GUI已退出，服务未启动；8766、8892、8893无监听 | 最终进程/端口核对 |

显式顺序键子阶段追加结果：

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 后端全量 | 695 passed，1 warning | `portability-sequence-build-final.txt` |
| 前端 | 213 passed，lint/build通过 | `portability-sequence-build-final.txt` |
| GUI控制合同 | 62 cases passed；未启动服务 | `portability-sequence-build-final.txt` |
| 专项 | 87 passed；覆盖旧表回填、并列时间排序、更新不改顺序、删除后高水位不回退、无业务rowid排序及统一布局迁移 | `backend/tests/test_storage_portability.py`、`backend/tests/test_data_management.py` |
| 包完整性 | 728项SHA全部通过；709个不可变文件进入去重仓 | `portability-package-sequence-final.json` |
| 冻结EXE预检 | 14/14表合同通过；`explicit-order-keys` 阻断已消失；外部迁移和切换仍为false | `portability-preflight-sequence-final.json` |
| 四表结构 | `sequence` 全部存在，NULL=0，重复=0，高水位计数器存在，`quick_check=ok` | `portability-package-sequence-final.json` |
| GUI实际操作 | 合同v1/14表；预检14/14；SQLite目标下阻断项4；切换按钮禁用 | 实际WPF窗口核对 |
| 最终清理 | GUI已退出，服务未启动；8766、8892、8893无监听 | 最终窗口/端口核对 |

Schema合同与只读方言计划子阶段追加结果：

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 后端全量 | 703 passed，1 warning | `portability-schema-build-v2-final.txt` |
| 前端 | 213 passed，lint/build通过 | `portability-schema-build-v2-final.txt` |
| GUI控制合同 | 62 cases passed；未启动服务 | `portability-schema-build-v2-final.txt` |
| 新专项 | 36 passed；覆盖合同完整性、双方言DDL、稳定digest、默认值归属、危险标识符、缺失/未知行数、关闭安全门及禁止外部连接 | `backend/tests/test_storage_schema.py`、`backend/tests/test_storage_portability.py`、`backend/tests/test_data_management.py` |
| 源码对应 | 当前250项源码hash与候选一致 | `portability-schema-source-current-v2.json` |
| 包完整性 | 728/728项SHA通过；709个不可变文件进入去重仓 | `portability-schema-package-v2-final.json` |
| 冻结EXE预检 | MSSQL/MySQL均14/14表；Schema合同v2；执行、外部写入和切换均为false | `portability-schema-preflight-v2-final.json` |
| GUI实际操作 | 最终候选显示SQLite未切换、合同v1/14表；预检14/14、阻断项4；切换按钮禁用 | `portability-schema-gui-v2-final.json` |
| 最终清理 | GUI已退出，服务未启动；8766、8879、8892、8893无监听 | `portability-schema-cleanup-v2-final.json` |

证据目录：`E:\jev狗头军师\Jev-workspace\artifacts\launcher-data-20261126`。

## 下一目标

下一子阶段按以下顺序推进，不能并行打开切换按钮：

1. 建立仓储DML方言接口，覆盖占位符、分页、幂等插入、更新冲突、事务、生成键和批量复制；禁止字符串级SQL替换。
2. 先为SQLite仓储接入同一接口并完成行为等价回归，确保现有运行库不回退。
3. 按Kingdee、Attendance、Gateway拆分实现MSSQL/MySQL仓储适配，并使用不联网的模拟连接验证SQL、参数和事务序列。
4. 增加逐表内容指纹、生成值重置、失败回滚和不允许模块级隐式回退SQLite的自动化门禁。
5. 获得专用空MSSQL/MySQL测试库授权后，才执行真实DDL、复制、指纹核对、并发/事务、切换与回退演练。

## 当前边界

稳定交付基线仍为上一阶段 `release-20261126-143810`；`190045` 是当前源码对应的Schema合同/只读方言计划联调候选。DDL生成、冻结EXE预检和GUI关闭门禁均不等于实库可执行验收。正式8766、真实业务库迁移、外部原生备份与真实NX/金蝶/考勤业务验收均未完成。
