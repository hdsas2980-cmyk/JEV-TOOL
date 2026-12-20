# NX 回填过程：安装与试点

本目录只提供安装脚本，不自动执行、不自动修改 NX 表结构。过程放在实际来源 NX 库（例如 YP），不是 JEV 库或金蝶库。先在测试库安装并验收。

## 1. 前提

- 保留现有 `KDShareMapping`、`KDShareMappingD`，不迁移 ORGTD，不新建展示视图。
- `KDShareMapping.RecordID` 为唯一主键；`KDShareMappingD` 的非空 `(RecordID, orgID)` 必须唯一。先检查现有结构和重复数据，不通过安装脚本替用户清理数据。
- 主表保留 NX 系统字段：RecordID、CreateUser、CreateOrg、CreateTime、ReportStatus、LockStatus；并有 RTID、tmp、srcCode（nvarchar(128) NULL）、srcName（nvarchar(128) NULL 或已建的 nvarchar(512) NULL）。明细具备 RecordID、Sequence、RN、orgID、org、kdCode、kdStatus。既有字段不由脚本覆盖。
- 采购订单 `MMPO`、采购入库所用 `IO` 具备 `orgID`；`MMPOD/ IOD` 具备 `kdEntryID`。业务明细按 `POID / IOID` 对应，不按 JSON 数组位置对应。
- JEV 组织编码与 NX `ORGT.orgID` 对应；金蝶数据中心号仍属于目标连接，二者不是同一个字段。
- 本阶段业务自动回填启用范围：已验证分录协议的采购订单、采购入库。其它业务单据保持原行为，不将两种表的实验泛化成所有单据验收通过。

## 2. 安装

**2026-12-20 已安装旧版的升级顺序：** 在 NX 模板 303 共享映射主表新增上述两列，核对数据库实体后，备份旧过程定义，将 `nx_master_writeback.sql` 中 `CREATE PROCEDURE` 改为 `ALTER PROCEDURE` 执行，确认新增 `@SrcCode`、`@SrcName`，最后切换 JEV。无需改业务单据过程或外部接口；旧 JEV 可省略两个参数。还原库后须重新核对字段和过程。不要删除或重建共享表。

来源为本次已组装主数据 FNumber/FName（物料组为平铺字段）。它们是展示快照，不用于定位或反向修改主档。缺失、空白、超过实际列宽（编码上限 128，名称上限 512 个 UTF-16 代码单元）时保留对应原值，不截断；新行无值时为 NULL。首次绑定、补回填、常规主数据回填时写入。检查差异不补写历史空列，切勿为补显示字段重发金蝶业务。

1. 备份 NX 测试库。用 SSMS 连接该实例，明确切换到 NX 测试库，执行 `SELECT DB_NAME()` 再确认一次。
2. 检查是否已有同名过程：
   ```sql
   SELECT name FROM sys.procedures
   WHERE name IN (N'SP_KD_MDB_WriteBack', N'SP_KD_MM_WriteBack');
   ```
3. 首次安装依次执行 `nx_master_writeback.sql`、`nx_document_writeback.sql`。两份脚本均为 `CREATE PROCEDURE`；如果同名过程已存在，会停止而不是覆盖。若存在旧实验过程，先备份并核对定义，再由管理员按变更审批将 `CREATE PROCEDURE` 改为 `ALTER PROCEDURE` 安装本版；不要混用旧调用参数。
4. 对 JEV 来源连接使用的数据库用户只额外授予这两支过程的 `EXECUTE`，不要授予业务表 UPDATE/INSERT、db_owner 或服务器管理员权限。语法示例中的用户必须替换为实际数据库用户：
   ```sql
   GRANT EXECUTE ON OBJECT::dbo.SP_KD_MDB_WriteBack TO [实际JEV数据库用户];
   GRANT EXECUTE ON OBJECT::dbo.SP_KD_MM_WriteBack TO [实际JEV数据库用户];
   ```
5. 过程使用本库 `EXECUTE AS OWNER` 完成受限写回。不要开启 TRUSTWORTHY、跨库所有权链，也不要将过程建在 JEV 后跨库写 YP。原来源 SELECT 能力和连接加密策略保持不变。

6. 还原、迁移或重新附加 NX 库后，管理员先在 **NX 库** 进行以下只读检查（不执行过程）。若出现 15517，即使已授予 EXECUTE 也无法进入过程。由 DBA 确认库所有者、备份和影响后，修复库所有者与 dbo 身份映射，再复查。动态 SQL 可能返回 11514 等元数据推断限制，不代表已实测回填成功。
   ```sql
   SELECT DB_NAME() AS db_name, SUSER_SNAME(d.owner_sid) AS db_owner,
          SUSER_SNAME(p.sid) AS dbo_login, CASE WHEN p.sid=d.owner_sid THEN 1 ELSE 0 END AS sid_match
   FROM sys.databases d CROSS JOIN sys.database_principals p WHERE d.database_id=DB_ID() AND p.name=N'dbo';
   SELECT DISTINCT p.name,r.error_number,r.error_message FROM sys.procedures p
   OUTER APPLY sys.dm_exec_describe_first_result_set_for_object(p.object_id,0) r
   WHERE p.schema_id=SCHEMA_ID(N'dbo') AND p.name IN (N'SP_KD_MDB_WriteBack',N'SP_KD_MM_WriteBack');
   ```
   主数据已绑定但回填失败：在“批量核对”中检查对应组织，确认行显示“已绑定，回填未完成”，只勾选相应记录，点“补回填 NX”。不会再次写金蝶；不要重新新增。

## 3. 在 JEV 启用

1. 编辑试点任务，第一步基础设置中勾选“回填 NX 投递结果”。
2. 填写 **NX 来源模板 ID**，即 `JU_Template.TemplateID`（不是 TableID）。例如现场已确认的供应商 113、仓库 101；不能仅凭同名表猜模板。
3. 保存、检查并发布。此配置属于 JEV 任务，不增加 NX 外部接口参数，不要求 NX 模板新增 success 字段。
4. 未勾选的任务不调用过程。只读预览不调用过程。原自动调度/其它入口不能仅凭此勾选视为完成同等验收；本轮验证入口为 NX 固定投递接口。

## 4. NX 请求

- 外部接口新增 `org_codes`：请求体 Body，参数数据类型选择 **表**（Tables=100）。单组织继续传字符串 `org_code`，不要同时传两者。
- 表间公式可以先传 JSON 数组文本，例如 `'["G001","G003"]'`。真实安装库已证明“表”会发出 JSON 数组，“字符”会发出字符串而被 JEV 拒绝。
- 保留 `task_id`、`record_id`（或 business_no）、`operation`；例如首次/日常主数据按任务链投递通常用 `auto`。需要单独删除则显式传 `delete`，同一请求所有组织都执行该动作。
- 本地 DLL 直连实验还确认：ServerHost 已单独填写主机时，MethodName 再带前导 `/` 会拼出 `//g/...` 并导致 404。保持现有正常接口的 URL 配置；不盲目修改已能使用的接口。
- 本次不是 NX 真实模板公式引擎测试；现场还须验证实际公式、IIF、报表保存命令。

## 5. 回填与错误

- 主数据：旧主档 `kdCode` 不作为多账套身份；JEV 保留按来源和账套隔离的可信绑定。过程缺头时补头，以源 RecordID 挂靠；一组织一行，只更新本组织，不重建其它组织行。
- 业务单据：保留主表 kdCode、kdStatus，明细 kdEntryID。分录先经 JEV 来源键/行号/物料证据核验，再以 XML 参数传给 SQL Server，不依赖 SQL JSON 功能。
- 主表状态只反映核验到的金蝶状态，不改 NX ReportStatus、不改仓库流水、库存及业务数量。
- 金蝶成功但本地回填失败：保留金蝶 FID 和执行结果，外部 `success=false`、message 拼接“NX 回填未完成”及处理提示。不冻结任务、不要求登录 JEV 解锁。
- 再次提交主数据 `auto`：仍读最新来源，已完成且未变化的目标不重复 Save，重新尝试本地 upsert。
- 业务单据前次回填未完成：再次触发先核验既有命令并补回填，然后再读当前来源和处理本次请求；不会因 NX 尚无 FID 就重复新增。若数据库仍不可写，本次返回具体错误而不再次写金蝶。
- **试点期间不要在请求等待过程中并发编辑/删换本单明细。** 现有严格行集合匹配会拒绝不一致回执，不会按位置乱填；变更期间的恢复场景仍须专门验收，不能宣称任意并发编辑已支持。
- 删除成功保留内码痕迹、状态标为“已删除”，不删除 NX 业务记录。是否删除 NX 主数据由 NX 命令决定；不要把 HTTP 200 当成功。
- 主数据模板不需要普遍新增子表。若已有映射子表并会随主表存库，必须先确认其为只读显示/临时表或去掉只为旧回执服务的后置存库，避免 NX 把旧画面内容覆盖回数据库。保留原必要的前置保存，181 的库存动作不在本次修改范围。

## 6. 已验证边界

- 本机 SQL Server 15.0.2000.5，Chinese_PRC_CI_AS，兼容级别 100：两过程和 JEV 统一驱动调用链隔离测试通过。测试只复制 YP 的空表结构并填合成数据，临时库已删除。
- 这是 SQL Server 2012 语法范围的实现，但不是在生产 SQL Server 2012 引擎上的验收。生产实例兼容、实际 NX 保存时序、真实金蝶账套结果由后续现场验收确认。

## 批量核对

系统外修正使用「导出结果」，不安装反向改名过程。客户来源 YP.dbo.SDC、模板 110，走共享主数据回填，不需增加主档 kdCode/kdStatus、组织或分录字段。随包客户草稿的传真和备注分别使用 SDC.Fax nvarchar(128) NULL 和 SDC.rem nvarchar(1024) NULL。现场如不维护这两项，请删除对应映射后再预览。
