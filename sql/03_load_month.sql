use HospitalWaits;
go
create or alter procedure etl.add_names
as
begin
    set nocount on;
    insert dw.dim_provider (provider_code, provider_name)
    select provider_code, coalesce(max(provider_name), provider_code)
    from staging.rtt_file as n
    where not exists (select 1 from dw.dim_provider as d where d.provider_code = n.provider_code)
    group by provider_code;

    insert dw.dim_commissioner (commissioner_code, commissioner_name)
    select commissioner_code, coalesce(max(commissioner_name), commissioner_code)
    from staging.rtt_file as n
    where not exists (select 1 from dw.dim_commissioner as d where d.commissioner_code = n.commissioner_code)
    group by commissioner_code;

    insert dw.dim_specialty (specialty_code, specialty_name)
    select distinct specialty_code,
           case when specialty_code = 'C_999' then 'All specialties'
                when specialty_code = 'X06' then 'Other services'
                when specialty_code like 'X%' then 'Other ' + lower(replace(specialty_name, 'Other - ', ''))
                else replace(specialty_name, ' Service', '') end
    from staging.rtt_file as n
    where not exists (select 1 from dw.dim_specialty as d where d.specialty_code = n.specialty_code);
end;
go
-- Skipped if a later month is loaded, so an old file can't bring back an old name.
create or alter procedure etl.update_names @month_key int
as
begin
    set nocount on;
    if exists (select 1 from etl.load_file where status = 'Loaded' and month_key > @month_key) return;
    update d set provider_name = n.name
    from dw.dim_provider as d
    join (select provider_code, max(provider_name) as name from staging.rtt_file group by provider_code) as n
      on n.provider_code = d.provider_code
    where d.provider_name <> n.name;
    update d set commissioner_name = n.name
    from dw.dim_commissioner as d
    join (select commissioner_code, max(commissioner_name) as name from staging.rtt_file group by commissioner_code) as n
      on n.commissioner_code = d.commissioner_code
    where d.commissioner_name <> n.name;
end;
go
-- Loads one monthly file. The month is swapped in at the end, so reports never see half of it.
create or alter procedure etl.load_month @month_key int, @file nvarchar(260)
as
begin
    set nocount, xact_abort on;
    declare @id int, @sql nvarchar(max), @hash binary(32), @message nvarchar(2000);
    declare @partition int = $partition.by_month(@month_key);
    declare @path nvarchar(600) = N'N''' + replace(@file, '''', '''''') + N'''';
    insert etl.load_file (month_key, file_name) values (@month_key, @file);
    set @id = scope_identity();
    begin try
        set @sql = N'select @h = hashbytes(''SHA2_256'', BulkColumn) from openrowset(bulk ' + @path + N', single_blob) as f;';
        exec sys.sp_executesql @sql, N'@h binary(32) output', @h = @hash output;
        if @hash = (select top (1) file_hash from etl.load_file
                    where month_key = @month_key and status = 'Loaded' order by load_id desc)
        begin
            update etl.load_file set status = 'Skipped', file_hash = @hash, finished_at = sysdatetime() where load_id = @id;
            return;
        end;

        truncate table staging.rtt_file;
        set @sql = N'bulk insert staging.rtt_file from ' + @path
                 + N' with (format = ''CSV'', firstrow = 2, rowterminator = ''0x0a'', tablock);';
        exec sys.sp_executesql @sql;
        declare @file_rows int = (select count(*) from staging.rtt_file);
        -- some files have Windows line endings
        update staging.rtt_file set total_all = replace(total_all, char(13), '') where total_all like '%' + char(13);

        if @file_rows = 0 throw 50001, 'The file has no rows.', 1;
        -- RTT-SEPTEMBER-2026
        declare @period varchar(40) =
            'RTT-' + upper(format(datefromparts(@month_key / 100, @month_key % 100, 1), 'MMMM-yyyy', 'en-GB'));
        if exists (select 1 from staging.rtt_file where period is null or upper(period) <> @period)
            throw 50002, 'The file is for a different month.', 1;
        if exists (select 1 from staging.rtt_file as r
                   where not exists (select 1 from dw.dim_pathway_type as t where t.file_code = r.part_type))
            throw 50003, 'The file has a part type this load does not know.', 1;
        if exists (select 1 from staging.rtt_file
                   group by provider_code, commissioner_code, part_type, specialty_code having count(*) > 1)
            throw 50004, 'The file has the same row twice.', 1;

        exec etl.add_names;

        -- Weekly columns to rows. C_999 is the total, only used in the check below.
        truncate table dw.fact_pathways_new;
        declare @columns nvarchar(max) =
            (select string_agg(cast(concat('(', n, ', r.w', n, ')') as nvarchar(max)), ', ')
             from (select top (105) row_number() over (order by (select null)) - 1 as n from sys.all_objects) as x);
        -- maxdop 4: with 12 threads the parts were under 102,400 rows and didn't get compressed
        set @sql = N'
            insert dw.fact_pathways_new with (tablock)
            select @month_key, p.provider_key, c.commissioner_key, s.specialty_key, t.pathway_type_key,
                   w.weeks_waited, cast(w.pathways as int)
            from staging.rtt_file as r
            join dw.dim_provider     as p on p.provider_code = r.provider_code
            join dw.dim_commissioner as c on c.commissioner_code = r.commissioner_code
            join dw.dim_specialty    as s on s.specialty_code = r.specialty_code
            join dw.dim_pathway_type as t on t.file_code = r.part_type
            cross apply (values ' + @columns + N',
                                (null, iif(r.part_type = ''Part_3'', r.total_all, r.unknown_start))) as w (weeks_waited, pathways)
            where r.specialty_code <> ''C_999'' and w.pathways <> ''0'' and w.pathways <> ''''
            option (maxdop 4);';
        exec sys.sp_executesql @sql, N'@month_key int', @month_key;
        declare @fact_rows int = @@rowcount;
        -- compress whatever is left
        alter index cci_fact_pathways_new on dw.fact_pathways_new
        reorganize partition = @partition with (compress_all_row_groups = on);

        -- check against the C_999 totals
        if exists (
            select 1
            from (select p.provider_key, c.commissioner_key, t.pathway_type_key, cast(r.total_all as int) as pathways
                  from staging.rtt_file as r
                  join dw.dim_provider as p on p.provider_code = r.provider_code
                  join dw.dim_commissioner as c on c.commissioner_code = r.commissioner_code
                  join dw.dim_pathway_type as t on t.file_code = r.part_type
                  where r.specialty_code = 'C_999' and cast(r.total_all as int) <> 0) as f
            full join (select provider_key, commissioner_key, pathway_type_key, sum(pathways) as pathways
                       from dw.fact_pathways_new group by provider_key, commissioner_key, pathway_type_key) as n
              on n.provider_key = f.provider_key and n.commissioner_key = f.commissioner_key
             and n.pathway_type_key = f.pathway_type_key
            where f.pathways <> n.pathways or f.pathways is null or n.pathways is null)
            throw 50005, 'The weekly counts do not add up to the totals in the file.', 1;

        begin transaction;
        truncate table dw.fact_pathways with (partitions (@partition));
        alter table dw.fact_pathways_new switch partition @partition to dw.fact_pathways partition @partition;
        update etl.load_file
        set status = 'Loaded', file_hash = @hash, file_rows = @file_rows, fact_rows = @fact_rows, finished_at = sysdatetime(),
            waiting = (select sum(pathways) from dw.fact_pathways where month_key = @month_key and pathway_type_key = 1)
        where load_id = @id;
        exec etl.update_names @month_key;
        commit;
    end try
    begin catch
        set @message = error_message();
        if @@trancount > 0 rollback;
        update etl.load_file set status = 'Refused', finished_at = sysdatetime(), error_message = @message
        where load_id = @id;
        throw;
    end catch;
end;
go
