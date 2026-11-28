"""Create traen's database and roles on Scaleway Managed PostgreSQL (m002, TASK-005).

    python scripts/infra/bootstrap_db.py init     # the database, traen_app, default privileges
    python scripts/infra/bootstrap_db.py grants   # after a restore: table grants + claude_readonly
    python scripts/infra/bootstrap_db.py posture  # print every role's attributes (no secrets)
    python scripts/infra/bootstrap_db.py init --database traen_rehearsal   # the rehearsal copy

Everything runs as ``traen_owner``, Scaleway's admin user: CREATEROLE + CREATEDB, never
superuser or BYPASSRLS (the 2026-10-02 trial showed it can hold or grant neither). So the
``traen`` database is created BY traen_owner and therefore owned by it — what the PG15+
public-schema rules need for migrations — and the two non-admin roles are created with SQL,
exactly as the trial validated:

- ``traen_app``: LOGIN NOBYPASSRLS, the runtime role, with default privileges so every
  table a migration creates is readable and writable by it (FIT-003, SEC-001); ``grants``
  then takes UPDATE and DELETE back on the append-only tables (``traen/db/readonly_grants.py``);
- ``claude_readonly``: created by scripts/prod_readonly_role.sql (SELECT only, the secret and
  fenced objects revoked, read-only session defaults; SEC-002).

``grants`` ends by running every privilege check read-only and exits 1 on any exposure. Run it
from the current ``main`` only: an older checkout's grant block re-opens the fence (security.md).

Passwords come from the Terraform-generated Secret Manager values (DATABASE_URL,
APP_DATABASE_URL, CLAUDE_READONLY_URL under /traen), read through the ``scw`` CLI's active
profile, and are never printed: SQL that carries one is composed with ``psycopg.sql`` and
only its outcome is reported.

``--database`` names the target: ``traen`` (the default; production) or ``traen_rehearsal``, the
pre-cutover copy of 2026-10-03, which no runtime uses.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.infra.scw_cli import ScwError, secret_value  # noqa: E402
from traen.db import readonly_grants  # noqa: E402

READONLY_SQL = ROOT / "scripts" / "prod_readonly_role.sql"
#: Schemas whose tables the runtime role reads and writes.
APP_SCHEMAS = ("public",)
#: The databases this script may create or grant on.
DATABASES = ("traen", "traen_rehearsal")


def libpq_url(url: str, database: str | None = None) -> str:
    """A SQLAlchemy URL (postgresql+psycopg://…) as a libpq one, optionally for another database."""
    parts = urlsplit(url.replace("postgresql+psycopg://", "postgresql://", 1))
    path = f"/{database}" if database else parts.path
    return parts._replace(path=path).geturl()


def password_of(url: str) -> str:
    password = urlsplit(url).password
    if not password:
        raise SystemExit("bootstrap_db: a database URL secret has no password")
    return unquote(password)


def role_exists(cur: psycopg.Cursor, role: str) -> bool:
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
    return cur.fetchone() is not None


def init(database: str) -> None:
    owner_url = secret_value("DATABASE_URL")
    app_password = password_of(secret_value("APP_DATABASE_URL"))
    admin = psycopg.connect(libpq_url(owner_url, "rdb"), autocommit=True, connect_timeout=20)
    with admin as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
        if cur.fetchone() is None:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            print(f"created database {database} (owner traen_owner)")
        else:
            print(f"database {database} exists")
        verb = "ALTER" if role_exists(cur, "traen_app") else "CREATE"
        cur.execute(
            sql.SQL("{} ROLE traen_app LOGIN NOBYPASSRLS PASSWORD {}").format(sql.SQL(verb), sql.Literal(app_password))
        )
        print(f"{verb} ROLE traen_app LOGIN NOBYPASSRLS (password from APP_DATABASE_URL)")
    target = psycopg.connect(libpq_url(owner_url, database), autocommit=True, connect_timeout=20)
    with target as conn, conn.cursor() as cur:
        cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO traen_app").format(sql.Identifier(database)))
        apply_default_privileges(cur)
        print("default privileges: tables and sequences traen_owner creates in public are traen_app's to use")


def apply_default_privileges(cur: psycopg.Cursor) -> None:
    """Every table and sequence traen_owner creates in public is traen_app's to use."""
    cur.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE traen_owner IN SCHEMA public "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO traen_app"
    )
    cur.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE traen_owner IN SCHEMA public "
        "GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO traen_app"
    )


def apply_app_grants(cur: psycopg.Cursor) -> list[str]:
    """The app role's DML on what exists, then its append-only tables taken back and checked.

    Runs inside the caller's transaction, so the blanket grant and the revoke land together or not
    at all (``readonly_grants.apply_append_only`` raises on a privilege left). Returns the
    application schemas found.
    """
    role = sql.Identifier(readonly_grants.APP_ROLE)
    cur.execute("SELECT nspname FROM pg_namespace WHERE nspname = ANY(%s)", (list(APP_SCHEMAS),))
    present = [row[0] for row in cur.fetchall()]
    for schema in present:
        ident = sql.Identifier(schema)
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(ident, role))
        cur.execute(
            sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(ident, role)
        )
        cur.execute(sql.SQL("GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA {} TO {}").format(ident, role))
    readonly_grants.apply_append_only(cur)
    return present


def apply_readonly_role(cur: psycopg.Cursor, readonly_password: str) -> readonly_grants.GrantWarnings:
    """claude_readonly as the repo defines it, inside the caller's transaction.

    The role comes from scripts/prod_readonly_role.sql and its grants from
    traen/db/readonly_grants.py (the fence `traen coach upgrade` re-applies after each migration);
    both and the password run in the caller's one transaction, so a failure leaves the role as it was.
    """
    cur.execute(READONLY_SQL.read_text(encoding="utf-8"))
    warnings = readonly_grants.apply_readonly_grants(cur)
    cur.execute(sql.SQL("ALTER ROLE claude_readonly PASSWORD {}").format(sql.Literal(readonly_password)))
    return warnings


def _failure(exc: Exception) -> str:
    # Our own checks name objects and roles only; a database error is its type and SQLSTATE (libpq
    # can quote the connection string).
    if isinstance(exc, readonly_grants.FenceError):
        return f"{type(exc).__name__}: {exc}"
    return f"{type(exc).__name__}, SQLSTATE {getattr(exc, 'sqlstate', None) or 'none'}"


def apply_grants(cur: psycopg.Cursor, readonly_password: str) -> int:
    """The restore runbook's step: the app role, then the read-only role, then every check read-only.

    Each of the first two is one transaction, attempted whatever the other did. The last runs every
    check in a READ ONLY transaction, whatever the two did: in a restored database the read-only block
    can roll back (an object another role owns refuses the owner's blanket grant), and the role then
    keeps whatever privileges the restore brought. Returns 0 when everything holds, 1 otherwise.
    """
    failed = False
    try:
        with cur.connection.transaction():
            present = apply_app_grants(cur)
        print(f"{readonly_grants.APP_ROLE} granted DML on every table and sequence in {', '.join(present)}; "
              f"append-only: {', '.join(readonly_grants.APPEND_ONLY_TABLES)}; no delete: "
              f"{', '.join(readonly_grants.NO_DELETE_TABLES)}")
    except (readonly_grants.FenceError, psycopg.Error) as exc:
        print(f"FAILED {readonly_grants.APP_ROLE} grants (rolled back): {_failure(exc)}", file=sys.stderr)
        failed = True
    try:
        with cur.connection.transaction():
            warnings = apply_readonly_role(cur, readonly_password)
        print("claude_readonly refreshed by scripts/prod_readonly_role.sql; password set from CLAUDE_READONLY_URL")
        # Warnings, never a failure: what is fenced on purpose is left out of them.
        if warnings.unreadable:
            print(f"warning: claude_readonly cannot read {', '.join(warnings.unreadable)}", file=sys.stderr)
        for kind, columns in (("missing", warnings.missing_columns), ("unlisted", warnings.unlisted_columns)):
            if columns:
                print(f"warning: {kind} readable columns {', '.join(columns)}", file=sys.stderr)
    except (readonly_grants.FenceError, psycopg.Error) as exc:
        print(f"FAILED claude_readonly grants (rolled back): {_failure(exc)}", file=sys.stderr)
        failed = True
    with cur.connection.transaction():
        cur.execute("SET TRANSACTION READ ONLY")
        audit = readonly_grants.privilege_audit(cur)
    for exposure in audit.exposures:
        print(f"EXPOSED {exposure}", file=sys.stderr)
    checked = [r for r, ok in ((readonly_grants.READONLY_ROLE, audit.readonly_checked),
                               (readonly_grants.APP_ROLE, audit.app_checked)) if ok]
    print(f"checked read-only: {', '.join(checked) or 'no role'}; {len(audit.exposures)} exposures")
    return 1 if failed or audit.exposures else 0


def grants(database: str) -> int:
    owner_url = secret_value("DATABASE_URL")
    readonly_password = password_of(secret_value("CLAUDE_READONLY_URL"))
    target = psycopg.connect(libpq_url(owner_url, database), autocommit=True, connect_timeout=20)
    with target as conn, conn.cursor() as cur:
        return apply_grants(cur, readonly_password)


def posture(database: str) -> None:
    owner_url = secret_value("DATABASE_URL")
    with psycopg.connect(libpq_url(owner_url, database), connect_timeout=20) as conn, conn.cursor() as cur:
        cur.execute("SHOW server_version")
        print("server_version:", cur.fetchone()[0])
        cur.execute(
            "SELECT rolname, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolcanlogin FROM pg_roles "
            "WHERE rolname IN ('traen_owner', 'traen_app', 'claude_readonly') ORDER BY 1"
        )
        print("role (super, bypassrls, createrole, createdb, login):")
        for name, *flags in cur.fetchall():
            print(f"  {name}: {tuple(flags)}")
        cur.execute("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()")
        print("database owner:", cur.fetchone()[0])


def main(argv: list[str]) -> int:
    commands = {"init": init, "grants": grants, "posture": posture}
    ap = argparse.ArgumentParser(description="Create traen's database and roles on Scaleway.")
    ap.add_argument("command", choices=sorted(commands))
    ap.add_argument("--database", choices=DATABASES, default="traen")
    args = ap.parse_args(argv)
    try:
        return commands[args.command](args.database) or 0
    except ScwError as exc:
        print(f"bootstrap_db: {exc}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:  # libpq quotes the connection string: type and SQLSTATE only
        print(f"bootstrap_db: {type(exc).__name__}, SQLSTATE {exc.sqlstate or 'none'}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
