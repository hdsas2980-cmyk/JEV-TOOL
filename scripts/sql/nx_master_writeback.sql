/* Install explicitly in the NX source database, never in JEV or Kingdee.
   SQL Server 2012 syntax. No table creation, source edits or schema migration.
   The caller supplies verified target facts; this procedure is not a business validator.
   Grant EXECUTE only to the approved JEV writeback principal after installation.
   EXECUTE AS OWNER is confined to this database; do not enable TRUSTWORTHY or
   cross-database ownership chaining. No arbitrary SQL is accepted. */
CREATE PROCEDURE dbo.SP_KD_MDB_WriteBack
    @TemplateID int,
    @SourceTable nvarchar(max),
    @RecordID bigint,
    @OrgID nvarchar(max),
    @OrgName nvarchar(max),
    @FID bigint,
    @StatusName nvarchar(max) = NULL,
    @Operation nvarchar(16) = N'auto',
    @TargetExists bit = NULL,
    @OutFlag int OUTPUT,
    @OutMsg nvarchar(256) OUTPUT,
    @SrcCode nvarchar(max) = NULL,
    @SrcName nvarchar(max) = NULL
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
           OR NULLIF(@OrgName,N'') IS NULL OR DATALENGTH(@OrgName)>256
           OR NULLIF(@SourceTable,N'') IS NULL OR DATALENGTH(@SourceTable)>256
           OR DATALENGTH(@StatusName)>256
           OR @Operation IS NULL OR @Operation NOT IN (N'auto',N'insert',N'update',N'save',N'submit',N'audit',N'withdraw',N'unaudit',N'delete')
            THROW 51301,N'回填参数或目标核验事实不完整',1;
        IF @TargetExists=0 AND @Operation<>N'delete'
            THROW 51302,N'目标不存在，不能回填为已保存资料',1;
        IF @Operation=N'delete' AND @TargetExists<>0
            THROW 51303,N'删除结果尚未核验，不改写共享映射',1;
        IF @Operation=N'delete' SET @StatusName=N'已删除';
        IF NOT EXISTS (SELECT 1 FROM dbo.ORGT WHERE orgID=@OrgID)
            THROW 51304,N'NX 中未找到本次组织编码',1;
        -- Optional display snapshots must never change identity or erase a prior label.
        IF DATALENGTH(@SrcCode)>256 OR @SrcCode=N'' SET @SrcCode=NULL;
        IF DATALENGTH(@SrcName)>1024 OR DATALENGTH(@SrcName)>NULLIF(COL_LENGTH(N'dbo.KDShareMapping',N'srcName'),-1)
           OR @SrcName=N'' SET @SrcName=NULL;
        DECLARE @Name nvarchar(128),@MainTable nvarchar(128),@Found int;
        SELECT @Name=t.TemplateName,@MainTable=tt.TableName
          FROM dbo.JU_Template t JOIN dbo.JU_TemplateTable tt ON tt.TemplateID=t.TemplateID
          WHERE t.TemplateID=@TemplateID AND tt.TableType=0 AND tt.TableName=@SourceTable;
        SET @Found=@@ROWCOUNT;
        IF @Found<>1 OR NULLIF(@Name,N'') IS NULL
           OR @MainTable IN (N'KDShareMapping',N'KDShareMappingD',N'ORGT')
           OR OBJECT_ID(N'dbo.'+QUOTENAME(@MainTable),N'U') IS NULL
            THROW 51305,N'来源模板与实体主表不能唯一对应',1;
        DECLARE @User int,@Org int,@SQL nvarchar(max),@HeadRTID int,@HeadCount int,@DetailCount int,
                @Existing nvarchar(128),@Seq int,@RN int,@Changes int=0;
        BEGIN TRANSACTION;
        SELECT @HeadRTID=RTID FROM dbo.KDShareMapping WITH(UPDLOCK,HOLDLOCK) WHERE RecordID=@RecordID;
        SET @HeadCount=@@ROWCOUNT;
        IF @HeadCount>1 OR (@HeadCount=1 AND ISNULL(@HeadRTID,-1)<>@TemplateID)
            THROW 51306,N'共享映射主表的来源模板不一致',1;
        SET @SQL=N'SELECT @u=CreateUser,@o=CreateOrg FROM dbo.'+QUOTENAME(@MainTable)+
                 N' WITH(HOLDLOCK) WHERE RecordID=@r; SET @n=@@ROWCOUNT;';
        EXEC sys.sp_executesql @SQL,N'@r bigint,@u int OUTPUT,@o int OUTPUT,@n int OUTPUT',
             @r=@RecordID,@u=@User OUTPUT,@o=@Org OUTPUT,@n=@Found OUTPUT;
        IF @Found<>1 THROW 51307,N'未找到唯一的 NX 来源主档',1;
        IF @HeadCount=0
            INSERT dbo.KDShareMapping(RecordID,CreateUser,CreateOrg,CreateTime,ReportStatus,LockStatus,RTID,tmp,srcCode,srcName)
            VALUES(@RecordID,@User,@Org,GETDATE(),1,0,@TemplateID,@Name,@SrcCode,@SrcName);
        ELSE
            UPDATE dbo.KDShareMapping SET srcCode=COALESCE(@SrcCode,srcCode),srcName=COALESCE(@SrcName,srcName)
            WHERE RecordID=@RecordID AND
                ((@SrcCode IS NOT NULL AND (srcCode IS NULL OR srcCode COLLATE Latin1_General_100_BIN2<>@SrcCode COLLATE Latin1_General_100_BIN2))
              OR (@SrcName IS NOT NULL AND (srcName IS NULL OR srcName COLLATE Latin1_General_100_BIN2<>@SrcName COLLATE Latin1_General_100_BIN2)));
        SELECT @Existing=kdCode FROM dbo.KDShareMappingD WITH(UPDLOCK,HOLDLOCK)
             WHERE RecordID=@RecordID AND orgID=@OrgID;
        SET @DetailCount=@@ROWCOUNT;
        IF @DetailCount>1 OR (@DetailCount=1 AND NULLIF(@Existing,N'') IS NOT NULL
                            AND @Existing<>CONVERT(nvarchar(128),@FID))
            THROW 51308,N'该组织已有重复或不同内码的映射，不覆盖原结果',1;
        IF @DetailCount=0
        BEGIN
            SELECT @Seq=ISNULL(MAX(Sequence),-1)+1,@RN=ISNULL(MAX(RN),0)+1
              FROM dbo.KDShareMappingD WITH(UPDLOCK,HOLDLOCK) WHERE RecordID=@RecordID;
            INSERT dbo.KDShareMappingD(RecordID,Sequence,RN,orgID,org,kdCode,kdStatus)
            VALUES(@RecordID,@Seq,@RN,@OrgID,@OrgName,CONVERT(nvarchar(128),@FID),@StatusName);
            SET @Changes=1;
        END
        ELSE
        BEGIN
            UPDATE dbo.KDShareMappingD SET org=@OrgName,kdCode=CONVERT(nvarchar(128),@FID),
                kdStatus=CASE WHEN @StatusName IS NULL THEN kdStatus ELSE @StatusName END
            WHERE RecordID=@RecordID AND orgID=@OrgID
              AND (ISNULL(org,N'') COLLATE Latin1_General_100_BIN2<>@OrgName COLLATE Latin1_General_100_BIN2
                OR ISNULL(kdCode,N'')<>CONVERT(nvarchar(128),@FID)
                OR (@StatusName IS NOT NULL AND
                    (kdStatus IS NULL OR kdStatus COLLATE Latin1_General_100_BIN2<>@StatusName COLLATE Latin1_General_100_BIN2)));
            SET @Changes=@@ROWCOUNT;
        END;
        COMMIT;
        SELECT @OutFlag=1,@OutMsg=N'共享映射回填完成，更新明细 '+CONVERT(nvarchar(10),@Changes);
    END TRY
    BEGIN CATCH
        IF XACT_STATE()<>0 ROLLBACK;
        SELECT @OutFlag=0,@OutMsg=CASE WHEN ERROR_NUMBER() BETWEEN 51301 AND 51308 THEN ERROR_MESSAGE()
            ELSE N'共享映射回填失败，金蝶已完成的业务不会回滚，请检查 NX 数据库后重试' END;
    END CATCH;
END;
