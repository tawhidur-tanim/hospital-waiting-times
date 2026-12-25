-- Southampton's figures. check_from_csv.py works them out separately from the CSV files.
USE HospitalWaits;
GO
SET NOCOUNT ON;
DECLARE @expected TABLE (month_key INT, specialty_code VARCHAR(10), waiting INT, within_18_weeks INT, over_52_weeks INT, new_pathways INT, treated INT);
INSERT @expected VALUES
    (202104, 'C_130', 5982, 3606, 504, 1456, 1066),
    (202104, 'C_400', 2055, 1764, 21, 746, 475),
    (202104, 'C_999', 37613, 25009, 3108, 10632, 9655),
    (202409, 'C_130', 6075, 4169, 141, 1700, 1611),
    (202409, 'C_400', 5055, 2946, 68, 1156, 1150),
    (202409, 'C_999', 59653, 37803, 1144, 14608, 13951),
    (202509, 'C_130', 6151, 4409, 49, 1931, 1749),
    (202509, 'C_400', 5520, 3358, 0, 1448, 1128),
    (202509, 'C_999', 63160, 38537, 1956, 15727, 14766),
    (202603, 'C_130', 6648, 4803, 9, 2123, 1905),
    (202603, 'C_400', 5554, 3085, 34, 1433, 1481),
    (202603, 'C_999', 59683, 37901, 1166, 16818, 17658),
    (202609, 'C_130', 7286, 4864, 121, 2097, 1768),
    (202609, 'C_400', 6423, 3803, 214, 1589, 1182),
    (202609, 'C_999', 64802, 41454, 1680, 17374, 16232);
IF EXISTS (SELECT month_key, specialty_code, waiting, within_18_weeks, over_52_weeks, new_pathways, treated FROM @expected
           EXCEPT
           SELECT month_key, specialty_code, waiting, within_18_weeks, over_52_weeks, new_pathways, treated FROM report.trust_month WHERE provider_code = 'RHM')
    THROW 50101, 'The Southampton figures do not match the ones worked out separately.', 1;

-- C_999 must be the sum of the other specialties.
IF EXISTS (SELECT 1 FROM report.trust_month GROUP BY month_key, provider_code
           HAVING SUM(IIF(specialty_code = 'C_999', waiting, 0)) <> SUM(IIF(specialty_code = 'C_999', 0, waiting))
               OR SUM(IIF(specialty_code = 'C_999', treated, 0)) <> SUM(IIF(specialty_code = 'C_999', 0, treated)))
    THROW 50102, 'A trust total does not match its specialties.', 1;

-- Only the last try for each month counts, so a file that was refused and then fixed is fine.
IF EXISTS (SELECT 1 FROM etl.load_file WHERE status = 'Refused' AND load_id IN (SELECT MAX(load_id) FROM etl.load_file GROUP BY month_key))
    THROW 50103, 'A monthly file was refused. See etl.load_file.', 1;

-- A missing file is skipped without an error. data/files.csv lists 64 months, so raise this number when you add one.
IF (SELECT COUNT(DISTINCT month_key) FROM etl.load_file WHERE status = 'Loaded') < 64 THROW 50105, 'Some months are missing. Check the data folder.', 1;

-- The big table was about four times the size when parts of it weren't compressed.
IF EXISTS (SELECT 1 FROM sys.dm_db_column_store_row_group_physical_stats
           WHERE object_id = OBJECT_ID('dw.fact_pathways') AND state_desc IN ('OPEN', 'CLOSED') AND total_rows > 0)
    THROW 50104, 'Part of dw.fact_pathways is not compressed.', 1;
PRINT 'Figures checked.';
GO
