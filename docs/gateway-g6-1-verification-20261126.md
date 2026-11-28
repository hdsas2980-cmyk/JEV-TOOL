# G6-1 同源多查询最终验收（2026-11-26）

## 结论

G6-1已闭合，S02从部分覆盖转为已覆盖。固定27项清单：**已覆盖20（74.1%）、部分2、未覆盖5**。这不是DBAPI全产品等价率，也不是生产验收率。

本轮完成此前暂停的最终RC2验收，不重复构建相同包、不复制整套运行时、不改GUI单实例定位。正式8766未启动、未切换；真实SQL Server/NX/金蝶未访问。

## 交付身份与隔离

- 源码：E:\jev狗头军师\Jev-workspace。
- 最终开发构建：release-20261126-075758。
- 产物内容hash：6c6422b50ca4d07ff66fd138932f08d3e648298f4fd44f585abe8ced67cf689f。
- 源输入hash：39d663b6bfb5622e9c1f3b0240cdb8bf11ab94cec10ebea3ad8810d78933c4cd，221项受选输入；验收前后匹配RC2。
- 实际执行程序：E:\jev狗头军师\Jev-workspace\backend\release-store\releases\release-20261126-075758\payload\jev-workspace.exe。
- 本轮新建gateway-g6-final / 8887，仅独立SQLite沙箱；复用不可变产物，没有为本轮再复制完整包。
- 原gateway-qa、gateway-g6-qa与GUI设置文件保持不变；14个既有文件hash逐项核对通过。
- 证据：E:\jev狗头军师\Jev-workspace\artifacts\gateway-g6-final-20261126。

## 已闭合功能

1. 默认单查询不变，高级配置显式开启同源多查询；1～8条只读SELECT/查询CTE用分号分隔，不接受混合写入。
2. 每条结果有分页签、列/行/截断信息；显示合计行数和耗时，JSON显示完整结果集，键盘左右键切换可用。
3. 参数按每条SQL分别绑定，跨语句共享总返回行数、2,000,000字节结果预算和执行deadline。后段失败不返回前段部分结果；行数耗尽仍检查后段执行和截断状态。
4. 保存多查询配置后接口下线；重开回填、导出/映射导入保留开关，导入默认下线；文档标识多结果响应和限制。
5. 保留原单查询响应形状及同源受控DML事务行为；写入开关本轮未开放。
6. 开发控制合同识别multiple_queries数据能力，包含未上线配置；不具备能力的旧版本拒绝选择/回退，不改变profile。

## 本轮验证

| 层级 | 结果 | 证据 |
| --- | --- | --- |
| 后端全量 | 580通过，1条既有Starlette/httpx弃用提示 | backend-tests.txt |
| 前端全量 | 174通过，lint与构建通过 | frontend-tests.txt / frontend-build.txt |
| 单实例启动器 | 56通过，未恢复候选GUI | launcher-tests.txt |
| 输入与前端产物 | 源hash与RC2相同；本轮frontend/dist逐文件hash匹配RC2内嵌前端 | source-recheck.json / final-inputs.json |
| 实际EXE主链 | 3结果集、空集、单查询响应、401/422、后段502、总行数、8结果集、2MB超限413、映射导入默认下线、HTTP审计 | actual-exe-runtime.json / runtime-results.json |
| 实际执行超时 | SQLite长查询10.028秒后504，无部分结果；后续正常查询、核心和集成仍正常 | actual-exe-timeout-and-recovery.json |
| 模块隔离 | 网关关闭/元数据损坏时核心和集成可用；正式模式未登录401，登录后可管理且写入/SQLite能力关闭 | actual-exe-isolation.json |
| 兼容与拒绝 | 空新数据可回退；多查询配置存在时旧版本拒绝；旧revision、占端口、env漂移、文件集合漂移拒绝；探针已恢复 | actual-exe-prepare.json / actual-exe-guards.json |
| 真实UI | 高级开关、结果1/2/3、键盘切换、JSON、截断≠空集、错误清旧成功、保存下线/回填、旧单查询无多结果标签 | browser-*.txt / browser-*.png |
| 未影响原配置 | 14个既有文件hash未变，包括两个旧profile数据/配置和GUI唯一安装绑定 | preservation-after.json |

本轮没有新增网关业务源码改动：RC2已有的末项标签可读性修订已验证。新增的是验收脚本可显式选择独立profile/端口/输出目录，以及最终证据和状态文件。既有未提交开发变更保留，未提交或重置Git。

## 视觉证据

- browser-advanced.png：沿用既有DBAPI风格高级配置，不新增复杂工作流。
- browser-multiple.png：SQL高亮编辑区仍保留。
- browser-final-result2.png：可读结果分页签、汇总表格及参数区。
- browser-truncation.png：0行截断与真实空结果不同，解释预算原因。

本轮按浏览器现有1280×720视口观察上述页面；未宣称覆盖所有屏幕/DPI。

## 最终停服

2026-11-26T08:38:59.9088159+08:00核验：8766、8879、8884、8885、8886、8887均无监听，无JEV服务或GUI进程。8885三项隔离场景均通过原生停止；8887通过统一控制合同停止，未强杀其他进程。证据final-runtime.json。

## 不越界的完成声明

- SQLite实际验收与SQL Server mock合同测试不等于真实SQL Server验收；D01仍部分覆盖。
- SQL Server阻塞调用仍受固定驱动超时影响；总预算保证超预算不返回成功/不开始下一条，不宣传精确10秒硬终止。
- 不承诺跨查询一致性快照、跨库事务、任意脚本或XML模板。
- 正式单安装交付/升级是独立工作；GUI仍绑定旧验收实例，本轮没有改成RC2，也没有提供日常候选切换。
- 数组参数、IP策略/限流及其余缺项仍未完成，不能据此宣称网关后续方案全部完成。

## 下一目标

G6-2：从现有参数表交互出发，支持安全的标量数组绑定。合同：E:\jev狗头军师\Jev-workspace\docs\gateway-g6-2-plan-20261126.md。目标率21/27是条件目标，只有P03整行验收闭合才计入，当前保持20/27。
