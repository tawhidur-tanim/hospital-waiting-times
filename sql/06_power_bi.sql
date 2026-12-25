USE HospitalWaits;
GO
-- Filled from the CSV that forecast/forecast.py writes.
DROP TABLE IF EXISTS dw.forecast;
CREATE TABLE dw.forecast (
    provider_code VARCHAR(10)   NOT NULL,
    measure       VARCHAR(20)   NOT NULL,   -- waiting or within_18_pct
    month_end     DATE          NOT NULL,
    forecast      DECIMAL(12,2) NOT NULL,
    low           DECIMAL(12,2) NOT NULL,   -- low to high should hold 8 in 10 results
    high          DECIMAL(12,2) NOT NULL,
    method        VARCHAR(30)   NOT NULL,
    PRIMARY KEY (provider_code, measure, month_end)
);
BULK INSERT dw.forecast FROM '$(ForecastFile)' WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', TABLOCK);
GO
-- Power BI only reads the views below. This one picks the trusts, those with more than 5,000 waits in the latest month.
CREATE OR ALTER VIEW report.dashboard_trust AS
SELECT provider_code AS trust_code, provider_name AS trust
FROM report.trust_month
WHERE specialty_code = 'C_999' AND waiting > 5000 AND month_key = (SELECT MAX(month_key) FROM dw.trust_month);
GO
CREATE OR ALTER VIEW report.dashboard_specialty AS
SELECT specialty_code,
       CASE specialty_code WHEN 'X02' THEN 'Other medical services'     WHEN 'X03' THEN 'Other mental health services'
                           WHEN 'X04' THEN 'Other paediatric services'  WHEN 'X05' THEN 'Other surgical services'
                           WHEN 'X06' THEN 'Other services' ELSE specialty_name END AS specialty,
       IIF(specialty_code = 'C_999', 0, 1) AS sort_order
FROM dw.dim_specialty;
GO
CREATE OR ALTER VIEW report.dashboard_month AS
SELECT m.month_end, m.month_name, m.financial_year,
       CAST(IIF(m.month_key = x.latest, 1, 0) AS BIT)       AS is_latest,
       CAST(IIF(m.month_key = x.latest - 100, 1, 0) AS BIT) AS is_year_before
FROM dw.dim_month AS m
CROSS JOIN (SELECT MAX(month_key) AS latest FROM dw.trust_month) AS x
WHERE m.month_key <= x.latest OR m.month_end IN (SELECT month_end FROM dw.forecast);
GO
CREATE OR ALTER VIEW report.dashboard_waits AS
SELECT t.month_end, t.provider_code AS trust_code, t.specialty_code, t.waiting, t.within_18_weeks, t.over_52_weeks,
       t.new_pathways, t.treated, c.usual_18, c.low_18, c.high_18, c.result_18, c.result_52
FROM report.trust_month AS t
JOIN report.dashboard_trust AS d ON d.trust_code = t.provider_code
LEFT JOIN (
    SELECT provider_code, specialty_code, month_key,
           MAX(IIF(measure = '% under 18 weeks', usual, NULL)) AS usual_18,
           MAX(IIF(measure = '% under 18 weeks', low, NULL))   AS low_18,
           MAX(IIF(measure = '% under 18 weeks', high, NULL))  AS high_18,
           MAX(IIF(measure = '% under 18 weeks', result, NULL)) AS result_18,
           MAX(IIF(measure = '% waiting 52 weeks or more', result, NULL)) AS result_52
    FROM report.monthly_change
    WHERE measure IN ('% under 18 weeks', '% waiting 52 weeks or more')
    GROUP BY provider_code, specialty_code, month_key
) AS c ON c.provider_code = t.provider_code AND c.specialty_code = t.specialty_code AND c.month_key = t.month_key;
GO
-- The first point is the latest real figure, so the two lines join up on the chart. A trust is left out if its forecast is from an older month.
CREATE OR ALTER VIEW report.dashboard_forecast AS
WITH latest AS (
    SELECT trust_code, month_end, waiting FROM report.dashboard_waits
    WHERE specialty_code = 'C_999' AND month_end = (SELECT month_end FROM report.dashboard_month WHERE is_latest = 1)
)
SELECT l.trust_code, x.month_end, x.forecast, x.low, x.high
FROM latest AS l
CROSS APPLY (
    SELECT f.month_end, f.forecast, f.low, f.high FROM dw.forecast AS f
    WHERE f.provider_code = l.trust_code AND f.measure = 'waiting' AND f.month_end > l.month_end
    UNION ALL
    SELECT l.month_end, l.waiting, l.waiting, l.waiting
) AS x
WHERE EXISTS (SELECT 1 FROM dw.forecast AS f WHERE f.provider_code = l.trust_code AND f.measure = 'waiting' AND f.month_end = EOMONTH(l.month_end, 1));
GO
SELECT (SELECT COUNT(*) FROM report.dashboard_trust) AS trusts, (SELECT COUNT(*) FROM report.dashboard_waits) AS waits_rows,
       (SELECT COUNT(DISTINCT trust_code) FROM report.dashboard_forecast) AS trusts_forecast;
GO
