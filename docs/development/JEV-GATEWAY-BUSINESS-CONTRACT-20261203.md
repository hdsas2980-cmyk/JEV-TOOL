# JEV统一网关业务契约（2026-12-03）

状态：六阶段S4源码增量，当前源码与隔离外库回归通过；不是已发布版本，也不是S4整体闭合。主依据为JEV-UNIFIED-ARCHITECTURE-20261202.md。

## 1. 共享基础能力，保留业务差异

- 统一公共路径为 `/g/modules/...`；现有 `/g/<SQL接口路径>` 继续服务SQL接口。
- 业务路由静态登记在Python中；注册原处理函数、依赖和已有响应合同，不通过本机HTTP调用自己，不允许配置任意Python函数或远程代理URL。
- 网关负责JWT入口、直连IP策略、速率限制、请求大小/并发边界、HTTP审计；模块负责发布版本、数据权限、识别、裁剪、金蝶命令与未知状态处理。
- 不将金蝶命令投递改成采集幂等回执，不将OCR图片强套512KB SQL请求限制，不将二进制图片包成JSON结果。
- Web管理、主机恢复和内部计划仍不依赖网关。此次不更改生产JEV_GATEWAY_ENABLED参数；使用新公共入口前必须显式启用网关。

## 2. 统一目录

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| POST | /g/modules/collection/run | 触发已发布采集版本 |
| GET | /g/modules/collection/status?run_id={run_id} | 查询持久运行回执 |
| GET | /g/modules/ocr/status | 查询OCR引擎状态 |
| GET | /g/modules/ocr/templates | 获取可用模板ID |
| POST | /g/modules/ocr/recognitions | 按模板识别图片 |
| POST | /g/modules/ocr/images/normalize | 规范裁剪，JSON/Base64或image/jpeg |
| POST | /g/modules/ocr/id-cards/recognitions | 保留NX身份证识别的image/id_card_side合同 |
| POST | /g/modules/integration/executions | 以task_id和record_id触发原集成业务 |
| GET | /g/modules/integration/commands | 查询原命令、来源记录历史或目标状态 |
| GET | /g/modules/integration/runs/{run_id} | 只读已保存集成运行摘要 |

统一目录来自gateway/actions.py与business.py，不在Web建立第二套接口配置。网关列表显示实际模块权限，提供“调用说明”和Markdown下载；采集API页仅过滤展示采集项。原集成/OCR详细接口说明已指向新路径。

## 3. 身份与准入

1. `/v1/auth/login`仍使用用户名/密码签发原长度JWT；Authorization: Bearer <access_token>。
2. 公共路由不借用浏览器cookie，不接受Query token、API-Key、重复Authorization。有效SQL网关账户不能升级为OCR或集成管理员。
3. 集成/OCR沿用管理员权限。采集沿用管理员/采集账户及任务、来源、目标授权；非管理员不能通过统一目录看到其他业务调用入口。
4. 同源浏览器校验、直连IP策略继续有效，不信任X-Forwarded-For作为放行依据。网关关闭时新公共入口返回503。
5. 业务动作使用同一用户名速率桶：每分钟60次、突发10次；SQL应用原有速率策略不被改写。
6. 老SQL接口若占用新模块路径，返回409并可在网关目录看到冲突；不静默覆盖原配置，也不执行任何业务。

## 4. 模块合同

### 集成

执行推荐JSON：`{"task_id":"published-task","record_id":"source-record"}`。兼容Query传入，但不能混合，拒绝重复字段与ignore_lock等附加参数。

返回保留原flat字段和responseJson。200表示命令处理完成，202为受理/待完成，409包括失败、未知或人工复核；delivery_status仍不是实时金蝶审核状态。

查询四选一：command_id；task_id+record_id；task_id+target_id；task_id+target_number。未知状态必须查原命令、核对金蝶，不因HTTP超时、客户端断开或重试编号变化而自动重投。

### OCR

- 状态/模板列表不开放样本校正、模板新增或重置；管理操作仍在管理接口。
- 模板识别沿用image、template_id、requested_side、reveal_sensitive、return_image、print_mode、corners。
- 规范裁剪沿用image、template_id、corners、print_mode、output_type；binary仍直接返回image/jpeg，不运行OCR。
- 身份证专用接口仍只接受image和id_card_side，不能混用requested_side。
- 支持multipart文件和URL编码的纯Base64；不接受图片URL、压缩请求体或JSON图片。
- 网关外层上限取模块现有常量；解码后原图仍为12MB上限，实际文件校验和临时文件清理由原处理函数负责。SQL接口512KB上限保持不变。

### 采集

沿用JEV-GATEWAY-COLLECTION-CONTRACT-20261203.md：发布版本、请求编号、持久回执及资源权限不变。采集异步作业使用自己的调度/并发语义，不能等同于同步OCR/集成HTTP请求。

## 5. 并发、取消、停服与审计

- 同步业务请求和SQL共用4个网关执行名额；业务名额在缓冲图片之前取得，避免不受限并发上传占用内存。
- 未完成请求体的客户端取消会停止该读取；业务处理一旦开始，客户端取消不会提前释放名额、取消业务或触发重试。
- 已开始的异步处理持有强引用并在实际结束时释放名额。服务关闭先关闭新请求准入，等待已接纳业务完成，然后关闭核心库；不以HTTP等待结束假装业务结束。
- 同步业务不套SQL等待超时；连接/目标操作超时由原模块处理，未知状态由原模块持久化并提供核对。
- 网关日志保存路径、身份、状态、耗时和X-JEV-Trace，不保存JSON业务参数、原图或口令。响应禁止缓存。
- 首页按实际OCR、集成执行、采集归类公共调用，网关HTTP日志仍覆盖所有公共请求；不将新业务路径全计成SQL调用。

## 6. 兼容地址与管理平面（2026-12-03后续收敛）

旧外部地址保留为**直接复用原业务处理函数的网关别名**，不是HTTP转发、307跳转或第二套实现：

| 旧外部地址 | 推荐网关地址 |
| --- | --- |
| `/v1/nx/integration/external-executions` | `/g/modules/integration/executions` |
| `/v1/nx/integration/commands` | `/g/modules/integration/commands` |
| `/v1/integrations/runs/{run_id}` | `/g/modules/integration/runs/{run_id}` |
| `/v1/nx/id-cards/recognitions` | `/g/modules/ocr/id-cards/recognitions` |
| `/v1/ocr/status` | `/g/modules/ocr/status` |
| `/v1/ocr/templates` GET | `/g/modules/ocr/templates` |
| `/v1/ocr/recognitions` | `/g/modules/ocr/recognitions` |
| `/v1/ocr/images/normalize` | `/g/modules/ocr/images/normalize` |

- 所有上述别名必须经过与新URL相同的管理员Bearer鉴权、直连IP策略、同用户名限流桶、请求检查、执行名额、日志及停服等待。轮换旧/新地址不能获得第二个限流额度。
- 关闭网关时新旧外部地址均503。网关导入/注册失败时旧地址也失败关闭，不能退回未经网关准入的旧router。不会自动开启用户数据库里已关闭的网关配置；已保存的模块数据库设置优先于启动种子值，重启生效。
- 旧地址在OpenAPI标记deprecated；响应增加`X-JEV-Deprecated: true`、`X-JEV-Replacement`、`Link rel="successor-version"`。不承诺尚未决定的删除日期、不改变成功业务Body，旧客户端无需立即改URL，但必须启用网关并满足网关策略。
- 日志记录规范动作路径；运行ID等动态路径采用模板记录，不写入原业务标识。新旧请求都返回X-JEV-Trace。目录及调用说明显示旧地址与策略变化。
- 新增集成运行记录查询，沿用原只读合同及404，不触发采集/投递。目前目录总数10项（采集2、OCR5、集成3）。

### Web管理边界

OCR管理统一使用`/v1/workspace/ocr/...`，同步迁移Web内部请求与管理文档；外部业务示例使用`/g/modules/...`。管理接口保留原管理员身份、同源检查和Cookie写操作CSRF，不依赖网关开关、限流或IP配置。

这里的“内部”是**管理权限平面**，不是靠Origin、IP、User-Agent或额外客户端头猜测调用者来源。合法管理员依旧可以直接使用管理API（例如模板校正或管理界面的识别测试），这是管理权限而非公共接口旁路。不能宣称管理员无法访问管理业务；若将来要网络隔离管理面，须另立管理监听/网络访问方案，不能伪装为已完成。

健康、登录、桌面恢复、内部调度、管理测试不通过公网网关。GUI/Web不能混用旧前端资源与新后端：候选必须同时打包两者。

### 尚未闭合

本轮闭合已盘点旧外部调用的准入收敛；不等同六阶段完成。采集持久回执的可视维护/留存、全部契约最终核对、最新完整候选、真实业务及安装生命周期验收仍保留。浏览器下载动作未计为已验收。

## 7. 验证口径

- ASGI测试使用真实路由、鉴权、数据库审计和请求解析；金蝶触发与OCR识别使用合成业务函数，不能证明真机金蝶或OCR质量。
- 规范裁剪用实际图像处理，核对新旧路径输出二进制一致；输入含合法JPEG加填充并超过512KB，证实不是只测试小文件。
- 检查未知状态409、查询原命令、非法角色、Cookie/Query token禁止、IP、冲突、速率、并发、取消及停服等待。
- 实际挂载网关Web工作区的隔离页面验证9项说明，关闭/取消/ESC与焦点返回；业务请求0。目录fixture与Python静态目录有一致性测试。
- 全量结果与源码hash以JEV-UNIFIED-IMPLEMENTATION-20261202.md最新条目为准。证据在backend/dist/evidence/unified-20261202/gateway-business-*。

## 8. 本次兼容收敛回归节点

- 固定输入569文件，源码hash：`93b97142279bcb5e0a33bbb825afa68d6828c5ffdf942630cc7594103933a68a`，全量前后未变化。
- 后端全量1953通过、19因未提供外库配置跳过；随后显式随机隔离库补测同一19项全部通过。按用例身份合并为1972项通过、无未验证跳过，**不是声称单次执行1972通过**。
- 外库包含MSSQL/MySQL来源读取、目标唯一键upsert、TLS正负例、核心回执CAS/重开、退役档案和成对备份恢复。服务器库清单前后相同（MSSQL24、MySQL5），临时凭据文件已删除。不是MSSQL2012真机、生产TLS或钉钉/金蝶/NX验收。
- Web438、Electron Node43通过；lint/build通过，大chunk与Starlette弃用提示保留。浏览器10项说明打开/取消/焦点返回、8项兼容提示通过。
- 未生成新候选、未覆盖旧包、未发布。S4持久回执可视维护与S3/S5/S6其余门禁继续跟踪。
- 证据：backend/dist/evidence/unified-20261202/gateway-compat-final-report.json、gateway-compat-full.xml、gateway-compat-external.xml、gateway-compat-external-cleanup.json、gateway-compat-ui.json。

## 2026-12-03 固定路径修订
旧中段拼接地址不再支持；外部调用方必须同步调整。触发任务标识 task_id 放入 JSON，查询 run_id 放入 Query；JWT、版本和幂等编号保持原约束。
