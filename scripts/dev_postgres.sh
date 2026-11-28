#!/usr/bin/env bash
# Bring up a local Postgres for traen development + tests, and (re)create the
# dev and test databases. The container/host is ephemeral, so this is safe to
# re-run — it drops and recreates the traen roles/databases from scratch.
#
# Produces two databases owned by role `traen`:
#   - traen        (dev / app)
#   - traen_test   (pytest; wiped per run)
# plus, once the parallel suite has run, one traen_test_<worker> per xdist worker,
# which the suite creates itself.
#
# App connection string (also the default in traen.config):
#   postgresql+psycopg://traen:traen@localhost:5432/traen
set -euo pipefail

echo "==> Ensuring the PostgreSQL 16 cluster is running"
if ! pg_lsclusters 2>/dev/null | grep -q "16  main.*online"; then
    pg_ctlcluster 16 main start || service postgresql start
    sleep 2
fi
pg_lsclusters

echo "==> (Re)creating role + databases"
# Dropped first, the per-worker databases before the role, which cannot go while it owns any;
# then made as every other setup makes them (scripts/test_db.sql, which says why each attribute).
sudo -u postgres psql -X -v ON_ERROR_STOP=1 <<'SQL'
SELECT format('DROP DATABASE %I', datname) FROM pg_database WHERE datname LIKE 'traen\_test\_%' \gexec
DROP DATABASE IF EXISTS traen;
DROP DATABASE IF EXISTS traen_test;
DROP ROLE IF EXISTS traen;
SQL
sudo -u postgres psql -X -v ON_ERROR_STOP=1 < "$(dirname "$0")/test_db.sql"

echo "==> Done. Connect with:"
echo "    postgresql+psycopg://traen:traen@localhost:5432/traen"
