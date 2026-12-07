# 局域网登录兼容与产品文案整改

## 用户问题与范围

release-20261204-083343 本机回环访问正常，远端 HTTP/LAN 访问卡在“正在验证登录状态”，报 crypto.randomUUID is not a function。截图中的启动确认使用实现语言，不符合实际使用者视角。同时补充产品定位、宣传内容与长期演进目标。

## 修改

- 导航启动、连接创建、集成任务创建三处直接 randomUUID 调用统一为 identifiers.createUuid。安全上下文保留原生 UUID；普通 HTTP 使用 getRandomValues 生成符合 v4 位规则的标识。不使用 Math.random、时间戳降级，不影响密码/JWT/CSRF。
- 普通 GUI 提示删除 Python 词汇；启动说明可用功能，停服说明访问影响，重启说明短暂中断及使用已保存设置。API 开发示例和必要技术契约保留。
- JEV 定位：企业数据连接与自动化工作台。主张：连接业务数据，让自动化落地。
- 登录页展示产品身份、当前四类能力、标为“演进方向”的 AI 愿景；首页保留监控内容优先，简洁补充产品身份；浏览器标题、描述与 README 同步。
- 产品文案/传播短文/目标人群/能力边界/P0-P5 路线见 docs/product/JEV-POSITIONING-AND-COPY.md。规划不自动变为本轮开发范围。
- 同步关闭上一轮已发现的初装种子 WAL 风险：仅对新生成的种子做 checkpoint 和 DELETE journal 固化，不改来源数据库。新增 WAL 含提交数据和 installation-v2 首次建档后清单不漂移的测试。

## 验证记录

- Web 472 tests passed；桌面 Node 70 passed；Electron fixture 42 checks；种子测试16 passed。
- 真实浏览器使用主机实际 LAN 地址的 HTTP 页面，isSecureContext=false，原生 randomUUID=undefined，getRandomValues=function，兼容生成器成功返回 UUID；登录表单正常显示，原请求深链接保留，无控制台错误。此阶段为静态成品与未登录会话 fixture，完整成品登录结果另补。
- 默认宽屏已检查；390px 宽度下表单与登录按钮可见可用。不代表所有业务模块完成移动端验收。
- 原已发布 v0.3.8 及旧候选不覆盖，当前工作树承接上一轮未提交的 LAN 保存修复。

## 安全边界

兼容 HTTP 不意味着 HTTP 会加密登录信息。生产远程访问仍建议 HTTPS / 可信网络与防火墙策略；不修改浏览器安全选项，不豁免鉴权，不自动开放防火墙。

## 构建与真实业务边界

候选继续从已选私有 sqlite.db 快照保留配置，使用 PreserveTaskConfiguration；测试仅在隔离数据根进行，不访问真实钉钉、NX、金蝶，不执行业务写入。AI 能力尚未实现，不将产品规划宣传成已上线功能。

## 最终成品回归（2026-12-04）

- 新候选：backend/dist/candidates/release-20261204-093214/jev-workspace/Jev.Launcher.exe。以 v0.3.8 为基线的本地修复候选，未提交或发布远程，不覆盖原正式资产。
- 构建源指纹 c72236db27c5cedc0ab4d69ae19462c9a284a6ee77e12a3209a0b976c8f2726f；交付前再次逐一校验 SOURCE-STATE 的627项输入，0不一致。
- 全量后端2117 passed、87 skipped、1 warning；Web 472 passed；桌面 Node 70 passed；Electron fixture 42 checks。种子专项已包含在后端测试中，不重复累计；跳过项不计通过。
- 完整冻结程序在独立 installation-v2 根首次初始化成功，种子无 WAL 清单漂移；之后仅将隔离测试库换为已审核公开种子，未操作真实业务库。
- 浏览器以 http://192.168.130.2:18866/#integration/tasks 访问完整成品：登录成功，原深链接保持，显示12条任务；新建任务、来源、目标窗口正确生成标识，取消退出正常，未保存或发布业务配置；首页显示新定位和监控卡片，无浏览器控制台错误。
- 这是本机浏览器通过实际 LAN 网卡IP进行 HTTP 验证，不是第二台物理电脑跨机验收；不代表防火墙和网络路径已验证。真实 NX / 钉钉 / 金蝶写入仍未执行。
- 候选携带所选 sqlite.db 配置快照，2来源、2目标、12集成任务等配置数量保持。此为私有升级候选，禁止整体作为公开包上传。
- 本轮两个临时浏览器页已关闭；隔离服务正常停止（runtime-stop.json: stopped）；18866和5188端口均无监听，两个测试会话退出码0。未关闭Codex或其他用户程序。
- 成品截图、最终DOM与环境验证位于 backend/dist/evidence/product-lan-20261204；构建及完整测试日志位于 backend/dist/evidence/lan-save-20261204/product-build-output.txt。

### 已知后续文案项

首页状态数据仍含“系统设置”模块卡片/旧入口和“本机运行时”表述，本轮未验证该旧入口实际路由，不宣称全站所有历史文案已清理。后续需按主机设置归GUI的既定边界整理卡片，不恢复Web可编辑设置入口。
