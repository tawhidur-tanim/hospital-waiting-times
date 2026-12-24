-- Runs the same question against three designs of the big table: a plain table, the same table with an index made for the question,
-- and the compressed columnstore table the project uses. Not part of run-all.ps1. It can take 15 minutes and needs about 10 GB of free disk.
-- The database files stay bigger afterwards. Run run-all.ps1 again to get the space back.
USE HospitalWaits;
GO
SET NOCOUNT ON;
DROP TABLE IF EXISTS dw.test_plain, dw.test_indexed;
CREATE TABLE dw.test_plain (month_key INT NOT NULL, provider_key SMALLINT NOT NULL, commissioner_key SMALLINT NOT NULL,
    specialty_key TINYINT NOT NULL, pathway_type_key TINYINT NOT NULL, weeks_waited TINYINT NULL, pathways INT NOT NULL);
CREATE TABLE dw.test_indexed (month_key INT NOT NULL, provider_key SMALLINT NOT NULL, commissioner_key SMALLINT NOT NULL,
    specialty_key TINYINT NOT NULL, pathway_type_key TINYINT NOT NULL, weeks_waited TINYINT NULL, pathways INT NOT NULL,
    INDEX ix CLUSTERED (provider_key, pathway_type_key, month_key));
INSERT dw.test_plain   WITH (TABLOCK) SELECT * FROM dw.fact_pathways;
INSERT dw.test_indexed WITH (TABLOCK) SELECT * FROM dw.fact_pathways;
GO
CREATE TABLE #timing (design VARCHAR(20), question VARCHAR(40), run INT, ms INT);
DECLARE @design VARCHAR(20), @table SYSNAME, @run INT, @sql NVARCHAR(MAX), @start DATETIME2, @rows INT;
DECLARE designs CURSOR LOCAL FOR SELECT * FROM (VALUES ('Plain table', 'dw.test_plain'), ('Indexed', 'dw.test_indexed'), ('Columnstore', 'dw.fact_pathways')) AS d (design, name);
OPEN designs;
FETCH NEXT FROM designs INTO @design, @table;
WHILE @@FETCH_STATUS = 0
BEGIN
    SET @run = 0;
    WHILE @run <= 5   -- run 0 only fills the cache and isn't counted
    BEGIN
        -- One trust: share under 18 weeks for each specialty and month.
        SET @sql = N'SELECT month_key, specialty_key, SUM(pathways) AS waiting, SUM(IIF(weeks_waited < 18, pathways, 0)) AS within_18 INTO #r
            FROM ' + @table + N' WHERE pathway_type_key = 1 AND provider_key = (SELECT provider_key FROM dw.dim_provider WHERE provider_code = ''RHM'')
            GROUP BY month_key, specialty_key;';
        SET @start = SYSDATETIME();
        EXEC sys.sp_executesql @sql;
        INSERT #timing VALUES (@design, 'One trust, all months', @run, DATEDIFF(MILLISECOND, @start, SYSDATETIME()));
        -- Every trust: 52-week waits for each month.
        SET @sql = N'SELECT month_key, provider_key, SUM(pathways) AS waiting, SUM(IIF(weeks_waited >= 52, pathways, 0)) AS over_52 INTO #r
            FROM ' + @table + N' WHERE pathway_type_key = 1 GROUP BY month_key, provider_key;';
        SET @start = SYSDATETIME();
        EXEC sys.sp_executesql @sql;
        INSERT #timing VALUES (@design, 'Every trust, all months', @run, DATEDIFF(MILLISECOND, @start, SYSDATETIME()));
        SET @run += 1;
    END;
    FETCH NEXT FROM designs INTO @design, @table;
END;
SELECT DISTINCT design, question, PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY ms) OVER (PARTITION BY design, question) AS median_ms
FROM #timing WHERE run > 0 ORDER BY question, median_ms DESC;
SELECT OBJECT_NAME(object_id) AS table_name, SUM(row_count) AS row_count, SUM(used_page_count) / 128 AS mb
FROM sys.dm_db_partition_stats WHERE object_id IN (OBJECT_ID('dw.test_plain'), OBJECT_ID('dw.test_indexed'), OBJECT_ID('dw.fact_pathways'))
GROUP BY object_id ORDER BY mb DESC;
DROP TABLE dw.test_plain, dw.test_indexed;
GO
