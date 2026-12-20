/* Install explicitly in the authorized NX database only. SQL Server 2012 syntax.
   The caller passes verified target facts and source-key matched entry receipts.
   Does not call Kingdee, parse JSON, change inventory, or change NX ReportStatus.
   EXECUTE AS OWNER stays in this database; no cross-database ownership chain.
   Entry XML: <entries><e key="source-line-key" id="1001" /></entries>. */
CREATE PROCEDURE dbo.SP_KD_MM_WriteBack
    @TemplateID int,
    @SourceTable nvarchar(max),
    @RecordID bigint,
    @OrgID nvarchar(max),
    @FID bigint,
    @StatusName nvarchar(max) = NULL,
    @Operation nvarchar(16) = N'auto',
    @TargetExists bit = NULL,
    @Entries xml = NULL,
    @OutFlag int OUTPUT,
    @OutMsg nvarchar(256) OUTPUT
WITH EXECUTE AS OWNER
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    SELECT @OutFlag=0,@OutMsg=N'回填须在 NX 保存事务提交后独立调用';
    IF @@TRANCOUNT<>0 OR (@@OPTIONS & 2)<>0 RETURN;
    BEGIN TRY
        IF @RecordID IS NULL OR ISNULL(@FID,0)<=0 OR @TargetExists IS NULL
           OR NULLIF(@OrgID,N'') IS NULL OR DATALENGTH(@OrgID)>256
           OR @SourceTable IS NULL OR @SourceTable NOT IN (N'MMPO',N'IO')
           OR DATALENGTH(@StatusName)>256 OR @Operation IS NULL
           OR @Operation NOT IN (N'auto',N'insert',N'update',N'save',N'submit',N'audit',N'withdraw',N'unaudit',N'delete')
            THROW 51401,N'回填参数或目标核验事实不完整',1;
        IF (@TargetExists=0 AND @Operation<>N'delete') OR (@Operation=N'delete' AND @TargetExists<>0)
            THROW 51402,N'目标存在状态与本次操作不符，不回填',1;
        IF @Operation=N'delete' SET @StatusName=N'已删除';
        IF NOT EXISTS(SELECT 1 FROM dbo.ORGT WHERE orgID=@OrgID)
            THROW 51403,N'NX 中未找到本次组织编码',1;
        IF (SELECT COUNT(*) FROM dbo.JU_TemplateTable
            WHERE TemplateID=@TemplateID AND TableType=0 AND TableName=@SourceTable)<>1
            THROW 51404,N'来源模板与实体主表不能唯一对应',1;
        DECLARE @Lines TABLE (SourceKey nvarchar(128) COLLATE Latin1_General_100_BIN2,EntryID bigint);
        IF @Entries IS NOT NULL
        BEGIN
            IF @Entries.exist('/entries')<>1 OR @Entries.value('count(/*)','int')<>1
               OR @Entries.exist('/entries/*[not(self::e)]')=1
               OR @Entries.exist('/entries/e[not(@key) or not(@id)]')=1
                THROW 51405,N'分录回执格式不完整',1;
            IF EXISTS(SELECT 1 FROM @Entries.nodes('/entries/e') n(e)
                      WHERE DATALENGTH(e.value('(@key)[1]','nvarchar(max)'))>256)
                THROW 51405,N'分录来源键超过字段长度',1;
            INSERT @Lines SELECT e.value('(@key)[1]','nvarchar(128)'),e.value('(@id)[1]','bigint')
                FROM @Entries.nodes('/entries/e') n(e);
            IF NOT EXISTS(SELECT 1 FROM @Lines) OR EXISTS(SELECT 1 FROM @Lines WHERE NULLIF(SourceKey,N'') IS NULL OR EntryID<=0)
                OR EXISTS(SELECT SourceKey FROM @Lines GROUP BY SourceKey HAVING COUNT(*)>1)
                OR EXISTS(SELECT EntryID FROM @Lines GROUP BY EntryID HAVING COUNT(*)>1)
                THROW 51405,N'分录来源键或目标内码为空、重复或无效',1;
        END;
        -- Lifecycle calls need not replace entries. Save receipts must include the
        -- complete verified set when supplied, never an index-based partial update.
        DECLARE @HeadCount int,@Old bigint,@LineCount int,@Changes int=0;
        BEGIN TRANSACTION;
        IF @SourceTable=N'MMPO'
        BEGIN
            SELECT @Old=kdCode FROM dbo.MMPO WITH(UPDLOCK,HOLDLOCK)
                WHERE RecordID=@RecordID AND RTID=@TemplateID AND orgID=@OrgID;
            SET @HeadCount=@@ROWCOUNT;
        END
        ELSE
        BEGIN
            SELECT @Old=kdCode FROM dbo.IO WITH(UPDLOCK,HOLDLOCK)
                WHERE RecordID=@RecordID AND RTID=@TemplateID AND orgID=@OrgID;
            SET @HeadCount=@@ROWCOUNT;
        END;
        IF @HeadCount<>1 OR (ISNULL(@Old,0)<>0 AND @Old<>@FID)
            THROW 51406,N'来源单据、模板、组织或原内码不一致',1;
        IF @Entries IS NOT NULL
        BEGIN
            IF @SourceTable=N'MMPO'
            BEGIN
                SELECT @LineCount=COUNT(*) FROM dbo.MMPOD WITH(UPDLOCK,HOLDLOCK) WHERE RecordID=@RecordID;
                IF @LineCount<>(SELECT COUNT(*) FROM @Lines)
                    OR EXISTS(SELECT 1 FROM dbo.MMPOD d LEFT JOIN @Lines l
                        ON CONVERT(nvarchar(128),d.POID) COLLATE Latin1_General_100_BIN2=l.SourceKey
                        AND DATALENGTH(CONVERT(nvarchar(128),d.POID))=DATALENGTH(l.SourceKey)
                        WHERE d.RecordID=@RecordID AND (l.SourceKey IS NULL OR (ISNULL(d.kdEntryID,0)<>0 AND d.kdEntryID<>l.EntryID)))
                    THROW 51407,N'来源明细与已核验回执不一致，不按行位置猜测回填',1;
                UPDATE d SET kdEntryID=l.EntryID FROM dbo.MMPOD d JOIN @Lines l
                    ON CONVERT(nvarchar(128),d.POID) COLLATE Latin1_General_100_BIN2=l.SourceKey
                    WHERE d.RecordID=@RecordID AND (d.kdEntryID IS NULL OR d.kdEntryID<>l.EntryID);
            END
            ELSE
            BEGIN
                SELECT @LineCount=COUNT(*) FROM dbo.IOD WITH(UPDLOCK,HOLDLOCK) WHERE RecordID=@RecordID;
                IF @LineCount<>(SELECT COUNT(*) FROM @Lines)
                    OR EXISTS(SELECT 1 FROM dbo.IOD d LEFT JOIN @Lines l
                        ON CONVERT(nvarchar(128),d.IOID) COLLATE Latin1_General_100_BIN2=l.SourceKey
                        AND DATALENGTH(CONVERT(nvarchar(128),d.IOID))=DATALENGTH(l.SourceKey)
                        WHERE d.RecordID=@RecordID AND (l.SourceKey IS NULL OR (ISNULL(d.kdEntryID,0)<>0 AND d.kdEntryID<>l.EntryID)))
                    THROW 51407,N'来源明细与已核验回执不一致，不按行位置猜测回填',1;
                UPDATE d SET kdEntryID=l.EntryID FROM dbo.IOD d JOIN @Lines l
                    ON CONVERT(nvarchar(128),d.IOID) COLLATE Latin1_General_100_BIN2=l.SourceKey
                    WHERE d.RecordID=@RecordID AND (d.kdEntryID IS NULL OR d.kdEntryID<>l.EntryID);
            END;
            SET @Changes=@@ROWCOUNT;
        END;
        IF @SourceTable=N'MMPO'
            UPDATE dbo.MMPO SET kdCode=@FID,kdStatus=CASE WHEN @StatusName IS NULL THEN kdStatus ELSE @StatusName END
                WHERE RecordID=@RecordID;
        ELSE
            UPDATE dbo.IO SET kdCode=@FID,kdStatus=CASE WHEN @StatusName IS NULL THEN kdStatus ELSE @StatusName END
                WHERE RecordID=@RecordID;
        COMMIT;
        SELECT @OutFlag=1,@OutMsg=N'单据主从回填完成，更新明细 '+CONVERT(nvarchar(10),@Changes);
    END TRY
    BEGIN CATCH
        IF XACT_STATE()<>0 ROLLBACK;
        SELECT @OutFlag=0,@OutMsg=CASE WHEN ERROR_NUMBER() BETWEEN 51401 AND 51407 THEN ERROR_MESSAGE()
            ELSE N'单据回填失败，金蝶已完成的业务不会回滚，请检查 NX 数据库后重试' END;
    END CATCH;
END;
