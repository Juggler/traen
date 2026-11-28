-- The role and the two databases traen's dev and test runs use, each created when missing.
--
--   psql -X -v ON_ERROR_STOP=1 < scripts/test_db.sql        (as a superuser, the file on stdin)
--
-- `traen` owns `traen` (dev and app) and `traen_test` (pytest), and is NOT a superuser: a
-- superuser bypasses row-level security even under FORCE ROW LEVEL SECURITY and would prove no
-- tenant isolation. CREATEDB: every xdist worker creates its own traen_test_<worker> database
-- (tests/traen/conftest.py). CREATEROLE: the privilege tests log in as stand-in roles they
-- create and drop (tests/traen/db/test_privilege_login.py), safe only on PostgreSQL 16 or later
-- (before 16 it could grant any non-superuser role, the predefined pg_* ones included), which the
-- first statement asserts. Neither attribute bypasses row-level security. Both are granted to a
-- role an earlier setup made without them.
--
-- Idempotent and never drops: scripts/cloud_bootstrap.sh runs it at every session start.
-- scripts/dev_postgres.sh drops the databases and the role first, on purpose. CI's two suites
-- (checks.yml, time-travel.yml) run it on their fresh clusters. On stdin, not `-f`, so a
-- `sudo -u postgres psql` never needs to read the checkout.
DO $$ BEGIN IF current_setting('server_version_num')::int < 160000 THEN
  RAISE EXCEPTION 'CREATEROLE for the test role needs PostgreSQL 16 or later';
END IF; END $$;
SELECT 'CREATE ROLE traen LOGIN PASSWORD ''traen'''
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'traen')\gexec
ALTER ROLE traen CREATEDB CREATEROLE;
SELECT format('CREATE DATABASE %I OWNER traen', db)
  FROM unnest(ARRAY['traen', 'traen_test']) AS db
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = db)\gexec
