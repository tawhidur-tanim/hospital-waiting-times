USE HospitalWaits;
GO
-- Fills dw.trust_month. The reports read that, because the big table has over 70 million rows.
CREATE OR ALTER PROCEDURE report.refresh
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;
    DECLARE @all TINYINT = (SELECT specialty_key FROM dw.dim_specialty WHERE specialty_code = 'C_999');

    -- The second grouping set has no specialty, which gives the total for the trust (C_999).
    SELECT f.month_key, f.provider_key, COALESCE(f.specialty_key, @all) AS specialty_key, f.weeks_waited, SUM(f.pathways) AS pathways
    INTO #weeks
    FROM dw.fact_pathways AS f
    JOIN dw.dim_provider AS p ON p.provider_key = f.provider_key
    WHERE p.is_nhs_trust = 1 AND f.pathway_type_key = 1
    GROUP BY GROUPING SETS ((f.month_key, f.provider_key, f.specialty_key, f.weeks_waited), (f.month_key, f.provider_key, f.weeks_waited));

    -- For the median and 92nd percentile. They land part way through a week, so I assume the waits are spread evenly over it.
    SELECT month_key, provider_key, specialty_key, weeks_waited, pathways,
           SUM(pathways) OVER (PARTITION BY month_key, provider_key, specialty_key ORDER BY weeks_waited ROWS UNBOUNDED PRECEDING) AS running,
           SUM(pathways) OVER (PARTITION BY month_key, provider_key, specialty_key) AS waiting
    INTO #running
    FROM #weeks;

    SELECT month_key, provider_key, specialty_key, MAX(waiting) AS waiting,
           SUM(IIF(weeks_waited < 18, pathways, 0)) AS within_18_weeks,
           SUM(IIF(weeks_waited >= 52, pathways, 0)) AS over_52_weeks,
           SUM(IIF(weeks_waited >= 65, pathways, 0)) AS over_65_weeks,
           MAX(IIF(running >= 0.5  * waiting AND running - pathways < 0.5  * waiting, weeks_waited + (0.5  * waiting - (running - pathways)) / pathways, NULL)) AS median_weeks,
           MAX(IIF(running >= 0.92 * waiting AND running - pathways < 0.92 * waiting, weeks_waited + (0.92 * waiting - (running - pathways)) / pathways, NULL)) AS p92_weeks
    INTO #waiting
    FROM #running
    GROUP BY month_key, provider_key, specialty_key;

    SELECT f.month_key, f.provider_key, COALESCE(f.specialty_key, @all) AS specialty_key,
           SUM(IIF(f.pathway_type_key = 5, f.pathways, 0)) AS new_pathways, SUM(IIF(f.pathway_type_key IN (3, 4), f.pathways, 0)) AS treated
    INTO #flow
    FROM dw.fact_pathways AS f
    JOIN dw.dim_provider AS p ON p.provider_key = f.provider_key
    WHERE p.is_nhs_trust = 1 AND f.pathway_type_key IN (3, 4, 5)
    GROUP BY GROUPING SETS ((f.month_key, f.provider_key, f.specialty_key), (f.month_key, f.provider_key));

    BEGIN TRANSACTION;
    TRUNCATE TABLE dw.trust_month;
    INSERT dw.trust_month
    SELECT COALESCE(w.month_key, f.month_key), COALESCE(w.provider_key, f.provider_key), COALESCE(w.specialty_key, f.specialty_key),
           COALESCE(w.waiting, 0), COALESCE(w.within_18_weeks, 0), COALESCE(w.over_52_weeks, 0), COALESCE(w.over_65_weeks, 0),
           w.median_weeks, w.p92_weeks, COALESCE(f.new_pathways, 0), COALESCE(f.treated, 0)
    FROM #waiting AS w
    FULL JOIN #flow AS f ON f.month_key = w.month_key AND f.provider_key = w.provider_key AND f.specialty_key = w.specialty_key;
    COMMIT;
END;
GO
CREATE OR ALTER VIEW report.trust_month AS
SELECT m.month_key, m.month_end, p.provider_code, p.provider_name, s.specialty_code, s.specialty_name,
       t.waiting, t.within_18_weeks, t.over_52_weeks, t.over_65_weeks, t.median_weeks, t.p92_weeks, t.new_pathways, t.treated,
       CAST(100.0 * t.within_18_weeks / NULLIF(t.waiting, 0) AS DECIMAL(5,2)) AS within_18_pct,
       CAST(100.0 * t.over_52_weeks   / NULLIF(t.waiting, 0) AS DECIMAL(5,2)) AS over_52_pct,
       -- Some people leave the list without treatment. That isn't published, so work it out from the other figures.
       -- Empty if the month before is missing.
       IIF(DATEDIFF(MONTH, LAG(m.month_end) OVER (PARTITION BY t.provider_key, t.specialty_key ORDER BY t.month_key), m.month_end) = 1,
           LAG(t.waiting) OVER (PARTITION BY t.provider_key, t.specialty_key ORDER BY t.month_key) + t.new_pathways - t.treated - t.waiting, NULL) AS left_another_way
FROM dw.trust_month AS t
JOIN dw.dim_month     AS m ON m.month_key = t.month_key
JOIN dw.dim_provider  AS p ON p.provider_key = t.provider_key
JOIN dw.dim_specialty AS s ON s.specialty_key = t.specialty_key;
GO
-- Compares each month with the usual range (an XmR chart). The latest six months are left out of the range,
-- otherwise a slow change would move the range along with it. 2.66 is the standard XmR number.
CREATE OR ALTER VIEW report.monthly_change AS
WITH figures AS (
    SELECT t.month_key, t.month_end, t.provider_code, t.specialty_code, t.specialty_name, x.measure, x.higher_is_better, x.value
    FROM report.trust_month AS t
    CROSS APPLY (VALUES ('% under 18 weeks',           1,    CAST(t.within_18_pct AS FLOAT)),
                        ('% waiting 52 weeks or more', 0,    CAST(t.over_52_pct AS FLOAT)),
                        ('Waiting',                    0,    CAST(t.waiting AS FLOAT)),
                        ('New pathways',               NULL, CAST(t.new_pathways AS FLOAT)),
                        ('Treated',                    1,    CAST(t.treated AS FLOAT))) AS x (measure, higher_is_better, value)
    WHERE x.value IS NOT NULL
), moves AS (
    SELECT *, ABS(value - LAG(value) OVER (PARTITION BY provider_code, specialty_code, measure ORDER BY month_key)) AS moved
    FROM figures
), ranges AS (
    SELECT *,
           COUNT(moved) OVER (PARTITION BY provider_code, specialty_code, measure ORDER BY month_key ROWS BETWEEN 17 PRECEDING AND 6 PRECEDING) AS months_used,
           AVG(value)   OVER (PARTITION BY provider_code, specialty_code, measure ORDER BY month_key ROWS BETWEEN 17 PRECEDING AND 6 PRECEDING) AS usual,
           AVG(moved)   OVER (PARTITION BY provider_code, specialty_code, measure ORDER BY month_key ROWS BETWEEN 16 PRECEDING AND 6 PRECEDING) AS usual_move,
           MIN(value)   OVER (PARTITION BY provider_code, specialty_code, measure ORDER BY month_key ROWS BETWEEN 5 PRECEDING AND CURRENT ROW)  AS low_6,
           MAX(value)   OVER (PARTITION BY provider_code, specialty_code, measure ORDER BY month_key ROWS BETWEEN 5 PRECEDING AND CURRENT ROW)  AS high_6
    FROM moves
)
SELECT month_key, month_end, provider_code, specialty_code, specialty_name, measure, higher_is_better, value, usual,
       usual - 2.66 * usual_move AS low, usual + 2.66 * usual_move AS high,
       CASE WHEN value > usual + 2.66 * usual_move THEN 'Above usual range'
            WHEN value < usual - 2.66 * usual_move THEN 'Below usual range'
            WHEN low_6  > usual THEN 'Higher for six months'
            WHEN high_6 < usual THEN 'Lower for six months'
            ELSE 'No clear change' END AS result
FROM ranges
WHERE months_used >= 11;
GO
EXEC report.refresh;
SELECT COUNT(*) AS trust_months, COUNT(DISTINCT provider_key) AS trusts, COUNT(DISTINCT month_key) AS months FROM dw.trust_month;
GO
