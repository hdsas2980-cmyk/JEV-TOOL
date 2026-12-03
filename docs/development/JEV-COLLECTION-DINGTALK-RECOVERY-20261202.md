# 钉钉令牌恢复、结构化失败与完整窗口保护（2026-12-02）

## 原需求与查实缺口

对应R2 P1的token过期、权限不足、分页、限流与错误可见要求。本轮不是新增业务流程，也不修改NX固定读表契约。

1. 客户端只按本地TTL刷新token；平台提前拒绝缓存token后不能恢复。
2. _is_rate_limited通过errmsg字符串匹配，且把88本身认作限流；权限拒绝可能反复请求，错误文案变化也会影响判断。
3. 正式考勤读取用or []把部分异常响应变成空页，并过滤非对象行；人员分页缺失next_cursor时静默结束。可能把不完整窗口报告为成功。
4. CollectionService对这几种失败只有同一段通用提示，无法区分可操作原因。

## 官方依据（本次只读核对）

- 旧版服务端错误码页：https://open.dingtalk.com/document/orgapp/server-api-error-codes-1
- 限流说明：https://open.dingtalk.com/document/orgapp/how-to-process-api-throttling-on-the-dingtalk-server
- 页面正文由官方页面引用的app.js中的YCKj模块生成以下公共正文地址，本次正文抓取成功：
  - https://icms-document.oss-cn-beijing.aliyuncs.com/zh-CN/dingtalk/orgapp/topics/server-api-error-codes-1.html
  - https://icms-document.oss-cn-beijing.aliyuncs.com/zh-CN/dingtalk/orgapp/topics/how-to-process-api-throttling-on-the-dingtalk-server.html
- 官方页面在本机浏览器只加载出框架，未把空白页面冒充正文核验。最终语义来自上述正文：应按errcode而非errmsg分支；88需进一步识别sub_code/subCode；40014/42001属于令牌问题，60011属于权限，90018/90002为QPS相关，90020为额度问题；40001在获取token与调用数据接口时需区分阶段。

仅使用已核实旧版数值码，不声称覆盖所有新版接口或所有平台错误。无真实凭据外发。

## 已实施

### 令牌恢复

- 对四个已存在的只读接口，发现结构化令牌失效错误时，最多刷新一次并重试相同参数、相同页；不从头重采整个窗口。
- 未知或未来写接口不进入该刷新重放分支。
- 本地显式测试token不使用AppSecret切换身份；预览明确禁用刷新，维持两次请求的预算。
- 锁内比较失效token，避免并发失败请求清除另一请求已更新的token。
- TTL提前刷新保留；新token响应类型和有效期先校验，错误不进入考勤请求。
- 上轮协作取消覆盖刷新前和每次传输边界，不因恢复逻辑扩大取消后的网络请求。

### 重试与错误展示

- 新errors.py仅按数字错误码/子码分类，原始errmsg/sub_msg不参与重试，也不写入运行摘要。
- 权限、鉴权、额度、未知错误立即失败；识别出的短期限流有限退避，系统繁忙最多三次重试。HTTP429归类限流；其他HTTP/网络/解码失败分别提示。
- 执行记录保存固定中文操作提示、内部dingtalk_*分类及有界数字平台码，不保存token、密码、人员或远端错误正文。
- Web沿用现有执行记录展示和返回逻辑，不加新菜单或新鉴权体系。
- 目标提交成功后的取消不覆盖完成状态，并清除陈旧“等待停止”的运行消息。

### 不完整窗口拒绝

- 考勤响应必须有数组页；非对象行、错误hasMore类型拒绝整次读取，不能静默丢行。
- 空页却声明还有下一页、分页上限、重复/缺失/非法人员游标明确失败。
- 部门/人员响应不再跳过非对象与缺失人员标识；合法大整数游标不受错误码位数限制。
- 本轮维持整窗口读取成功后写入。失败保留目标历史，当前不完整窗口不落库；没有分页提交、自动offset续跑、缓存fallback或自动重放失败任务。

## 验证与范围

- 新test_collection_dingtalk_recovery.py覆盖token单次刷新、并发缓存、TTL、直接测试token、未知写接口、预览限制、结构化88子码、errmsg伪装、重试预算、分页/人员异常、传输脱敏等。
- service测试验证失败分类持久化与重启保留、旧记录不丢失、当前批次不落库、不fallback；preview测试验证失效token也不扩展两次请求预算。
- 最终定向：127后端通过；13前端通过。相关Python文件Ruff通过，上一轮3处I001已在本轮构建冻结前修复。
- 完整构建、包审计、浏览器与停服结果以同日候选验收追加记录为准，未完成前不据定向测试宣称打包通过。
- 所有钉钉响应为合成transport，不证明真实应用权限、平台限额或NX读取。外库/MQTT回归的真机范围独立记录。
- 不改变JWT格式、GUI配置归属、数据库结构或已发布任务；不远程发布，不迁移生产。

## 首轮视觉发现与修复

release-20261202-082928 已通过1512后端/368前端/142GUI完整构建，但真实浏览器发现执行记录“结果”列继承通用单行省略样式，处理建议被截断，不能作为最终视觉交付。

证据：backend/dist/evidence/collection-20261202/dingtalk-recovery-ui/runs.png、runs-dom.txt、observations.json（passed=false）。同目录report.json仅证明API/正常停服，ui_done不等于视觉通过。

已修改该表专用列宽与结果/时间单元格换行，增加严格数字过滤的平台码展示；不影响其他模块表格。新增前端回归防止重新出现ellipsis及非数字秘密值显示。原始failed截图保留；修复后需新构建、宽窄屏及返回复验，最终结果见候选验收。

## 窄屏复验补记

083743宽屏提示已完整，但480px复验发现app-shell继承900px最小宽度，面板扩张到859px，表内滚动只有67px，结果列无法完整进入视口。证据dingtalk-recovery-ui-fix/observations.json（passed=false）。

进一步限定采集页面父容器min-width，并仅在包含.collection-page时解除窄屏app-shell最小宽度，其他模块保持原样。先用083743后端+新构建源码前端预验：480px视口内表格容器413px、内容900px，可正常横向滚动至完整结果及平台代码，返回任务成功，正常停服。此预验不是最终整包验收。证据dingtalk-recovery-responsive-preflight；最终整包仍需独立复验。

## 构建去重阻塞与修复

085349完整前后端/GUI回归后，版本仓登记失败，build exit=1；不得称该候选纳管成功。定位首个未链接项Runtime/_internal/pwdlib/py.typed，零字节共享对象已有1024链接。不是磁盘不足（现场E盘仍有约349GB可用）。失败staging保留为证据，未删除任何历史版本。

修复为零字节占位文件独立创建，不进入对象硬链接和压实队列；非空文件继续按hash硬链接去重，不回退整包复制。新增版本仓测试模拟空对象link失败，核对空文件独立、完整性可验、压实幂等、非空文件仍共享和版本ID不可覆盖；42项版本仓测试通过。该源码变更需要重新完整构建固定身份，不能用旧源码manifest宣称新包完成。

最终090223：1513/370/142、无skip，完整源码452输入固定，13组打包Runtime加最终视觉实例均正常停止，宽窄屏及返回复验通过；793文件双审计、历史15+1表保全。身份、hash、失败重验记录、剩余门禁见同日候选验收最新附录。
