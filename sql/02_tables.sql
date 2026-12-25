use HospitalWaits;
go
create table dw.dim_month (
    month_key      int      not null primary key,   -- yyyymm
    month_end      date     not null unique,
    month_name     char(8)  not null,               -- Sep 2026
    financial_year char(7)  not null                -- 2026/27
);
insert dw.dim_month (month_key, month_end, month_name, financial_year)
select year(d) * 100 + month(d), eomonth(d), format(d, 'MMM yyyy', 'en-GB'), concat(fy, '/', right(fy + 1, 2))
from (select top (108) row_number() over (order by (select null)) - 1 as n from sys.all_objects) as x
cross apply (select dateadd(month, n, cast('2021-04-01' as date)) as d) as m
cross apply (select year(d) - iif(month(d) < 4, 1, 0) as fy) as y;

create table dw.dim_provider (
    provider_key  smallint identity primary key,
    provider_code varchar(10)  not null unique,
    provider_name varchar(120) not null,            -- the latest name in the files
    is_nhs_trust  as cast(iif(provider_code like 'R__', 1, 0) as bit) persisted
);
create table dw.dim_commissioner (
    commissioner_key  smallint identity primary key,
    commissioner_code varchar(10)  not null unique,
    commissioner_name varchar(120) not null
);
create table dw.dim_specialty (
    specialty_key  tinyint identity primary key,
    specialty_code varchar(10) not null unique,
    specialty_name varchar(60) not null
);
create table dw.dim_pathway_type (
    pathway_type_key tinyint     not null primary key,
    file_code        varchar(10) not null unique,   -- as written in the file
    pathway_type     varchar(40) not null
);
insert dw.dim_pathway_type values
    (1, 'Part_2',  'Waiting'),
    (2, 'Part_2A', 'Waiting, admission decided'),   -- already counted in type 1
    (3, 'Part_1A', 'Treated, admitted'),
    (4, 'Part_1B', 'Treated, not admitted'),
    (5, 'Part_3',  'New');
go
-- One partition a month, so one month can be replaced on its own.
declare @months nvarchar(max) = (select string_agg(cast(month_key as varchar(max)), ', ') within group (order by month_key) from dw.dim_month);
exec ('create partition function by_month (int) as range right for values (' + @months + ');');
create partition scheme by_month as partition by_month all to ([PRIMARY]);
go
-- One row for each week of waiting. Weeks with a count of 0 aren't stored.
create table dw.fact_pathways (
    month_key        int      not null,
    provider_key     smallint not null,
    commissioner_key smallint not null,
    specialty_key    tinyint  not null,
    pathway_type_key tinyint  not null,
    weeks_waited     tinyint  null,                 -- full weeks, 104 = 104 or more, null = not known or a new pathway
    pathways         int      not null,
    index cci_fact_pathways clustered columnstore
) on by_month (month_key);
-- A month is built here, then switched into the table above. Both need the same columns and index.
create table dw.fact_pathways_new (
    month_key        int      not null,
    provider_key     smallint not null,
    commissioner_key smallint not null,
    specialty_key    tinyint  not null,
    pathway_type_key tinyint  not null,
    weeks_waited     tinyint  null,
    pathways         int      not null,
    index cci_fact_pathways_new clustered columnstore
) on by_month (month_key);

-- Filled by report.refresh.
create table dw.trust_month (
    month_key        int          not null references dw.dim_month,
    provider_key     smallint     not null references dw.dim_provider,
    specialty_key    tinyint      not null references dw.dim_specialty,
    waiting          int          not null,
    within_18_weeks  int          not null,
    over_52_weeks    int          not null,
    over_65_weeks    int          not null,
    median_weeks     decimal(5,1) null,
    p92_weeks        decimal(5,1) null,             -- 92% have waited less than this
    new_pathways     int          not null,
    treated          int          not null,
    primary key (provider_key, specialty_key, month_key)
);
go
create table etl.load_file (
    load_id       int identity primary key,
    month_key     int            not null,
    file_name     nvarchar(260)  not null,
    file_hash     binary(32)     null,
    status        varchar(10)    not null default 'Running',   -- Loaded, Skipped or Refused
    file_rows     int            null,
    fact_rows     int            null,
    waiting       int            null,
    started_at    datetime2(3)   not null default sysdatetime(),
    finished_at   datetime2(3)   null,
    error_message nvarchar(2000) null
);
go
-- w0 to w104 are the 105 weekly counts
declare @weeks nvarchar(max) = (select string_agg(cast(concat('w', value, ' varchar(20)') as varchar(max)), ', ') within group (order by value)
                                from (select top (105) row_number() over (order by (select null)) - 1 as value from sys.all_objects) as n);
exec ('create table staging.rtt_file (
    period varchar(40), provider_parent_code varchar(20), provider_parent_name varchar(200), provider_code varchar(20), provider_name varchar(200),
    commissioner_parent_code varchar(20), commissioner_parent_name varchar(200), commissioner_code varchar(20), commissioner_name varchar(200),
    part_type varchar(20), part_name varchar(100), specialty_code varchar(20), specialty_name varchar(100), ' + @weeks + ',
    total varchar(20), unknown_start varchar(20), total_all varchar(20));');
go
