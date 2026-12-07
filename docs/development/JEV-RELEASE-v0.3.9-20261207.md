# JEV 0.3.9 发布记录（2026-12-07）

## 范围与版本

用户要求整理本地Git、提交远程、发布新版，并确保最新已回归的任务配置随sqlite.db交付。本次从远程当前v0.3.8递增为v0.3.9，不覆盖旧tag、不重写历史、不删除用户未提交成果。

包含近期集成目标字段权威/分类、NX表达式、任务列表/草稿/发布、单位关联、真实回归工具、登录/局域网及公共UI反馈修复；新增集成任务级技能和生产入库/销售出库只读探测报告。不把仅探测的新业务声明为已完成。

## 数据基线（禁止旧库回退）

- 正式数据来源：release-20261205-183412。选定前已与本轮13个样本全部通过的隔离回归配置逐项比较13条任务的版本、mappings、joins、filters、source_entities、target_actions、target_type，全部相同。
- 隔离回归库只用于证明配置与真实操作，不作为发布库：其中的临时JEV_REG连接、测试身份和启用状态不能带入正式候选。
- 新私有候选由正式快照构建，使用PreserveTaskConfiguration；公开portable和remote均携最新脱敏sqlite.db及同源initial-data种子。
- 公开种子保留13条集成任务、2条暂存任务、2来源、3目标、1采集任务等配置；秘密/连接绑定/历史移除，任务需重新绑定、确认并发布。不省略库、不用旧空库。
- 新增integration-maintenance仅作为已审计历史命名空间排除；未知命名空间仍阻止公开导出。增补测试保证维护审计被清除而最新任务版本/筛选/映射/关联不丢失。
- 现有安装升级保持原用户数据；不以公开新种子自动覆盖。此策略与全新安装获得最新模板不是一回事。

## Git与技能

- 不执行git reset --hard、git clean或强推。测试夹具整理到frontend/tests/fixtures；清除已确认空白问题；私有资料继续忽略。
- 新增skills/jev-integration-tasks，仓库为权威、副本安装到本机skills。核心规则跨目标通用，金蝶作为协议参考分层。凭据/账套/样本不进入技能。
- 原始探测与回归证据在backend/dist/evidence/v0.3.9-release及对应批次目录，公开文档去除真实地址和账套绑定。

## 门禁与结果

### 本地构建与成品验收

- release-id：`release-20261207-164045`；产品版本0.3.9；源码提交`f6def7c08c700a22192f13de7a9c3d7cf6f76337`，构建时工作树clean。
- SOURCE hash：`a32ca18564df97e42a26c5496f61a99e318a3f3be8864eacda98b7c75a3f1754`。
- 后端：2563通过、87条件跳过、1弃用警告；另以真实本机MSSQL/MySQL执行当前14个外库相关测试文件，196通过、0跳过。后者与全量存在重叠，不累加成独立总数；临时凭据删除、数据库清单前后不变。
- 前端546通过；Electron逻辑75通过；桌面隔离交互60检查通过，切换p95=9ms；Bootstrap43通过。
- 新私有候选24条配置与正式快照逐项完全相同，含13条集成任务的全部映射/关联/筛选/版本/草稿。公开成品24条脱敏配置与预审脱敏基线完全相同。
- 6组件重组与完整包389个文件逐一SHA256一致，388条内置校验通过；根sqlite.db与initial-data同源；首次安装配置相等；升级和回滚保持用户数据库；重复初始化被拒绝。
- 冻结Runtime隔离18866端口10项检查通过：模块参数保存/CAS、env不漂移、用户名密码JWT、13任务加载、退役设置410、固定采集路由、未知状态拒绝、前端服务。正常停服且端口释放，没有重新投递真实业务。
- 成品未签名，不能声称已完成代码签名或最终NX业务验收。

### 发布产物

- 私有候选：`backend/dist/candidates/release-20261207-164045/jev-workspace`，仅本机保留完整正式连接配置，不上传。
- 完整包：`backend/dist/release-20261207-164045/release-20261207-164045-portable.zip`，286113012字节。
- 远程资产：`backend/dist/release-20261207-164045-remote`，11项，完整包及校验、下载器、清单及校验、6组件。
- 完整包SHA256：`29ae667f654cf6a6a7a98d9dcfbdb0ed9acea53c6aaf8526e0de0be8bfec6915`。
- 公开sqlite.db SHA256：`ab7c9a2b4e7e41b4637e3f2323938a2af3d5eb9f7ec70cd634518c4d858ef99c`；历史0、凭据0，不因脱敏丢弃最新任务配置。

### 远端发布

- GitHub正式发布：`https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/tag/v0.3.9`；标题`JEV 0.3.9`，非草稿、非预发布，已设为Latest。
- 发布时间：2026-12-07 16:55:05（Asia/Shanghai）。tag v0.3.9精确指向源码提交f6def7c；验收文档随后追加，不冒充重编译。
- 11项远端资产的大小与GitHub SHA256 digest全部等于本地已审计资产。先draft上传并核验，再公开为Latest。
- 无认证从latest入口取得0.3.9清单，并下载Bootstrap、完整portable及core组件：SHA256全部一致。下载包内sqlite.db摘要仍为上述脱敏基线，13任务完整，initial-data逻辑内容相同。
- 网络与验收记录：首次单流下载在本机链路停滞，改用匿名HTTP Range逐段验证后重组成完整包并核对全文件SHA256。辅助脚本起初错误要求两个SQLite文件逐字节一致，已改为逻辑内容一致（SQLite页布局可不同），原失败日志保留；既有本地交付门禁原本即检查逻辑一致。
- 原正式sqlite.db发布前后SHA256未变；没有替换用户正在使用的数据库，没有启动残留服务。远端Git与Release发布完成，历史tag和Release未删除。
- 私有核验：`backend/dist/evidence/v0.3.9-release/`下`uploaded-asset-verification.json`、`remote-latest.json`、`anonymous-download-report.json`、`built-database-parity.json`、`delivery/report.json`、`frozen/report.json`、`external-cleanup.json`。
