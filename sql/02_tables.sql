USE HospitalWaits;
GO
CREATE TABLE dw.dim_month (
    month_key      INT      NOT NULL PRIMARY KEY,   -- yyyymm
    month_end      DATE     NOT NULL UNIQUE,
    month_name     CHAR(8)  NOT NULL,               -- Sep 2026
    financial_year CHAR(7)  NOT NULL                -- 2026/27
);
INSERT dw.dim_month (month_key, month_end, month_name, financial_year)
SELECT YEAR(d) * 100 + MONTH(d), EOMONTH(d), FORMAT(d, 'MMM yyyy', 'en-GB'), CONCAT(fy, '/', RIGHT(fy + 1, 2))
FROM (SELECT TOP (108) ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) - 1 AS n FROM sys.all_objects) AS x
CROSS APPLY (SELECT DATEADD(MONTH, n, CAST('2021-04-01' AS DATE)) AS d) AS m
CROSS APPLY (SELECT YEAR(d) - IIF(MONTH(d) < 4, 1, 0) AS fy) AS y;

CREATE TABLE dw.dim_provider (
    provider_key  SMALLINT IDENTITY PRIMARY KEY,
    provider_code VARCHAR(10)  NOT NULL UNIQUE,
    provider_name VARCHAR(120) NOT NULL,            -- the latest name in the files
    is_nhs_trust  AS CAST(IIF(provider_code LIKE 'R__', 1, 0) AS BIT) PERSISTED
);
CREATE TABLE dw.dim_commissioner (
    commissioner_key  SMALLINT IDENTITY PRIMARY KEY,
    commissioner_code VARCHAR(10)  NOT NULL UNIQUE,
    commissioner_name VARCHAR(120) NOT NULL
);
CREATE TABLE dw.dim_specialty (
    specialty_key  TINYINT IDENTITY PRIMARY KEY,
    specialty_code VARCHAR(10) NOT NULL UNIQUE,
    specialty_name VARCHAR(60) NOT NULL
);
CREATE TABLE dw.dim_pathway_type (
    pathway_type_key TINYINT     NOT NULL PRIMARY KEY,
    file_code        VARCHAR(10) NOT NULL UNIQUE,   -- as written in the file
    pathway_type     VARCHAR(40) NOT NULL
);
INSERT dw.dim_pathway_type VALUES
    (1, 'Part_2',  'Waiting'),
    (2, 'Part_2A', 'Waiting, admission decided'),   -- already counted in type 1
    (3, 'Part_1A', 'Treated, admitted'),
    (4, 'Part_1B', 'Treated, not admitted'),
    (5, 'Part_3',  'New');
GO
-- One partition a month, so a month can be swapped in or replaced without touching the others.
DECLARE @months NVARCHAR(MAX) = (SELECT STRING_AGG(CAST(month_key AS VARCHAR(MAX)), ', ') WITHIN GROUP (ORDER BY month_key) FROM dw.dim_month);
EXEC ('CREATE PARTITION FUNCTION by_month (INT) AS RANGE RIGHT FOR VALUES (' + @months + ');');
CREATE PARTITION SCHEME by_month AS PARTITION by_month ALL TO ([PRIMARY]);
GO
-- One row per month, provider, commissioner, specialty, type and week of waiting. Weeks with nobody in them are left out.
CREATE TABLE dw.fact_pathways (
    month_key        INT      NOT NULL,
    provider_key     SMALLINT NOT NULL,
    commissioner_key SMALLINT NOT NULL,
    specialty_key    TINYINT  NOT NULL,
    pathway_type_key TINYINT  NOT NULL,
    weeks_waited     TINYINT  NULL,                 -- full weeks. 104 means 104 or more. NULL means not known, or a new pathway
    pathways         INT      NOT NULL,
    INDEX cci_fact_pathways CLUSTERED COLUMNSTORE
) ON by_month (month_key);
-- Same shape. The next month is built here, checked, then swapped into the table above.
CREATE TABLE dw.fact_pathways_new (
    month_key        INT      NOT NULL,
    provider_key     SMALLINT NOT NULL,
    commissioner_key SMALLINT NOT NULL,
    specialty_key    TINYINT  NOT NULL,
    pathway_type_key TINYINT  NOT NULL,
    weeks_waited     TINYINT  NULL,
    pathways         INT      NOT NULL,
    INDEX cci_fact_pathways_new CLUSTERED COLUMNSTORE
) ON by_month (month_key);

-- One row per trust, specialty and month, filled by report.refresh.
CREATE TABLE dw.trust_month (
    month_key        INT          NOT NULL REFERENCES dw.dim_month,
    provider_key     SMALLINT     NOT NULL REFERENCES dw.dim_provider,
    specialty_key    TINYINT      NOT NULL REFERENCES dw.dim_specialty,
    waiting          INT          NOT NULL,
    within_18_weeks  INT          NOT NULL,
    over_52_weeks    INT          NOT NULL,
    over_65_weeks    INT          NOT NULL,
    median_weeks     DECIMAL(5,1) NULL,
    p92_weeks        DECIMAL(5,1) NULL,             -- 92 in 100 people have waited less than this
    new_pathways     INT          NOT NULL,
    treated          INT          NOT NULL,
    PRIMARY KEY (provider_key, specialty_key, month_key)
);
GO
CREATE TABLE etl.load_file (
    load_id       INT IDENTITY PRIMARY KEY,
    month_key     INT            NOT NULL,
    file_name     NVARCHAR(260)  NOT NULL,
    file_hash     BINARY(32)     NULL,
    status        VARCHAR(10)    NOT NULL DEFAULT 'Running',   -- Loaded, Skipped or Refused
    file_rows     INT            NULL,
    fact_rows     INT            NULL,
    waiting       INT            NULL,
    started_at    DATETIME2(3)   NOT NULL DEFAULT SYSDATETIME(),
    finished_at   DATETIME2(3)   NULL,
    error_message NVARCHAR(2000) NULL
);
GO
-- The files have 121 columns: 13 that describe the row, 105 weekly counts and 3 totals.
DECLARE @weeks NVARCHAR(MAX) = (SELECT STRING_AGG(CAST(CONCAT('w', value, ' VARCHAR(20)') AS VARCHAR(MAX)), ', ') WITHIN GROUP (ORDER BY value)
                                FROM (SELECT TOP (105) ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) - 1 AS value FROM sys.all_objects) AS n);
EXEC ('CREATE TABLE staging.rtt_file (
    period VARCHAR(40), provider_parent_code VARCHAR(20), provider_parent_name VARCHAR(200), provider_code VARCHAR(20), provider_name VARCHAR(200),
    commissioner_parent_code VARCHAR(20), commissioner_parent_name VARCHAR(200), commissioner_code VARCHAR(20), commissioner_name VARCHAR(200),
    part_type VARCHAR(20), part_name VARCHAR(100), specialty_code VARCHAR(20), specialty_name VARCHAR(100), ' + @weeks + ',
    total VARCHAR(20), unknown_start VARCHAR(20), total_all VARCHAR(20));');
GO
