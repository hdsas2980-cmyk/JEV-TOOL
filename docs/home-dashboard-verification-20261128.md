# JEV 默认首页与网关目录修复验收记录

日期：2026-11-28

## 1. 结论与交付范围

- 网关创建 API 页左侧数据库表/视图加载缺陷已修复；在真实 HF SQL Server 和打包后的二进制上验证通过。
- 默认首页已实现：四张概览指标卡、调用趋势、调用分布、六个模块状态/资源卡，以及原有模块快捷入口。
- 全量回归及候选构建通过。本轮未将新候选覆盖到用户的 8766 部署，不宣称已经完成生产升级。
- 本轮仅进行本地隔离验收和真实数据源只读访问；未执行真实金蝶 Save/Submit/Audit、NX业务联动、考勤采集或SQL写入。

## 2. 网关目录根因与修复

文件：`backend/src/jev_workspace/gateway/database.py`

当前 SQL Server 上，空搜索词仍参与 CHARINDEX 过滤，导致未输入搜索条件时目录被过滤为空。不是前端收到数据后遗漏渲染。

处理：空搜索省略该 WHERE 条件；非空搜索继续参数绑定。不改变其他数据库分支、排序与目录上限。

实际验证：

| 场景 | 结果 |
|---|---|
| HF 空搜索 | 底层读取301条用于判断截断；HTTP/页面展示前300条并提示搜索 |
| 搜索 WMMG | 3项：dbo.vWMMGs、dbo.WMMG、dbo.WMMG2 |
| 展开 dbo.WMMG | 24个字段，包括RecordID、mgID、mgDesc等及数据类型 |
| 无匹配搜索 | 0项，正常空状态 |
| 清空搜索 | 恢复前300项 |
| 最终打包程序 | 空搜索、WMMG搜索、表字段展开再次通过 |

只读验收未创建、修改或上线新的API。

## 3. 默认首页

- 无hash访问默认首页；品牌链接指向首页；原模块深链接保持可用。
- 四指标：业务调用、HTTP错误率、平均响应耗时、可用模块。
- 两图表：调用/HTTP错误趋势；各模块调用分布。
- 六模块：系统设置、OCR识别、考勤服务、集成服务、网关服务、集成执行。
- 资源展示读取已有配置/本机存储：任务数、来源/目标数、API/上线数/数据源数、人员/考勤缓存/采集任务、投递记录。
- 近1小时/近24小时切换；每30秒刷新；页面不在首页、无管理登录或浏览器不可见时不轮询。
- 刷新失败保留已有数据显示过期提示；模块读取失败独立展示，不使整个首页失败。
- 沿用绿色主题和紧凑布局；首页独立滚动；核对1280默认、1024×768、1440×1000，已修正窄屏顶部菜单重叠。

### 统计口径与边界

- 新端点：`GET /v1/workspace/dashboard?hours=1|24`，需管理员认证。
- 统计为本进程指定业务HTTP入口的已完成请求，不是全部网络请求，也不是全部后台作业。
- HTTP状态码≥400计错误；HTTP 200中的业务拒绝不自动计为HTTP错误。
- 首页刷新、状态/配置轮询不计入业务调用。
- 最多保留1440分钟×6模块的进程内聚合；重启清零；不补造启动前历史。无调用时错误率和平均耗时显示“—”。
- 不采集URL、参数、凭据、业务对象标识；不为刷新首页主动探测外部数据库或调用金蝶。
- “就绪/待命/停用/异常”指本机运行和存储状态。OCR基于已有运行时就绪标志；外部连接及端到端业务可用性没有由首页自动证明。
- 可用模块含待命模块；未探测的外部连接明确标记。当前版本不提供跨重启持久调用历史。

## 4. 自动测试与运行验收

| 检查 | 结果 |
|---|---|
| 后端全量 | 788 passed，1条既有Starlette/httpx弃用warning；197.57秒 |
| 前端全量 | 224 passed，0 failed |
| GUI | 74 cases passed；该测试不启动服务 |
| ESLint / Vite构建 | 通过 |
| 来源锁定与打包 | 通过；构建前后来源hash一致 |
| 浏览器错误/警告 | 最终候选验收未捕获error/warn |
| 候选启动 | 使用最终exe和独立QA根目录，127.0.0.1:18891 |
| 关闭清理 | 18891正常停止；恢复浏览器viewport并关闭本轮QA标签页 |

隔离验收目录：`E:\jev狗头军师\Jev-workspace\backend\build\home-qa-20261128`

QA使用来源数据库的备份，不使用用户运行库原件；定时采集、启动采集、自动备份、OCR预热、网关写入关闭。

最终二进制启动后，首页初始调用数为0。发送一次已有只读 `GET /g/wmmg`（200）和一次明确不存在路径的GET（404），得到：2次调用、1次HTTP错误、50%错误率、28.0ms平均耗时。继续读取首页没有增加调用数。

**截图中的2次调用及50%错误率是上述隔离验收请求的实际结果，不是生产数据或演示填充。** 早期源码验收截图平均耗时52.7ms属于另一个进程；最终候选证据采用带 `binary` 的截图。

## 5. 候选包与数据保留

候选目录：

`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261128-080936\jev-workspace`

GUI入口：该目录下 `JEV.vbs`，GUI二进制位于 `GUI` 子目录。本轮不修改GUI候选管理规则。

明确来源：

`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261127-175118\jev-workspace`

构建使用 `-PreserveTaskConfiguration`，显式传入来源的 `sqlite.db` 与 `cache.db`。

- `SHA256SUMS.json` 732个文件的长度及SHA256全部一致；候选二进制运行验收后再次校验仍通过。
- `sqlite.db` 15张表，`cache.db` 3张表，均通过 `integrity_check`。
- 两库与明确来源逐表逐行对比完全一致，0张差异表。
- 保留既有23条设置、51条集成运行记录、3条投递记录、4条网关对象、10条网关日志等；不打印配置秘密。
- 候选继承的JEV_API_KEY与来源一致；本轮未重置用户密码。
- 候选环境文件不是现有部署配置的完整替代物，正式升级应保留/审核用户现有认证及运行配置，不直接用候选免登录设置覆盖生产配置。
- 去重版本仓已注册并硬链接713个文件，逻辑内容445,654,565字节；该数字不是本次新增物理占用。
- 候选未签名，状态仍为本机联调候选，不等同于生产业务验收通过。

来源hash：
`b99ba2820d44e475707be2f6e67553a523e4e31f62fbff12c4de0e0bae24fc42`

版本仓content hash：
`2aa7c3259fc46b1335cd535653bc6cea92f2d5ba677495cc9dcc1b1eace06418`

SHA256SUMS.json自身SHA256：
`a3f5959f57ac30cee262cc23b51e2752393c571ee344da4b669d1d0d3128c355`

### 现场端口边界

任务初始现场记录8766为旧包运行实例。本轮没有对该实例执行停止、重启或替换命令。收尾复查时8766已无监听；该变化原因未推断，也未擅自重新启动。18891为本轮专用验收端口，已正常停止且无监听。

## 6. 文件与证据

主要实现：
- `backend/src/jev_workspace/gateway/database.py`
- `backend/src/jev_workspace/dashboard.py`
- `backend/src/jev_workspace/app.py`
- `frontend/src/dashboard.js`
- `frontend/src/dashboard.css`
- `frontend/src/main.js`
- `frontend/src/styles.css`
- `frontend/index.html`
- `backend/packaging/release_identity.py`（增加HTML入口来源指纹）

回归：`backend/tests/test_gateway_ux7.py`、`backend/tests/test_dashboard.py`、`frontend/tests/dashboard.test.mjs`。

计划：`docs/home-dashboard-plan-20261128.md`

机器核验结果：
- `docs/evidence/home-package-verification-20261128.json`
- `docs/evidence/home-binary-verification-20261128.json`

页面证据：
- `docs/evidence/home-dashboard-binary-20261128.png`（最终候选首页）
- `docs/evidence/gateway-catalog-binary-20261128.png`（最终候选WMMG及24字段）
- `docs/evidence/home-dashboard-20261128.png`（源码验收）
- `docs/evidence/home-modules-20261128.png`（模块区域）
- `docs/evidence/gateway-catalog-20261128.png`（源码验收）

完整构建日志：`backend/build/home-release-20261128.log`
