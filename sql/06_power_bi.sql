use HospitalWaits;
go
-- Filled from the CSV that forecast/forecast.py writes.
drop table if exists dw.forecast;
create table dw.forecast (
    provider_code varchar(10)   not null,
    measure       varchar(20)   not null,   -- waiting or within_18_pct
    month_end     date          not null,
    forecast      decimal(12,2) not null,
    low           decimal(12,2) not null,   -- low to high should hold 8 in 10 results
    high          decimal(12,2) not null,
    method        varchar(30)   not null,
    primary key (provider_code, measure, month_end)
);
bulk insert dw.forecast from '$(ForecastFile)' with (format = 'CSV', firstrow = 2, rowterminator = '0x0a', tablock);
go
-- Power BI reads the views below.
create or alter view report.dashboard_trust as
select provider_code as trust_code, provider_name as trust
from report.trust_month
where specialty_code = 'C_999' and waiting > 5000 and month_key = (select max(month_key) from dw.trust_month);
go
create or alter view report.dashboard_specialty as
select specialty_code,
       case specialty_code when 'X02' then 'Other medical services'     when 'X03' then 'Other mental health services'
                           when 'X04' then 'Other paediatric services'  when 'X05' then 'Other surgical services'
                           when 'X06' then 'Other services' else specialty_name end as specialty,
       iif(specialty_code = 'C_999', 0, 1) as sort_order
from dw.dim_specialty;
go
create or alter view report.dashboard_month as
select m.month_end, m.month_name, m.financial_year,
       cast(iif(m.month_key = x.latest, 1, 0) as bit)       as is_latest,
       cast(iif(m.month_key = x.latest - 100, 1, 0) as bit) as is_year_before
from dw.dim_month as m
cross join (select max(month_key) as latest from dw.trust_month) as x
where m.month_key <= x.latest or m.month_end in (select month_end from dw.forecast);
go
create or alter view report.dashboard_waits as
select t.month_end, t.provider_code as trust_code, t.specialty_code, t.waiting, t.within_18_weeks, t.over_52_weeks,
       t.new_pathways, t.treated, c.usual_18, c.low_18, c.high_18, c.result_18, c.result_52
from report.trust_month as t
join report.dashboard_trust as d on d.trust_code = t.provider_code
left join (
    select provider_code, specialty_code, month_key,
           max(iif(measure = '% under 18 weeks', usual, null)) as usual_18,
           max(iif(measure = '% under 18 weeks', low, null))   as low_18,
           max(iif(measure = '% under 18 weeks', high, null))  as high_18,
           max(iif(measure = '% under 18 weeks', result, null)) as result_18,
           max(iif(measure = '% waiting 52 weeks or more', result, null)) as result_52
    from report.monthly_change
    where measure in ('% under 18 weeks', '% waiting 52 weeks or more')
    group by provider_code, specialty_code, month_key
) as c on c.provider_code = t.provider_code and c.specialty_code = t.specialty_code and c.month_key = t.month_key;
go
-- Starts at the latest real figure so the lines join up. Forecasts from an older month are left out.
create or alter view report.dashboard_forecast as
with latest as (
    select trust_code, month_end, waiting from report.dashboard_waits
    where specialty_code = 'C_999' and month_end = (select month_end from report.dashboard_month where is_latest = 1)
)
select l.trust_code, x.month_end, x.forecast, x.low, x.high
from latest as l
cross apply (
    select f.month_end, f.forecast, f.low, f.high from dw.forecast as f
    where f.provider_code = l.trust_code and f.measure = 'waiting' and f.month_end > l.month_end
    union all
    select l.month_end, l.waiting, l.waiting, l.waiting
) as x
where exists (select 1 from dw.forecast as f where f.provider_code = l.trust_code and f.measure = 'waiting' and f.month_end = eomonth(l.month_end, 1));
go
select (select count(*) from report.dashboard_trust) as trusts, (select count(*) from report.dashboard_waits) as waits_rows,
       (select count(distinct trust_code) from report.dashboard_forecast) as trusts_forecast;
go
