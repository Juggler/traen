-- The read-only production role for Claude Code sessions (issue #385).
--
-- Run it as the database owner: on Scaleway that is traen_owner, through
-- `python scripts/infra/bootstrap_db.py grants`, which also sets the password from the
-- CLAUDE_READONLY_URL secret, and in the same transaction applies the table grants
-- (SELECT on every table, the secret and fenced ones revoked, the stored pages' content
-- closed), which live in traen/db/readonly_grants.py, the one place that names what is fenced.
-- `traen coach upgrade` re-applies those grants after every migration when this role exists,
-- so a new table needs no re-run of this file. Run it from the current `main` only.
--
-- The grants are the hard limit: SELECT, nothing else. The role settings are guard
-- rails. NOBYPASSRLS keeps tenancy implicit, as it is for the app role traen_app:
-- `users` and `athletes` answer unscoped, and every athlete-owned table errors until
-- the session names an athlete with
--     SELECT set_config('app.athlete_id', '<athlete uuid>', false);
-- (session-level: the transaction-local form the app uses is lost on the first rollback).

-- No BEGIN/COMMIT: bootstrap_db.py runs this file and the grants in one transaction.

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'claude_readonly') THEN
    CREATE ROLE claude_readonly LOGIN NOBYPASSRLS CONNECTION LIMIT 3;
  END IF;
END
$$;

ALTER ROLE claude_readonly SET default_transaction_read_only = on;
ALTER ROLE claude_readonly SET statement_timeout = '30s';
ALTER ROLE claude_readonly SET idle_in_transaction_session_timeout = '60s';

DO $$
BEGIN
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO claude_readonly', current_database());
END
$$;

-- The password is in no file and never in git: `bootstrap_db.py grants` sets it from the
-- CLAUDE_READONLY_URL secret, whose value Terraform generates.
--
-- To check the role is what this file says:
--     SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb
--       FROM pg_roles WHERE rolname = 'claude_readonly';             -- f, f, f, f
--     SELECT roleid::regrole FROM pg_auth_members
--      WHERE member = 'claude_readonly'::regrole;                     -- no rows
--     SELECT has_table_privilege('claude_readonly', 'garmin_credentials', 'SELECT'),
--            has_schema_privilege('claude_readonly', 'public', 'CREATE');  -- f, f
