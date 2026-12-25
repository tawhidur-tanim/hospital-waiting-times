-- Loads small test files into March 2030, which has no real data.
USE HospitalWaits;
GO
CREATE OR ALTER PROCEDURE #expect @file NVARCHAR(100), @status VARCHAR(10), @waiting INT, @reason NVARCHAR(200) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @path NVARCHAR(260) = CONCAT(N'$(TestFolder)/', @file), @got VARCHAR(10), @got_reason NVARCHAR(2000), @message NVARCHAR(4000);
    BEGIN TRY
        EXEC etl.load_month 203003, @path;
    END TRY
    BEGIN CATCH
    END CATCH;
    SELECT TOP (1) @got = status, @got_reason = error_message FROM etl.load_file ORDER BY load_id DESC;
    DECLARE @now INT = (SELECT COALESCE(SUM(pathways), 0) FROM dw.fact_pathways WHERE month_key = 203003 AND pathway_type_key = 1);
    SET @message = CONCAT(@file, ': expected ', @status, ' and ', @waiting, ' waiting, got ', @got, ' and ', @now, '.');
    IF @got <> @status OR @now <> @waiting THROW 50110, @message, 1;
    -- A file with one thing wrong could still be refused by a different check.
    IF COALESCE(@got_reason, '') <> COALESCE(@reason, '')
    BEGIN
        SET @message = CONCAT(@file, ' was refused for the wrong reason: ', @got_reason);
        THROW 50111, @message, 1;
    END;
    PRINT CONCAT(@file, ' ', LOWER(@got), ' as expected.');
END;
GO
EXEC #expect 'wrong-month.csv',    'Refused', 0, 'The file is for a different month.';
EXEC #expect 'good.csv',           'Loaded',  19100;
EXEC #expect 'good.csv',           'Skipped', 19100;   -- the same file again
EXEC #expect 'wrong-total.csv',    'Refused', 19100, 'The weekly counts do not add up to the totals in the file.';   -- still the figures from good.csv
EXEC #expect 'same-row-twice.csv', 'Refused', 19100, 'The file has the same row twice.';
EXEC #expect 'revised.csv',        'Loaded',  19105;
GO
DELETE dw.fact_pathways WHERE month_key = 203003;
DELETE etl.load_file WHERE month_key = 203003;
DROP PROCEDURE #expect;
PRINT 'All checks passed.';
GO
