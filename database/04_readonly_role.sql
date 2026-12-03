-- =====================================================================
-- FabMetric: read-only login role for the agent and the SQL console.
--
-- Run once as a superuser (e.g. postgres), choosing your own password:
--   psql -U postgres -d fabmetric -1 -v ro_password='choose-a-password' -f 04_readonly_role.sql
-- Then put DB_RO_USER=fabmetric_ro and DB_RO_PASSWORD=<that password> in app/.env.
--
-- Re-runnable: creates the role if it is missing, then re-applies its
-- password, settings and grants. The password is passed in, never stored here.
-- =====================================================================

\set ON_ERROR_STOP on

\if :{?ro_password}
\else
    \warn 'ro_password is not set. Run with: -v ro_password=your-password'
    \quit
\endif

-- Create the role only if it does not exist yet.
SELECT 'CREATE ROLE fabmetric_ro LOGIN'
WHERE  NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fabmetric_ro') \gexec

-- A plain login role: no superuser, cannot create databases or roles.
ALTER ROLE fabmetric_ro WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
                            PASSWORD :'ro_password';

-- Every session of this role is read-only and has a statement timeout,
-- even if the client forgets to set them.
ALTER ROLE fabmetric_ro SET default_transaction_read_only = on;
ALTER ROLE fabmetric_ro SET statement_timeout = '15s';

-- May connect to this database and read the tables in schema public; nothing else.
SELECT format('GRANT CONNECT ON DATABASE %I TO fabmetric_ro', current_database()) \gexec
GRANT USAGE  ON SCHEMA public TO fabmetric_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO fabmetric_ro;

-- Tables created later by the role running this script (e.g. re-running
-- fabmetric_schema.sql, which drops and recreates every table) are readable too.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO fabmetric_ro;
