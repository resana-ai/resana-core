-- The bootstrap identity stays inside Postgres. Only the restricted database owner runs Core.
\getenv application_password RESANA_CORE_PASSWORD
CREATE ROLE resana_core LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'application_password';
CREATE DATABASE resana_core OWNER resana_core;
REVOKE ALL ON DATABASE resana_core FROM PUBLIC;
