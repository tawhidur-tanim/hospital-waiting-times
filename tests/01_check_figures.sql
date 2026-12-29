-- Southampton's figures. check_from_csv.py works them out separately from the CSV files.
use HospitalWaits;
go
set nocount on;
-- only the last try for each month counts
if exists (select 1 from etl.load_file
           where status = 'Refused' and load_id in (select max(load_id) from etl.load_file group by month_key))
    throw 50103, 'A monthly file was refused. See etl.load_file.', 1;

-- raise this number when you add a month to data/files.csv
if (select count(distinct month_key) from etl.load_file where status = 'Loaded') < 64
    throw 50105, 'Some months are missing. Check the data folder.', 1;

declare @expected table (month_key int, specialty_code varchar(10), waiting int, within_18_weeks int,
                         over_52_weeks int, new_pathways int, treated int);
insert @expected values
    (202104, 'C_130', 5982, 3606, 504, 1456, 1066),
    (202104, 'C_400', 2055, 1764, 21, 746, 475),
    (202104, 'C_999', 37613, 25009, 3108, 10632, 9655),
    (202409, 'C_130', 6075, 4169, 141, 1700, 1611),
    (202409, 'C_400', 5055, 2946, 68, 1156, 1150),
    (202409, 'C_999', 59653, 37803, 1144, 14608, 13951),
    (202509, 'C_130', 6151, 4409, 49, 1931, 1749),
    (202509, 'C_400', 5520, 3358, 0, 1448, 1128),
    (202509, 'C_999', 63160, 38537, 1956, 15727, 14766),
    (202603, 'C_130', 6648, 4803, 9, 2123, 1905),
    (202603, 'C_400', 5554, 3085, 34, 1433, 1481),
    (202603, 'C_999', 59683, 37901, 1166, 16818, 17658),
    (202609, 'C_130', 7286, 4864, 121, 2097, 1768),
    (202609, 'C_400', 6423, 3803, 214, 1589, 1182),
    (202609, 'C_999', 64802, 41454, 1680, 17374, 16232);
if exists (select month_key, specialty_code, waiting, within_18_weeks, over_52_weeks, new_pathways, treated from @expected
           except
           select month_key, specialty_code, waiting, within_18_weeks, over_52_weeks, new_pathways, treated
           from report.trust_month where provider_code = 'RHM')
    throw 50101, 'The Southampton figures do not match the ones worked out separately.', 1;

if exists (select 1 from report.trust_month group by month_key, provider_code
           having sum(iif(specialty_code = 'C_999', waiting, 0)) <> sum(iif(specialty_code = 'C_999', 0, waiting))
               or sum(iif(specialty_code = 'C_999', treated, 0)) <> sum(iif(specialty_code = 'C_999', 0, treated)))
    throw 50102, 'A trust total does not match its specialties.', 1;

if exists (select f.month_key, sum(iif(f.pathway_type_key = 1, f.pathways, 0)),
                  sum(iif(f.pathway_type_key in (3, 4), f.pathways, 0))
           from dw.fact_pathways as f
           join dw.dim_provider as p on p.provider_key = f.provider_key
           where p.is_nhs_trust = 1
           group by f.month_key
           except
           select month_key, sum(waiting), sum(treated)
           from report.trust_month where specialty_code = 'C_999' group by month_key)
    throw 50106, 'The trust totals do not match the loaded files.', 1;

-- about four times the size if this goes wrong
if exists (select 1 from sys.dm_db_column_store_row_group_physical_stats
           where object_id = object_id('dw.fact_pathways') and state_desc in ('OPEN', 'CLOSED') and total_rows > 0)
    throw 50104, 'Part of dw.fact_pathways is not compressed.', 1;
print 'Figures checked.';
go
