-- Loads small test files into a month with no real data (March 2030) and checks what the load does with each one.
USE HospitalWaits;
GO
CREATE OR ALTER PROCEDURE #expect @file NVARCHAR(100), @status VARCHAR(10), @waiting INT
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @path NVARCHAR(260) = CONCAT(N'$(TestFolder)/', @file), @got VARCHAR(10), @message NVARCHAR(400);
    BEGIN TRY
        EXEC etl.load_month 203003, @path;
    END TRY
    BEGIN CATCH
    END CATCH;
    SELECT TOP (1) @got = status FROM etl.load_file ORDER BY load_id DESC;
    DECLARE @now INT = (SELECT COALESCE(SUM(pathways), 0) FROM dw.fact_pathways WHERE month_key = 203003 AND pathway_type_key = 1);
    SET @message = CONCAT(@file, ': expected ', @status, ' and ', @waiting, ' waiting, got ', @got, ' and ', @now, '.');
    IF @got <> @status OR @now <> @waiting THROW 50110, @message, 1;
    PRINT CONCAT(@file, ' ', LOWER(@got), ' as expected.');
END;
GO
EXEC #expect 'wrong-month.csv',    'Refused', 0;
EXEC #expect 'good.csv',           'Loaded',  19100;
EXEC #expect 'good.csv',           'Skipped', 19100;   -- the same file again
EXEC #expect 'wrong-total.csv',    'Refused', 19100;   -- the good month must survive a bad file
EXEC #expect 'same-row-twice.csv', 'Refused', 19100;
EXEC #expect 'revised.csv',        'Loaded',  19105;   -- a revised file replaces the month
GO
DELETE dw.fact_pathways WHERE month_key = 203003;
DELETE etl.load_file WHERE month_key = 203003;
DROP PROCEDURE #expect;
PRINT 'All checks passed.';
GO
