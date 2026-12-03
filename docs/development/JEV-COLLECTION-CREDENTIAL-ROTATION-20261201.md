# 采集凭据轮换与修订审计（2026-12-01）

## 已实现边界

本阶段实现 R2 凭据独立轮换，不开放已发布资源的普通身份编辑，不改变 JWT/GUI，不调用真实钉钉，不更换正式数据根。

- 应用AppSecret、MSSQL/MySQL密码、带账号MQTT密码独立轮换；SQLite/匿名Broker无轮换按钮。
- 固定连接身份：AppKey、主机、端口、用户名、库名、TLS与证书等不能随轮换改变。
- 两次输入新凭据、固定原因选择、明确确认；保留密码空格，拒绝全空/控制字符；不写自由备注以避免把秘密放入审计。
- 轮换不验证网络、不启用计划、不启动/重连任务、不修改历史发布、水位、会话或已采集数据。
- 同一核心 CAS 原子替换受保护密文并追加审计；全局配置修订与资源修订双重校验。失败保持旧密文与审计不变。

## 门禁

持有采集维护互斥，拒绝运行、排队、停止中、旧考勤计划运行或引用任务计划启用。维护期间新启动、发布、普通编辑、旧考勤和受控来源探测不能穿透。

未完成交接的旧考勤导入任务不能轮换。历史interrupted记录不永久锁死：界面列出记录ID，管理员必须明确确认已核对原运行/目标数据；审计记确认的ID，但不修改原运行、不重投。错误/取消都有返回。

## 审计与执行快照

- 核心collection-workspace-v1新增credential_contract=1、credential_audit；资源新增credential_revision。
- 审计只保留操作者、时间、固定原因、资源标识、旧新资源/凭据修订、影响任务ID、核对中断ID、策略版本，不含明文、旧密文或密码摘要。
- 资源删除后，独立“凭据审计”仍可查；有审计历史的标识不可删除后复用，需使用新标识，避免不同连接混用审计。
- 分页每50项；保留上限10000项，达到上限明确拒绝新增并要求审计归档方案，不静默丢弃旧记录。
- 普通编辑不能覆盖已进入凭据审计的密码；已发布资源普通编辑继续冻结。
- start从一次资源快照构造来源与目标；执行摘要固定configuration_revision/source/target的resource_revision、credential_revision及policy。旧运行明确显示“历史记录未固定凭据修订”，不补造历史。
- 能力标记collection_credential_rotation_v1；受管启动/回滚识别新状态。不支持者拒绝，真实回滚仍需程序和配对配置/身份/数据库快照。

## API

全部管理员JWT保护，Cookie写入仍要求CSRF：
- GET /v1/collection/resources/{kind}/{id}/credentials?history_offset=0
- POST /v1/collection/resources/{kind}/{id}/credentials/rotate
- GET /v1/collection/credential-audit?kind=applications&offset=0

kind为applications/targets/brokers/databases。写入只允许expected_revision、resource_revision、secret、secret_confirmation、reason、confirm、acknowledged_run_ids。

## 验证分层

1. 本机专项：85项（凭据/资源/执行/所有权/数据库管理/打包），前端361项、ESLint/Vite通过。
2. 真实本机外部专项3项：SQL Server2019/MySQL8随机SELECT账号旧密码失效→JEV轮换→新连接成功；真实临时Mosquitto账号同链路成功。仅改随机测试账号/临时密码文件，未改sa/root/业务账号密码；结束删除随机库/账号、停止精确Broker子进程。
3. credential-ui：真实Web+源码Runtime，合成应用、明确合成中断记录。确认/取消、双输入、眼睛、历史中断核对、计划门禁、CAS409、失败清空输入、返回通过；没有真实DingTalk调用。
4. 首次480px审计表格横向溢出，证据保留；修复后clientWidth=scrollWidth=445。
5. credential-ui-final：新源码实例补验数据库配置轮换、删除后的独立审计及480px布局；UI数据库传输合成，不当作真实外库E2E。两个实例都通过ui-done显式正常收尾，不关闭Codex/浏览器。
6. 最终全量构建、打包Runtime、数据保全与回滚身份见候选验收页后续条目，未完成时不得引用阶段测试代替。

证据根 backend/dist/evidence/collection-20261201：credentials-real-external.log、credentials-frontend-final.log、credential-ui、credential-ui-final、credential-ui-observations.json、candidate-build-credentials.log。

## 不扩大的结论

新密码保存成功不是连通成功；连接测试仍单独发起。真实钉钉/NX、生产MQTT、MSSQL2012、跨主机身份迁移不由本轮证明。Windows DPAPI凭据保全不等于任意Linux机器可解密。
