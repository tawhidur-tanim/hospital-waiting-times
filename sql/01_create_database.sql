-- Rebuilds the database from nothing.
use master;
go
if db_id('HospitalWaits') is not null
begin
    alter database HospitalWaits set single_user with rollback immediate;
    drop database HospitalWaits;
end;
create database HospitalWaits;
go
-- The source files can always be loaded again, so point-in-time backups aren't needed.
alter database HospitalWaits set recovery simple;
go
use HospitalWaits;
go
create schema staging;
go
create schema etl;
go
create schema dw;
go
create schema report;
go
