# JEV 网关 G1 / G2 后续验收记录

- 日期：2026-11-25（Asia/Shanghai）
- 结论：G1 SQL编辑效率、G2日常管理已在隔离候选完成实施与回归。**不是DBAPI全功能完成，也不是生产发布。**
- 依据：`E:\jev狗头军师\Jev-workspace\docs\gateway-dbapi-roadmap-20261125.md`，27项源码对照。
- 用户已验收的初版视觉为本轮冻结基线；本轮增加控件能力，不重做全局布局/主题/导航。
- 正常候选：`http://127.0.0.1:8879/#gateway`；正式8766未切换、未重启。

## 1. 本轮交付

### G1：SQL工作区

- 使用CodeMirror 6原生JS编辑器；真正SQL高亮、行号、当前行、括号匹配/配对、撤销/重做、查找替换、Tab缩进。
- 按SQL Server / SQLite方言提示关键字；表名来自已选数据源；支持常见FROM/JOIN别名字段，以及单表查询的未限定字段提示。
- `:参数`补全使用已解析/已配置的参数，不自动把任意文本当SQL片段。修复了浏览器测试中参数位置混入关键字、未出现参数选项的问题，补全只替换冒号后的名称，不产生双冒号。
- SQL格式化独立懒加载；支持绑定参数和中文/带空格标识符；格式化不执行、不保存，可撤销；格式化期间原文变化则拒绝覆盖。
- 目录支持搜索、表名/字段名插入并按方言引用；列读取缓存去重、最多两个并发、每次自动识别最多八张引用表；展开目录可手动读取其他表。
- 切换数据源立即清空旧建议；成功/失败的迟到响应均受隔离保护。元数据失败保留SQL和关键字提示。
- 高级/基础配置切换、展开/恢复保留SQL和编辑历史。离开销毁实例，再次进入只创建一个。
- 增强组件加载失败，局部回退原文本编辑器；原SQL、解析、执行、保存仍可用，格式化按钮禁用并解释，不影响其他工具。

快捷键：`Ctrl+Space`补全、`Tab`接受建议或缩进、`Ctrl/⌘+Enter`运行、`Ctrl/⌘+F`查找、`Ctrl/⌘+Z`撤销。Windows重做是`Ctrl+Y`；macOS为`⌘+Shift+Z`。

### G2：列表与排障

- 保留已有名称/路径/说明搜索，新增上线状态过滤；每页20条、匹配计数、页码和边界状态。
- API支持本页全选、单项选择、跨页保留、清除选择；选择时保留滚动与键盘焦点。导出以点击时的选择快照为准；无选择导出全部。
- 选择导出仍是`jev-gateway-v1`，不带连接密码或应用凭证；不冒充DBAPI原格式导入兼容。
- 日志支持路径/追踪标识/错误码、结果、调用方、开始/结束时间组合过滤及分页；可搜索UI显示的`/g/`路径；无结果、时间范围错误、清除均已检查。
- 页面明确写明：只筛选已加载的最近200条，存储保留最近2000条；不是全历史检索。服务端筛选/趋势留待G3。

## 2. 测试结果与证据

证据根目录：`E:\jev狗头军师\Jev-workspace\artifacts\gateway-followup-20261125`

| 验证 | 结果 | 文件 |
|---|---|---|
| 后端全量回归 | 406 passed，1条既有Starlette/httpx弃用警告，83.94s | backend-tests.txt |
| 前端全量回归 | 117 passed，0 failed；比首版新增21项 | frontend-tests.txt |
| ESLint / Vite生产构建 | 通过 | frontend-build.txt |
| npm依赖检查 | 安装时审计0 vulnerabilities；版本锁定，不保证未来无漏洞 | package-lock.json |
| 补丁空白检查 | git diff --check通过 | 本轮命令记录 |
| 浏览器操作 | 28条结构化检查记录 | browser-checks.json |
| 真实浏览器截图 | 21张；1440×900 / 1280×720；已校验并转成真实PNG | screenshots.json |
| 正常候选控制台 | 最终捕获warn/error列表为空 | browser-console.json |
| 原HTTP调用闭环 | 无凭证401、临时授权调用200返回3行、注入式参数422 | http-and-cleanup.json |
| 故障候选 | 缺编辑器chunk回退文本框，真实查询3行，核心及集成接口200 | 10/11截图、http-and-cleanup.json |
| 清理 | 21个临时接口、1个临时元数据源、临时调用应用已移除 | http-and-cleanup.json |
| 监听者 | 8766 PID24228、8879 PID3408保持；8883故障监听已停止 | listeners-before-cleanup.json / listeners-final.json |

关键截图：
- `02-alias-completion-1440.png`：真实表别名字段建议。
- `04-parameter-completion.png`：修复后绑定参数建议。
- `05-search-and-results-1440.png`：查找替换、真实结果。
- `07-pagination-selected-1440.png`：22个临时/保留接口跨页勾选。
- `09-log-filter-1280.png`：日志组合筛选，小屏布局。
- `10-editor-fallback.png` / `11-core-after-editor-fault.png`：组件失败和核心页面可用。
- `12-metadata-failure-1280.png`：元数据故障不丢SQL。
- `15-editor-bottom-1280.png`：结果、参数、底部保存可达。
- `18-api-final-1280.png`：清理后真实单接口列表。
- `20-editor-final-1280.png` / `21-editor-final-1440.png`：最终正常编辑器。

浏览器验证包括自动键入触发提示、Tab接受、格式化撤销、切换配置后Ctrl+Y重做、Ctrl+Enter真实SQLite查询、字段插入、空数据源移除旧建议、保存下线/再上线、实际选择导出反馈、23条真实调用日志翻页、时间范围校验、必填错误定位、组件DOM退出0个/重进1个。日志中的成功/失败均来自真实隔离调用，不是装饰数据。

## 3. 加载、隔离和源码边界

- 本轮不修改生产Python业务逻辑；后端仍是JEV单Python运行栈，元数据/配置/执行复用上一批独立gateway路由。
- 编辑器在进入网关SQL工作区时才加载；格式化在点击后才加载。最终构建：workspace 65.29KB/gzip22.29KB；SQL编辑器412.80KB/gzip136.69KB；格式化67.99KB/gzip19.24KB。
- 样式和提示弹窗留在网关Shadow Root，无CDN脚本、无Java/Vue2应用、无全局编辑器。
- 新增`sql-editor.js`、`sql-support.js`、`sql-format.js`、`metadata-cache.js`；管理辅助扩展在原`workspace.js`/`model.js`/局部CSS。
- 依赖锁定及第三方声明：`frontend/package.json`、`frontend/package-lock.json`、`docs/gateway-editor-third-party-notices.txt`。
- 复验脚本：`scripts/gateway_followup_check.py`；只访问固定隔离端口，清理需明确`--cleanup`且核对记录ID、名称、路径；凭证只在内存。
- 故障运行器增加`--scenario editor-fault`；故障目录只缺编辑器chunk，不删改正常dist。
- 样本接口保留为私有、只读、上线状态；未改变已有验收应用凭证；测试调用使用新建且finally撤销的临时应用。

## 4. 明确限制与后续

1. 真实业务SQL Server未连接验收；MSSQL编辑/格式化规则有自动化测试，但不等于驱动、权限和业务SQL验收。
2. 补全是词法/目录辅助，不是服务端语法诊断；复杂CTE、相关子查询、临时表、跨库名称解析不作IDE级语义保证；多表未限定同名字段需用户使用别名。
3. 自动元数据读取仅常见FROM/JOIN/UPDATE/INTO引用，最多八表；元数据本身沿用后端目录上限。目录刷新重试，不预加载整个数据库。
4. 前端列表/日志分页处理已加载集合；服务端分页、完整历史查询和真实趋势聚合未实现。
5. 同进程模块隔离不等于进程级防崩溃/OOM隔离；首版SQL执行与事务边界不变。
6. 不包含参数默认值编辑、跨环境导入映射、批量可读文档、动态XML/脚本、跨库事务、新数据库驱动、限流/公网策略、生产迁移；后续见路线图G3/G4。
7. 本轮增强已通过工程侧浏览器检查；用户确认的是此前视觉基线，不替用户宣称新增交互已获二次人工签收。
