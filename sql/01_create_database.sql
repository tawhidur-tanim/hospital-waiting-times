-- Rebuilds the database from nothing.
USE master;
GO
IF DB_ID('HospitalWaits') IS NOT NULL
BEGIN
    ALTER DATABASE HospitalWaits SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
    DROP DATABASE HospitalWaits;
END;
CREATE DATABASE HospitalWaits;
GO
-- The source files can always be loaded again, so point-in-time backups aren't needed.
ALTER DATABASE HospitalWaits SET RECOVERY SIMPLE;
GO
USE HospitalWaits;
GO
CREATE SCHEMA staging;
GO
CREATE SCHEMA etl;
GO
CREATE SCHEMA dw;
GO
CREATE SCHEMA report;
GO
