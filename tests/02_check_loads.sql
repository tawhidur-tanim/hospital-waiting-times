-- Loads small test files into March 2030, which has no real data.
use HospitalWaits;
go
create or alter procedure #expect @file nvarchar(100), @status varchar(10), @waiting int, @reason nvarchar(200) = null
as
begin
    set nocount on;
    declare @path nvarchar(260) = concat(N'$(TestFolder)/', @file);
    declare @got varchar(10), @got_reason nvarchar(2000), @message nvarchar(4000);
    begin try
        exec etl.load_month 203003, @path;
    end try
    begin catch
    end catch;
    select top (1) @got = status, @got_reason = error_message from etl.load_file order by load_id desc;
    declare @now int = (select coalesce(sum(pathways), 0) from dw.fact_pathways
                        where month_key = 203003 and pathway_type_key = 1);
    set @message = concat(@file, ': expected ', @status, ' and ', @waiting, ' waiting, got ', @got, ' and ', @now, '.');
    if @got <> @status or @now <> @waiting throw 50110, @message, 1;
    -- it could be refused by a different check
    if coalesce(@got_reason, '') <> coalesce(@reason, '')
    begin
        set @message = concat(@file, ' was refused for the wrong reason: ', @got_reason);
        throw 50111, @message, 1;
    end;
    print concat(@file, ' ', lower(@got), ' as expected.');
end;
go
-- with a later month loaded, the test files can't change any names
insert etl.load_file (month_key, file_name, status) values (203004, 'none', 'Loaded');
declare @message nvarchar(4000);
begin try
    exec #expect 'wrong-month.csv',    'Refused', 0, 'The file is for a different month.';
    exec #expect 'good.csv',           'Loaded',  19100;
    exec #expect 'good.csv',           'Skipped', 19100;   -- the same file again
    -- still the figures from good.csv
    exec #expect 'wrong-total.csv',    'Refused', 19100, 'The weekly counts do not add up to the totals in the file.';
    exec #expect 'same-row-twice.csv', 'Refused', 19100, 'The file has the same row twice.';
    exec #expect 'revised.csv',        'Loaded',  19105;
end try
begin catch
    set @message = error_message();
end catch;
delete dw.fact_pathways where month_key = 203003;
delete etl.load_file where month_key in (203003, 203004);
drop procedure #expect;
if @message is not null throw 50112, @message, 1;
print 'All checks passed.';
go
