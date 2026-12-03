-- JEV DingTalk acceptance: aggregate-only, read-only; no DDL/DML or raw personnel output.
-- Run only in the operator-approved SQL Server target with a SELECT-only account.
-- Intended for SQL Server 2012+ syntax. A 2019 test does not certify a 2012 host.
-- Fill parameters locally after approving the application and date scope.
SET NOCOUNT ON;
DECLARE @sourceNamespace nvarchar(160) = NULL;
DECLARE @workDateFromMs bigint = NULL;
DECLARE @workDateToExclusiveMs bigint = NULL;

IF @sourceNamespace IS NULL OR LEN(@sourceNamespace) = 0
   OR @workDateFromMs IS NULL OR @workDateToExclusiveMs IS NULL
   OR @workDateFromMs >= @workDateToExclusiveMs
BEGIN
    RAISERROR('Fill the approved namespace and millisecond date bounds before running.',16,1);
    RETURN;
END;

-- Use the source's raw workDate milliseconds. Do not convert ms to seconds or
-- silently substitute userCheckTime: those represent different business fields.
SELECT COUNT_BIG(*) AS rows_in_window,
       COUNT_BIG(DISTINCT [recordKey]) AS distinct_record_keys,
       COUNT_BIG(DISTINCT [userId]) AS distinct_people,
       MIN([workDate]) AS min_work_date_ms,
       MAX([workDate]) AS max_work_date_ms,
       MIN([collectedAt]) AS first_collected_at,
       MAX([updatedAt]) AS last_updated_at
FROM [JEV_SC].[dbo].[DingDingAttendanceRecordTable]
WHERE [sourceNamespace] = @sourceNamespace
  AND [workDate] >= @workDateFromMs
  AND [workDate] < @workDateToExclusiveMs;

-- Count contract anomalies separately: window filtering would hide NULL workDate.
-- Null business timestamps need operator review, not automatic deletion/repair.
SELECT COUNT_BIG(*) AS rows_requiring_contract_review
FROM [JEV_SC].[dbo].[DingDingAttendanceRecordTable]
WHERE [sourceNamespace] = @sourceNamespace
  AND ([recordKey] IS NULL OR [userId] IS NULL OR LEN([userId]) = 0
       OR [workDate] IS NULL OR [payloadJson] IS NULL);

-- Structure only: no payload or personal values are returned.
SELECT [COLUMN_NAME], [DATA_TYPE], [IS_NULLABLE], [CHARACTER_MAXIMUM_LENGTH]
FROM [JEV_SC].[INFORMATION_SCHEMA].[COLUMNS]
WHERE [TABLE_SCHEMA] = 'dbo' AND [TABLE_NAME] = 'DingDingAttendanceRecordTable'
ORDER BY [ORDINAL_POSITION];
