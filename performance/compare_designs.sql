-- Times two queries on three table designs. Takes up to 15 minutes and about 10 GB of free disk.
-- The database files stay bigger afterwards, run run-all.ps1 again to get the space back.
use HospitalWaits;
go
set nocount on;
drop table if exists dw.test_plain, dw.test_indexed;
create table dw.test_plain (month_key int not null, provider_key smallint not null, commissioner_key smallint not null,
    specialty_key tinyint not null, pathway_type_key tinyint not null, weeks_waited tinyint null, pathways int not null);
create table dw.test_indexed (month_key int not null, provider_key smallint not null, commissioner_key smallint not null,
    specialty_key tinyint not null, pathway_type_key tinyint not null, weeks_waited tinyint null, pathways int not null,
    index ix clustered (provider_key, pathway_type_key, month_key));
insert dw.test_plain   with (tablock) select * from dw.fact_pathways;
insert dw.test_indexed with (tablock) select * from dw.fact_pathways;
go
create table #timing (design varchar(20), question varchar(40), run int, ms int);
declare @design varchar(20), @table sysname, @run int, @sql nvarchar(max), @start datetime2;
declare designs cursor local for
    select * from (values ('Plain table', 'dw.test_plain'),
                          ('Indexed',     'dw.test_indexed'),
                          ('Columnstore', 'dw.fact_pathways')) as d (design, name);
open designs;
fetch next from designs into @design, @table;
while @@fetch_status = 0
begin
    set @run = 0;
    while @run <= 5   -- run 0 fills the cache and isn't counted
    begin
        -- One trust: share under 18 weeks for each specialty and month.
        set @sql = N'select month_key, specialty_key, sum(pathways) as waiting, sum(iif(weeks_waited < 18, pathways, 0)) as within_18 into #r
            from ' + @table + N' where pathway_type_key = 1 and provider_key = (select provider_key from dw.dim_provider where provider_code = ''RHM'')
            group by month_key, specialty_key;';
        set @start = sysdatetime();
        exec sys.sp_executesql @sql;
        insert #timing values (@design, 'One trust, all months', @run, datediff(millisecond, @start, sysdatetime()));
        -- Every trust: 52-week waits for each month.
        set @sql = N'select month_key, provider_key, sum(pathways) as waiting, sum(iif(weeks_waited >= 52, pathways, 0)) as over_52 into #r
            from ' + @table + N' where pathway_type_key = 1 group by month_key, provider_key;';
        set @start = sysdatetime();
        exec sys.sp_executesql @sql;
        insert #timing values (@design, 'Every trust, all months', @run, datediff(millisecond, @start, sysdatetime()));
        set @run += 1;
    end;
    fetch next from designs into @design, @table;
end;
select distinct design, question,
       percentile_cont(0.5) within group (order by ms) over (partition by design, question) as median_ms
from #timing where run > 0 order by question, median_ms desc;
select object_name(object_id) as table_name, sum(row_count) as row_count, sum(used_page_count) / 128 as mb
from sys.dm_db_partition_stats
where object_id in (object_id('dw.test_plain'), object_id('dw.test_indexed'), object_id('dw.fact_pathways'))
group by object_id order by mb desc;
drop table dw.test_plain, dw.test_indexed;
go
