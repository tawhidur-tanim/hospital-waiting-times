-- Loads every monthly file in the data folder. If one is refused, the rest still load.
use HospitalWaits;
go
set nocount on;
declare @month_key int, @file nvarchar(260), @exists int;
declare months cursor local fast_forward for
    select month_key, concat(N'$(DataFolder)/', left(month_key, 4), N'-', right(month_key, 2), N'.csv')
    from dw.dim_month order by month_key;
open months;
fetch next from months into @month_key, @file;
while @@fetch_status = 0
begin
    set @exists = 0;
    exec master.dbo.xp_fileexist @file, @exists output;
    if @exists = 1
    begin try
        exec etl.load_month @month_key, @file;
    end try
    begin catch
        print concat('Refused ', @file, ': ', error_message());
    end catch;
    fetch next from months into @month_key, @file;
end;
select status, count(*) as files, sum(cast(file_rows as bigint)) as file_rows, sum(cast(fact_rows as bigint)) as fact_rows,
       sum(datediff(millisecond, started_at, finished_at)) / 1000 as seconds
from etl.load_file group by status;
go
