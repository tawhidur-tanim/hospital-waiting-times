USE HospitalWaits;
GO
-- Adds new organisations and specialties.
CREATE OR ALTER PROCEDURE etl.add_names
AS
BEGIN
    SET NOCOUNT ON;
    INSERT dw.dim_provider (provider_code, provider_name)
    SELECT provider_code, COALESCE(MAX(provider_name), provider_code) FROM staging.rtt_file AS n
    WHERE NOT EXISTS (SELECT 1 FROM dw.dim_provider AS d WHERE d.provider_code = n.provider_code) GROUP BY provider_code;

    INSERT dw.dim_commissioner (commissioner_code, commissioner_name)
    SELECT commissioner_code, COALESCE(MAX(commissioner_name), commissioner_code) FROM staging.rtt_file AS n
    WHERE NOT EXISTS (SELECT 1 FROM dw.dim_commissioner AS d WHERE d.commissioner_code = n.commissioner_code) GROUP BY commissioner_code;

    INSERT dw.dim_specialty (specialty_code, specialty_name)
    SELECT DISTINCT specialty_code, REPLACE(REPLACE(REPLACE(specialty_name, ' Service', ''), 'Other - ', 'Other '), 'Total', 'All specialties')
    FROM staging.rtt_file AS n WHERE NOT EXISTS (SELECT 1 FROM dw.dim_specialty AS d WHERE d.specialty_code = n.specialty_code);
END;
GO
-- Organisations change their names. This keeps the newest one, so it does nothing when an older month is loaded again.
CREATE OR ALTER PROCEDURE etl.update_names @month_key INT
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM etl.load_file WHERE status = 'Loaded' AND month_key > @month_key) RETURN;
    UPDATE d SET provider_name = n.name
    FROM dw.dim_provider AS d
    JOIN (SELECT provider_code, MAX(provider_name) AS name FROM staging.rtt_file GROUP BY provider_code) AS n ON n.provider_code = d.provider_code
    WHERE d.provider_name <> n.name;
    UPDATE d SET commissioner_name = n.name
    FROM dw.dim_commissioner AS d
    JOIN (SELECT commissioner_code, MAX(commissioner_name) AS name FROM staging.rtt_file GROUP BY commissioner_code) AS n ON n.commissioner_code = d.commissioner_code
    WHERE d.commissioner_name <> n.name;
END;
GO
-- Loads one monthly file. The month is built and checked to one side, then swapped in, so a report never sees half a month.
-- A file that has already been loaded is skipped. A revised file replaces the month.
CREATE OR ALTER PROCEDURE etl.load_month @month_key INT, @file NVARCHAR(260)
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;
    DECLARE @id INT, @sql NVARCHAR(MAX), @hash BINARY(32), @partition INT = $PARTITION.by_month(@month_key), @message NVARCHAR(2000);
    DECLARE @path NVARCHAR(600) = N'N''' + REPLACE(@file, '''', '''''') + N'''';
    INSERT etl.load_file (month_key, file_name) VALUES (@month_key, @file);
    SET @id = SCOPE_IDENTITY();
    BEGIN TRY
        SET @sql = N'SELECT @h = HASHBYTES(''SHA2_256'', BulkColumn) FROM OPENROWSET(BULK ' + @path + N', SINGLE_BLOB) AS f;';
        EXEC sys.sp_executesql @sql, N'@h BINARY(32) OUTPUT', @h = @hash OUTPUT;
        IF @hash = (SELECT TOP (1) file_hash FROM etl.load_file WHERE month_key = @month_key AND status = 'Loaded' ORDER BY load_id DESC)
        BEGIN
            UPDATE etl.load_file SET status = 'Skipped', file_hash = @hash, finished_at = SYSDATETIME() WHERE load_id = @id;
            RETURN;
        END;

        TRUNCATE TABLE staging.rtt_file;
        SET @sql = N'BULK INSERT staging.rtt_file FROM ' + @path
                 + N' WITH (FORMAT = ''CSV'', FIRSTROW = 2, ROWTERMINATOR = ''0x0a'', TABLOCK);';
        EXEC sys.sp_executesql @sql;
        DECLARE @file_rows INT = (SELECT COUNT(*) FROM staging.rtt_file);
        -- Some files end their lines the Windows way, which leaves a carriage return on the last column.
        UPDATE staging.rtt_file SET total_all = REPLACE(total_all, CHAR(13), '') WHERE total_all LIKE '%' + CHAR(13);

        IF @file_rows = 0 THROW 50001, 'The file has no rows.', 1;
        IF EXISTS (SELECT 1 FROM staging.rtt_file
                   WHERE TRY_CONVERT(DATE, '1 ' + REPLACE(REPLACE(period, 'RTT-', ''), '-', ' '), 106) IS NULL
                      OR TRY_CONVERT(DATE, '1 ' + REPLACE(REPLACE(period, 'RTT-', ''), '-', ' '), 106) <> DATEFROMPARTS(@month_key / 100, @month_key % 100, 1))
            THROW 50002, 'The file is for a different month.', 1;
        IF EXISTS (SELECT 1 FROM staging.rtt_file AS r WHERE NOT EXISTS (SELECT 1 FROM dw.dim_pathway_type AS t WHERE t.file_code = r.part_type))
            THROW 50003, 'The file has a part type this load does not know.', 1;
        IF EXISTS (SELECT 1 FROM staging.rtt_file GROUP BY provider_code, commissioner_code, part_type, specialty_code HAVING COUNT(*) > 1)
            THROW 50004, 'The file has the same row twice.', 1;

        EXEC etl.add_names;

        -- Turn the 105 weekly columns into rows. The specialty total (C_999) is left out here and used as a check below.
        TRUNCATE TABLE dw.fact_pathways_new;
        DECLARE @columns NVARCHAR(MAX) =
            (SELECT STRING_AGG(CAST(CONCAT('(', n, ', r.w', n, ')') AS NVARCHAR(MAX)), ', ')
             FROM (SELECT TOP (105) ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) - 1 AS n FROM sys.all_objects) AS x);
        SET @sql = N'
            INSERT dw.fact_pathways_new WITH (TABLOCK)
            SELECT @month_key, p.provider_key, c.commissioner_key, s.specialty_key, t.pathway_type_key, w.weeks_waited, CAST(w.pathways AS INT)
            FROM staging.rtt_file AS r
            JOIN dw.dim_provider     AS p ON p.provider_code = r.provider_code
            JOIN dw.dim_commissioner AS c ON c.commissioner_code = r.commissioner_code
            JOIN dw.dim_specialty    AS s ON s.specialty_code = r.specialty_code
            JOIN dw.dim_pathway_type AS t ON t.file_code = r.part_type
            CROSS APPLY (VALUES ' + @columns + N',
                                (NULL, IIF(r.part_type = ''Part_3'', r.total_all, r.unknown_start))) AS w (weeks_waited, pathways)
            WHERE r.specialty_code <> ''C_999'' AND w.pathways <> ''0'' AND w.pathways <> ''''
            OPTION (MAXDOP 4);';   -- SQL Server only compresses parts of 102,400 rows or more. Split between more cores, a month falls below that.
        EXEC sys.sp_executesql @sql, N'@month_key INT', @month_key;
        DECLARE @fact_rows INT = @@ROWCOUNT;
        ALTER INDEX cci_fact_pathways_new ON dw.fact_pathways_new REORGANIZE PARTITION = @partition WITH (COMPRESS_ALL_ROW_GROUPS = ON);   -- compresses anything left over

        -- Every provider, commissioner and part must add up to the total row in the file.
        IF EXISTS (
            SELECT 1
            FROM (SELECT p.provider_key, c.commissioner_key, t.pathway_type_key, CAST(r.total_all AS INT) AS pathways
                  FROM staging.rtt_file AS r
                  JOIN dw.dim_provider AS p ON p.provider_code = r.provider_code
                  JOIN dw.dim_commissioner AS c ON c.commissioner_code = r.commissioner_code
                  JOIN dw.dim_pathway_type AS t ON t.file_code = r.part_type
                  WHERE r.specialty_code = 'C_999' AND CAST(r.total_all AS INT) <> 0) AS f
            FULL JOIN (SELECT provider_key, commissioner_key, pathway_type_key, SUM(pathways) AS pathways
                       FROM dw.fact_pathways_new GROUP BY provider_key, commissioner_key, pathway_type_key) AS n
              ON n.provider_key = f.provider_key AND n.commissioner_key = f.commissioner_key AND n.pathway_type_key = f.pathway_type_key
            WHERE f.pathways <> n.pathways OR f.pathways IS NULL OR n.pathways IS NULL)
            THROW 50005, 'The weekly counts do not add up to the totals in the file.', 1;

        BEGIN TRANSACTION;
        TRUNCATE TABLE dw.fact_pathways WITH (PARTITIONS (@partition));
        ALTER TABLE dw.fact_pathways_new SWITCH PARTITION @partition TO dw.fact_pathways PARTITION @partition;
        UPDATE etl.load_file SET status = 'Loaded', file_hash = @hash, file_rows = @file_rows, fact_rows = @fact_rows, finished_at = SYSDATETIME(),
               waiting = (SELECT SUM(pathways) FROM dw.fact_pathways WHERE month_key = @month_key AND pathway_type_key = 1)
        WHERE load_id = @id;
        EXEC etl.update_names @month_key;
        COMMIT;
    END TRY
    BEGIN CATCH
        SET @message = ERROR_MESSAGE();
        IF @@TRANCOUNT > 0 ROLLBACK;
        UPDATE etl.load_file SET status = 'Refused', finished_at = SYSDATETIME(), error_message = @message WHERE load_id = @id;
        THROW;
    END CATCH;
END;
GO
