# 网关七项UI/交互修复验收（2026-11-26）

## 结论

用户七项反馈已在Python权威源码落地，并完成桌面浏览器与实际EXE隔离验收。没有替换8766或改变GUI绑定；不引入Java服务。不计为新增dbapi覆盖项，维持21/27（77.8%）。G6-3仍待实施，不宣称全部路线图完成。

权威源码：`E:\jev狗头军师\Jev-workspace`。

## 逐项结果

| 用户反馈 | 实现与实际验证 |
|---|---|
| 新建数据源连接测试 | 创建/编辑弹窗增加连接测试，不需要保存。成功显示“连接成功（尚未保存）”；不存在的隔离库明确失败。改配置使旧状态失效。测试不持久化、不下线已发布接口；空密码编辑复用密文、版本冲突409、鉴权/CSRF有测试。 |
| 创建API分组管理 | 分组选择旁增加管理入口，支持创建/改名/删除保护。创建后自动选中；浏览器验证SQL、测试JSON、撤销历史保留；实际EXE验证被引用分组删除409。 |
| DATABASE EXPLORER搜索无效 | 从前300项本地过滤改为数据库端参数绑定搜索；322张表fixture中WMMG不在首批，搜索可找到并展开warehouse_code/warehouse_name。保留300条上限并提示搜索；搜索序号和数据源代次防旧响应回填。 |
| form-section位置 | 访问权限区移动至POST请求格式行右侧；仍使用原控件及保存路径，不重复配置。 |
| catalog与params-box等宽 | 共用侧栏宽度变量；1280×720实测两者均240px、左边界均16.67px。 |
| editor-pane高度/补全 | 目录内部滚动，不再撑高SQL区域；工作区288px，目录和编辑器286.67px，SQL正文222px。按光标当前语句和FROM/JOIN表加载字段，自动发现首批外表。浏览器输入ware可见WMMG两字段，不夹带前语句OTHER字段。另修复重复刷新元数据导致补全弹层消失。 |
| 减少边距 | 仅网关Shadow DOM样式调整，主容器12～16px，配置区12px，结果/参数区10px；未修改其他模块布局。 |

## 回归与交付身份

- 全量后端：655 passed（新增6项）；存在原FastAPI/TestClient弃用提示，不是失败。
- 全量前端：213 passed（新增6项）；前端lint/build通过。
- 实际EXE：10项HTTP检查通过（目录/字段/连接成功失败/不落库/真实读取/分组保护/核心及集成正常）。
- 实际EXE隔离：网关关闭、网关元数据损坏、production鉴权3项通过；测试端口8885已停止。
- 浏览器：1280×720，连接成功/失败、分组创建改名和草稿/撤销、目录远程搜索、字段自动补全、真实查询一行、实际EXE页面均完成。680px断点做了观察，但全局主壳仍有900px最小宽度，存在横向滚动，不属于手机端验收通过。
- 发布编号：`release-20261126-110400`，未签名联调包，不等于正式生产发布。
- 源码hash：`ec3e964b35cc8f2b58a476ff0ebdcf4a82142b67b228a3a66baf465283e8ef81`
- 内容hash：`1cafbd80e52295cd6399102e35488110a6da875da832ed41504b7b56b7225c8b`
- 可运行包：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-110400\jev-workspace`
- 去重版本：`E:\jev狗头军师\Jev-workspace\backend\release-store\releases\release-20261126-110400`
- 227个不可变文件已硬链接去重，逻辑258,142,284字节，对比其他登记版本新增唯一内容12,502,368字节（约11.92MiB）；不等于整个工作区含验收产物的磁盘增量。

## 隔离与保全

21个既有profile/env/数据库/GUI设置文件哈希保持不变；构建后源码hash仍匹配包。构建使用静止的075758任务/考勤快照，不读取QA网关数据去发布，不覆盖当前安装。

早期记录用户8766/PID26004运行；继续执行前只读检查发现该PID及8766均已不存在。不能宣称原进程仍存活，也不能归因于本批停止。本批只对自己的8889 root及隔离测试8885 root发出原生停止命令，未对8766发停止/替换命令。最终8889已停止，8766也无监听；GUI绑定未更改。

## 验收边界

- 没有访问真实SQL Server、hf、NX或金蝶；SQL Server目录搜索参数绑定使用adapter mock测试。真实SQL Server字段权限/网络仍需在用户授权环境验收。
- 补全支持普通FROM/JOIN/UPDATE/INTO引用、别名与当前语句字段；不是完整SQL语义IDE，不宣称跨数据库/CTE/嵌套作用域全部正确。
- 自动字段补全已做真实浏览器验证；Ctrl+Space跨宿主快捷键行为没有作为单独通过项，避免把工具按键未显示弹层当成已验收。
- 未替换8766，因此用户现有旧包不会自动出现这些修复。正式切换需从当前业务数据执行保全升级，不能直接使用验收SQLite数据覆盖。

## 证据

目录：`E:\jev狗头军师\Jev-workspace\artifacts\gateway-ux7-20261126`

- release-build.txt：最终213/655测试、打包、登记及去重。
- actual-exe-checks.json / actual-exe-isolation.json：真实EXE断言。
- connection-test.png / completion.png / completion-dom.txt：未保存连接和当前表补全。
- geometry.json / editor-layout.png / actual-exe-editor.png / actual-exe-browser.txt：列宽高度、实际EXE查询。
- layout-680.png：窄屏边界，非响应式全通过证据。
- preservation-before.json / preservation-after.json / storage.json：保全、源与版本匹配、去重统计。
