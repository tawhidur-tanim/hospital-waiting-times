use HospitalWaits;
go
-- Fills dw.trust_month, so the reports don't read the 74 million row table.
create or alter procedure report.refresh
as
begin
    set nocount, xact_abort on;
    declare @all tinyint = (select specialty_key from dw.dim_specialty where specialty_code = 'C_999');

    -- the second grouping set gives the trust total (C_999)
    select f.month_key, f.provider_key, coalesce(f.specialty_key, @all) as specialty_key, f.weeks_waited,
           sum(f.pathways) as pathways
    into #weeks
    from dw.fact_pathways as f
    join dw.dim_provider as p on p.provider_key = f.provider_key
    where p.is_nhs_trust = 1 and f.pathway_type_key = 1
    group by grouping sets ((f.month_key, f.provider_key, f.specialty_key, f.weeks_waited),
                            (f.month_key, f.provider_key, f.weeks_waited));

    -- For the median and 92nd percentile. Assumes waits are spread evenly within a week.
    select month_key, provider_key, specialty_key, weeks_waited, pathways,
           sum(pathways) over (partition by month_key, provider_key, specialty_key
                               order by weeks_waited rows unbounded preceding) as running,
           sum(pathways) over (partition by month_key, provider_key, specialty_key) as waiting
    into #running
    from #weeks;

    select month_key, provider_key, specialty_key, max(waiting) as waiting,
           sum(iif(weeks_waited < 18, pathways, 0)) as within_18_weeks,
           sum(iif(weeks_waited >= 52, pathways, 0)) as over_52_weeks,
           sum(iif(weeks_waited >= 65, pathways, 0)) as over_65_weeks,
           max(iif(running >= 0.5 * waiting and running - pathways < 0.5 * waiting,
                   weeks_waited + (0.5 * waiting - (running - pathways)) / pathways, null)) as median_weeks,
           max(iif(running >= 0.92 * waiting and running - pathways < 0.92 * waiting,
                   weeks_waited + (0.92 * waiting - (running - pathways)) / pathways, null)) as p92_weeks
    into #waiting
    from #running
    group by month_key, provider_key, specialty_key;

    select f.month_key, f.provider_key, coalesce(f.specialty_key, @all) as specialty_key,
           sum(iif(f.pathway_type_key = 5, f.pathways, 0)) as new_pathways,
           sum(iif(f.pathway_type_key in (3, 4), f.pathways, 0)) as treated
    into #flow
    from dw.fact_pathways as f
    join dw.dim_provider as p on p.provider_key = f.provider_key
    where p.is_nhs_trust = 1 and f.pathway_type_key in (3, 4, 5)
    group by grouping sets ((f.month_key, f.provider_key, f.specialty_key), (f.month_key, f.provider_key));

    begin transaction;
    truncate table dw.trust_month;
    insert dw.trust_month
    select coalesce(w.month_key, f.month_key), coalesce(w.provider_key, f.provider_key),
           coalesce(w.specialty_key, f.specialty_key), coalesce(w.waiting, 0), coalesce(w.within_18_weeks, 0),
           coalesce(w.over_52_weeks, 0), coalesce(w.over_65_weeks, 0),
           w.median_weeks, w.p92_weeks, coalesce(f.new_pathways, 0), coalesce(f.treated, 0)
    from #waiting as w
    full join #flow as f
      on f.month_key = w.month_key and f.provider_key = w.provider_key and f.specialty_key = w.specialty_key;
    commit;
end;
go
create or alter view report.trust_month as
select m.month_key, m.month_end, p.provider_code, p.provider_name, s.specialty_code, s.specialty_name,
       t.waiting, t.within_18_weeks, t.over_52_weeks, t.over_65_weeks,
       t.median_weeks, t.p92_weeks, t.new_pathways, t.treated,
       cast(100.0 * t.within_18_weeks / nullif(t.waiting, 0) as decimal(5,2)) as within_18_pct,
       cast(100.0 * t.over_52_weeks   / nullif(t.waiting, 0) as decimal(5,2)) as over_52_pct,
       -- left without treatment, not published. null if the month before is missing
       iif(datediff(month, lag(m.month_end) over (partition by t.provider_key, t.specialty_key order by t.month_key), m.month_end) = 1,
           lag(t.waiting) over (partition by t.provider_key, t.specialty_key order by t.month_key)
               + t.new_pathways - t.treated - t.waiting, null) as left_another_way
from dw.trust_month as t
join dw.dim_month     as m on m.month_key = t.month_key
join dw.dim_provider  as p on p.provider_key = t.provider_key
join dw.dim_specialty as s on s.specialty_key = t.specialty_key;
go
-- XmR chart, 2.66 is the standard number. The latest six months are left out,
-- otherwise a slow change would move the range along with it.
create or alter view report.monthly_change as
with figures as (
    select t.month_key, t.month_end, t.provider_code, t.specialty_code, t.specialty_name, x.measure, x.value
    from report.trust_month as t
    -- decimals, because float rounding put figures that never change outside their range
    cross apply (values ('% under 18 weeks',           t.within_18_pct),
                        ('% waiting 52 weeks or more', t.over_52_pct),
                        ('Waiting',                    t.waiting),
                        ('New pathways',               t.new_pathways),
                        ('Treated',                    t.treated)) as x (measure, value)
    where x.value is not null
), moves as (
    select *, abs(value - lag(value) over (partition by provider_code, specialty_code, measure order by month_key)) as moved
    from figures
), ranges as (
    select *,
           count(moved) over (partition by provider_code, specialty_code, measure order by month_key
                   rows between 17 preceding and 6 preceding) as months_used,
           avg(value) over (partition by provider_code, specialty_code, measure order by month_key
                   rows between 17 preceding and 6 preceding) as usual,
           avg(moved) over (partition by provider_code, specialty_code, measure order by month_key
                   rows between 16 preceding and 6 preceding) as usual_move,
           min(value) over (partition by provider_code, specialty_code, measure order by month_key
                   rows between 5 preceding and current row) as low_6,
           max(value) over (partition by provider_code, specialty_code, measure order by month_key
                   rows between 5 preceding and current row) as high_6
    from moves
)
select month_key, month_end, provider_code, specialty_code, specialty_name, measure, value, usual,
       usual - 2.66 * usual_move as low, usual + 2.66 * usual_move as high,
       case when value > usual + 2.66 * usual_move then 'Above usual range'
            when value < usual - 2.66 * usual_move then 'Below usual range'
            when low_6  > usual then 'Higher for six months'
            when high_6 < usual then 'Lower for six months'
            else 'No clear change' end as result
from ranges
where months_used >= 11;
go
exec report.refresh;
select count(*) as trust_months, count(distinct provider_key) as trusts, count(distinct month_key) as months from dw.trust_month;
go
