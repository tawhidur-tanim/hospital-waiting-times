-- Loads every monthly file in the data folder that isn't in the database yet. A refused file is logged and the rest carry on.
USE HospitalWaits;
GO
SET NOCOUNT ON;
DECLARE @month_key INT, @file NVARCHAR(260), @exists INT;
DECLARE months CURSOR LOCAL FAST_FORWARD FOR
    SELECT month_key, CONCAT(N'$(DataFolder)/', LEFT(month_key, 4), N'-', RIGHT(month_key, 2), N'.csv') FROM dw.dim_month ORDER BY month_key;
OPEN months;
FETCH NEXT FROM months INTO @month_key, @file;
WHILE @@FETCH_STATUS = 0
BEGIN
    SET @exists = 0;
    EXEC master.dbo.xp_fileexist @file, @exists OUTPUT;
    IF @exists = 1
    BEGIN TRY
        EXEC etl.load_month @month_key, @file;
    END TRY
    BEGIN CATCH
        PRINT CONCAT('Refused ', @file, ': ', ERROR_MESSAGE());
    END CATCH;
    FETCH NEXT FROM months INTO @month_key, @file;
END;
SELECT status, COUNT(*) AS files, SUM(CAST(file_rows AS BIGINT)) AS file_rows, SUM(CAST(fact_rows AS BIGINT)) AS fact_rows,
       SUM(DATEDIFF(MILLISECOND, started_at, finished_at)) / 1000 AS seconds
FROM etl.load_file GROUP BY status;
GO
