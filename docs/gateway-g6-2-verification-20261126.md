# G6-2 四类数组参数闭环验收（2026-11-26）

## 结论

G6-2目标已完成：沿用现有SQL编辑器和参数表，增加文本、整数、小数、日期数组的配置、默认值、预览、HTTP、导入/导出和文档闭环。Python仍为唯一业务后端，未引入Java或第二套服务。

固定27项能力清单：**已覆盖21（77.8%）、部分2、未覆盖4**。P03从未覆盖转为已覆盖，范围依据本地DBAPI前端四种Array类型及Java ApiService.getSqlParam的平铺数组处理核实；这不是把任意嵌套JSON改名为已完成，也不代表DBAPI全产品/线协议等价或生产验收通过。

## 版本与数据边界

- 权威源码：E:\jev狗头军师\Jev-workspace。
- 开发构建：**release-20261126-090659**；未签名、非生产验收。
- source_hash：f04c2c688e3e16491046dff61cad095110f0f72df93a2ef0a48edeeb2e9f9aa5，225项输入，构建后再次核验一致。
- content_hash：fbba0ae09792a8c9b8cac53f619f4f727d053a907ea0f35d8832a960b6e5f1ff。
- EXE：E:\jev狗头军师\Jev-workspace\backend\release-store\releases\release-20261126-090659\payload\jev-workspace.exe。
- 独立测试profile：gateway-g6-arrays，端口8888；隔离异常场景用8885，均已停止。
- 构建采用上一已验收release-20261126-075758的显式任务/考勤快照；不复制QA网关数据库，不含SQLite沙箱。新profile自行创建空网关配置与只读沙箱。
- 原3个QA profile、GUI唯一安装绑定及构建源快照共27个既有文件hash不变；GUI未重绑，不增加候选选择能力。正式8766从未启动或切换。

## 实现合同

1. 四类型：array_string、array_integer、array_number、array_date。原五类标量保持不变；解析参数可从调试数组推断基础类型，已有声明优先保留。
2. SQL只允许IN (:name) / NOT IN (:name)的唯一列表项；基于词法token生成占位符，每个元素绑定。注释/字符串不会被文本替换；重复引用按位置重新绑定。
3. JSON/预览传原生数组；GET/URL编码表单用单键JSON数组。重复键拒绝，避免参数污染；不兼容DBAPI重复键数组线协议。
4. 每组1～100项，总数组元素500，所有语句绑定合计900（重复计数）；单组JSON64,000字节，请求体/query512,000字节。代理/客户端URL限制可能更严格，长数组用POST。
5. 拒绝空数组/null元素/嵌套结构；可选数组须有有效默认值。缺省才用默认值，显式null不回退。文本空字符串及空白元素保留。
6. 整数有符号64位，超JS安全范围用字符串；小数Decimal绑定、38位有效数字、调整指数-38～38，高精度必须用字符串；不承诺数据库列自身的存储精度。日期为真实YYYY-MM-DD。
7. manifest增加array_parameters；包含下线数组配置也拒绝不兼容旧版本选择/回退/启动。

## 验证结果

证据根：E:\jev狗头军师\Jev-workspace\artifacts\gateway-g6-2-20261126。

| 层级 | 结果 | 证据 |
|---|---|---|
| 后端全量 | **649通过**，1条既有Starlette/httpx弃用提示；数组新增69项 | build.txt / backend-tests.txt |
| 前端全量 | **207通过**；lint/build通过，重新构建产物与EXE内嵌前端逐文件hash相同 | frontend-tests.txt / frontend-build.txt / final-inputs.json |
| WPF薄壳回归 | **56通过**；无GUI候选功能恢复，无服务启动 | launcher-tests.txt |
| 四类型 × 三协议实际EXE | GET/JSON/form、默认值、大整数、空/NULL/日期/小数错误、重复键、注入作为数据、错误后恢复 | runtime-results.json / actual-exe-runtime.json |
| 多查询/预算/写入兼容 | 900绑定预算在连接前拒绝；同源多查询重复数组绑定，SQLite受控DML超行数回滚及正常写入仅单元隔离库验证 | test_gateway_g6_arrays.py / runtime-results.json |
| 实际执行时限 | 带数组的第二条SQLite长查询10.021秒504，无部分成功；后续调用及核心/集成正常 | actual-exe-timeout-and-recovery.json |
| 导出/映射导入 | 四种类型及默认值保留；预检/原子提交、导入下线、编辑自动下线与回填 | runtime-results.json / browser-save-readback.json |
| 浏览器真实UI | 原类型下拉四项、JSON默认值/计数、第几项错误、日期错误、解析/运行、结果标签、错误清旧结果、缺省恢复、保存重开、真实表单HTTP、详情示例 | browser-checks.json / browser-*.txt/png |
| 生成示例 | 直接执行生成的Python requests与POSIX cURL表单示例，都返回两结果集共3行 | generated-example.py / generated-example-result.txt / generated-curl-result.json |
| 模块隔离 | 网关关闭、元数据损坏不影响核心和集成；production模式未登录401，登录后管理可用且SQLite/写入关闭 | actual-exe-isolation.json |
| 兼容及漂移 | 空新数据允许兼容回退；数组配置存在时旧版本拒绝；旧revision、占端口、env漂移、文件集合漂移拒绝，探针恢复 | actual-exe-prepare.json / actual-exe-guards.json |
| 保全 | 27既有文件hash保持；源/前端匹配；全部停服 | preservation-after.json / final-inputs.json / final-runtime.json |

浏览器验收视口1280×720，不宣称覆盖所有屏幕/DPI。真实SQL Server仅适配层mock绑定测试，未访问真实SQL Server/NX/金蝶；D01仍部分。文档实际浏览器下载落点未在本批新增宣称。

## 去重与失败处理透明记录

- 新release逻辑不可变文件258,134,058字节；版本仓对象实际增量**12,494,142字节（约11.92MiB）**，复用95.16%；227文件硬链接去重，不重复存整套运行时。
- 第一次构建release-20261126-090246因我选择了含开发SQLite源的旧QA配置，正确被快照保护拒绝，未登记/未启动/未发布。没有绕过检查；修正为上一已验收任务/考勤快照后新构建成功。失败构建和临时文件路径检查后删除，约292,192,675字节逻辑文件已清理；日志和源输入保留。见build-rejected-qa-snapshot.txt、failed-build-cleanup.json。
- 首次EXE验收在导出断言处发现测试期望缺少模型补齐的required=true；不是产品数据丢失。仅通过管理API清理新QA profile的3接口/1应用/1数据源后重跑，旧profile未改，历史审计保留。runtime-first-attempt.json记录45次初次HTTP，最终运行日志总计90次，不把重跑总数当唯一场景数。
- Python文档示例需要requests；业务构建虚拟环境未安装它，最终用本机已有requests的Python执行示例，未给业务运行时新增依赖。

## 最终停服

**2026-11-26T09:16:53.2977206+08:00**：8766/8879/8884/8885/8886/8887/8888均无监听，无JEV服务及GUI进程；只用原生控制停止自己的隔离服务，未强杀占端口程序。

## 后续仍未完成

- G6-3：S04直连IP策略和应用级限流；计划已落地于E:\jev狗头军师\Jev-workspace\docs\gateway-g6-3-plan-20261126.md，**待实施**。
- D01真实SQL Server只读验收及正式8766切换须单独授权。
- D02更多生产数据库、S01动态SQL、S03转换/缓存/告警、S05集群/独立管理仍未覆盖；S05继续不纳入个人工具集实现范围但保留在分母。
