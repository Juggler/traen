"""Prove the managed backups restore (milestone m002, TASK-009, ARCH-010, TEST-011).

    python scripts/infra/restore_drill.py          # backup, restore, compare, remove the copy
    python scripts/infra/restore_drill.py --keep   # leave restore_drill for inspection
    python scripts/infra/restore_drill.py --database traen_rehearsal   # the rehearsal copy, pre-cutover

It runs monthly in `.github/workflows/restore-drill.yml` with the deployer key, or locally
with the `scw` CLI's operator profile. The steps:
1. Count every table of the live `traen` database (before).
2. Take a managed backup of it. The backup expires after 7 days; the drill never deletes it.
3. Count the live database again (after).
4. Restore the backup into `restore_drill` on the same instance.
5. Grant `traen_owner` all privileges on it (`scw rdb privilege set`). A restored database
   belongs to Scaleway's `_rdb_superadmin`, so at first no traen role can connect.
6. Count `restore_drill` and compare.
7. Delete `restore_drill`, unless `--keep` is given.

**Counting under FORCE.** Every athlete table forces row-level security, so even its owner
sees only what a policy allows. Each table is counted in a transaction of its own that turns its
`FORCE` off, counts it and is rolled back, so the switch never commits. `ALTER TABLE` locks the
table against every read and write until that rollback: one at a time, each only for its own
count, and `lock_timeout` gives up after 5 s waiting for a table the app is using.

**Equal, or in flight.** The live database can change while the backup runs.
- A table whose count is the same before and after must restore to exactly that count.
- A table that changed during the backup must restore to a count between its two counts.

Anything else is a MISMATCH and fails the drill: a different count, a missing table, or a
difference in forced tables, policies or the Alembic head. On a quiet database every table
is equal.

**The privileges the restore carried in.** The drill grants nothing to `claude_readonly` or
`traen_app` on its copy (only `traen_owner`, to connect), so it compares what the backup itself
brought: every check of `traen/db/readonly_grants.py` (`privilege_audit`, read-only) on the live
database and on the copy, by object name. The copy fails the drill when it exposes anything (a
fenced object or a stored page's content readable by `claude_readonly`, an append-only table
writable by `traen_app`) or when its exposures differ from the live database's. A role that does
not exist on the instance is not checked.

**It only ever deletes `restore_drill`.** The name is a constant and is checked again before
the call. The live database is never named in a delete.

Output: table names and counts, never rows. Exit 0 on success, 2 on a mismatch, 1 on a
failure.

Tests: `tests/traen/scripts/test_restore_drill.py`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from collections.abc import Callable
from pathlib import Path

import psycopg
from psycopg import sql
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.infra.bootstrap_db import libpq_url  # noqa: E402
from scripts.infra.scw_cli import ScwError, json_out, secret_value  # noqa: E402
from traen.db import readonly_grants  # noqa: E402

#: The databases a drill may back up: production, and the rehearsal copy before the cutover.
LIVE_DATABASES = ("traen", "traen_rehearsal")
DRILL_DB = "restore_drill"
INSTANCE_NAME = "traen-db"
SCHEMAS = ("public",)
BACKUP_KEPT = dt.timedelta(days=7)

Scw = Callable[..., object]


class Census(BaseModel):
    """One database's shape and row counts, counted as the tables' owner."""

    counts: dict[str, int]
    forced: int
    policies: int
    head: str | None
    #: Per table: "rls+force", "rls" or "-" (relrowsecurity / relforcerowsecurity).
    flags: dict[str, str] = {}
    #: What breaks the read-only role's fence or the app role's append-only tables, by object name
    #: (`readonly_grants.privilege_audit`); empty when they hold or the roles do not exist.
    exposures: list[str] = []


def census(url: str) -> Census:
    """Count every table in `public`, and read the RLS shape.

    Each count runs through its own rolled-back `NO FORCE` window: the way a non-bypassing
    owner (Scaleway's `traen_owner`) sees every row.
    """
    with psycopg.connect(url, autocommit=True, connect_timeout=20) as conn:
        conn.execute("SET lock_timeout = '5s'")
        conn.execute("SET statement_timeout = '300s'")
        tables = conn.execute(
            "SELECT n.nspname, c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind = 'r' AND n.nspname = ANY(%s) ORDER BY 1, 2",
            (list(SCHEMAS),),
        ).fetchall()
        policies = conn.execute(
            "SELECT count(*) FROM pg_policies WHERE schemaname = ANY(%s)", (list(SCHEMAS),)
        ).fetchone()[0]
        head = None
        if conn.execute("SELECT to_regclass('public.alembic_version')").fetchone()[0]:
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            head = row[0] if row else None
        with conn.transaction(force_rollback=True), conn.cursor() as cur:  # reads only
            exposures = readonly_grants.privilege_audit(cur).exposures
        counts: dict[str, int] = {}
        for schema, table, _, forced in tables:
            name = sql.Identifier(schema, table)
            with conn.transaction(force_rollback=True):  # the NO FORCE window never commits
                if forced:
                    conn.execute(sql.SQL("ALTER TABLE {} NO FORCE ROW LEVEL SECURITY").format(name))
                count = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(name)).fetchone()[0]
            counts[f"{schema}.{table}"] = count
    flags = {f"{s}.{t}": "rls+force" if f else "rls" if r else "-" for s, t, r, f in tables}
    return Census(counts=counts, forced=sum(1 for *_, forced in tables if forced), policies=policies, head=head,
                  flags=flags, exposures=exposures)


def compare(before: Census, after: Census, restored: Census) -> tuple[list[str], bool]:
    """The report lines and whether the restore matches the live database."""
    lines: list[str] = []
    equal = in_flight = bad = 0
    for table in sorted(set(before.counts) | set(after.counts) | set(restored.counts)):
        b, a, r = before.counts.get(table), after.counts.get(table), restored.counts.get(table)
        if b is not None and b == a == r:
            equal += 1
        elif None not in (b, a, r) and b != a and min(b, a) <= r <= max(b, a):
            in_flight += 1
            lines.append(f"in flight {table}: live {b} -> {a} during the backup, restored {r}")
        else:
            bad += 1
            lines.append(f"MISMATCH {table}: live {b} -> {a}, restored {r}")
    flag_drift = sorted(t for t in set(after.flags) & set(restored.flags) if after.flags[t] != restored.flags[t])
    for table in flag_drift:
        lines.append(f"MISMATCH flags {table}: live {after.flags[table]}, restored {restored.flags[table]}")
    # The privileges the restore carried in: the read-only role's on the secret, fenced and
    # column-fenced objects, and the app role's on the append-only tables. A copy that exposes
    # anything, or differs from the live database, fails: the runbook's grants step must fix it.
    for exposure in restored.exposures:
        lines.append(f"EXPOSED in the restore: {exposure}")
    privileges_ok = not restored.exposures and sorted(after.exposures) == sorted(restored.exposures)
    if sorted(after.exposures) != sorted(restored.exposures):
        lines.append(f"MISMATCH privileges: live {len(after.exposures)} exposures, restored {len(restored.exposures)}")
    totals_ok = (after.forced, after.policies, after.head) == (restored.forced, restored.policies, restored.head)
    shape_ok = totals_ok and not flag_drift and privileges_ok
    if not totals_ok:
        lines.append(
            f"MISMATCH shape: forced {after.forced} vs {restored.forced}, policies {after.policies} vs "
            f"{restored.policies}, head {after.head} vs {restored.head}"
        )
    lines.append(
        f"{equal + in_flight + bad} tables: {equal} equal, {in_flight} in flight, {bad} mismatched; "
        f"forced {restored.forced}, policies {restored.policies}, head {restored.head}"
    )
    return lines, bad == 0 and shape_ok


def instance_id(scw: Scw) -> str:
    if os.environ.get("SCW_RDB_INSTANCE_ID"):
        return os.environ["SCW_RDB_INSTANCE_ID"]
    found = [i for i in scw("rdb", "instance", "list", f"name={INSTANCE_NAME}") if i["name"] == INSTANCE_NAME]
    if len(found) != 1:
        raise ScwError(f"expected one instance named {INSTANCE_NAME}, found {len(found)}")
    return found[0]["id"]


def database_names(instance: str, scw: Scw) -> set[str]:
    return {d["name"] for d in scw("rdb", "database", "list", f"instance-id={instance}")}


def drop_drill_database(instance: str, scw: Scw, out: Callable[[str], None]) -> None:
    """Delete `restore_drill`, the drill's own copy; nothing else can reach this call."""
    if DRILL_DB in LIVE_DATABASES or not DRILL_DB.startswith("restore_drill"):
        raise RuntimeError(f"refusing to delete {DRILL_DB!r}: the drill deletes only its own copy")
    scw("rdb", "database", "delete", f"instance-id={instance}", f"name={DRILL_DB}")
    scw("rdb", "instance", "wait", instance, "timeout=30m")
    out(f"cleanup: {DRILL_DB} deleted")


def drill(
    *, database: str = "traen", keep: bool = False, scw: Scw = json_out, count: Callable[[str], Census] = census,
    owner_url: Callable[[], str] = lambda: secret_value("DATABASE_URL"), out: Callable[[str], None] = print,
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
) -> int:
    if database not in LIVE_DATABASES:
        raise ScwError(f"refusing to drill {database!r}: not one of {', '.join(LIVE_DATABASES)}")
    instance = instance_id(scw)
    url = owner_url()
    live_url, drill_url = libpq_url(url, database), libpq_url(url, DRILL_DB)
    if DRILL_DB in database_names(instance, scw):
        out(f"{DRILL_DB} is left from an earlier run; removing it first")
        drop_drill_database(instance, scw, out)
    before = count(live_url)
    out(f"live before ({database}): {len(before.counts)} tables, {sum(before.counts.values())} rows")
    started = now()
    backup = scw(
        "rdb", "backup", "create", f"instance-id={instance}", f"database-name={database}",
        f"name=restore-drill-{started:%Y%m%dT%H%M%SZ}", f"expires-at={(started + BACKUP_KEPT):%Y-%m-%dT%H:%M:%SZ}",
    )
    backup = scw("rdb", "backup", "wait", backup["id"], "timeout=30m")
    out(f"backup {backup['id']}: {backup['status']}, {backup.get('size')} bytes")
    if backup["status"] != "ready":
        raise ScwError(f"backup {backup['id']} ended {backup['status']}, not ready")
    after = count(live_url)
    out(f"live after: {len(after.counts)} tables, {sum(after.counts.values())} rows")
    try:
        scw("rdb", "backup", "restore", backup["id"], f"instance-id={instance}", f"database-name={DRILL_DB}")
        scw("rdb", "instance", "wait", instance, "timeout=30m")
        scw("rdb", "privilege", "set", f"instance-id={instance}", f"database-name={DRILL_DB}",
            "user-name=traen_owner", "permission=all")
        out(f"privilege: traen_owner granted all on {DRILL_DB}")
        lines, ok = compare(before, after, count(drill_url))
        for line in lines:
            out(line)
    finally:
        if keep:
            out(f"--keep: {DRILL_DB} left in place; delete it when done")
        else:
            try:
                if DRILL_DB in database_names(instance, scw):
                    drop_drill_database(instance, scw, out)
            except ScwError as exc:
                out(f"WARNING: cleanup failed ({exc}); delete {DRILL_DB} by hand")
    return 0 if ok else 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Back up a traen database, restore the backup, compare, clean up.")
    ap.add_argument("--database", choices=LIVE_DATABASES, default="traen",
                    help="the database to drill (default traen; traen_rehearsal before the cutover)")
    ap.add_argument("--keep", action="store_true", help=f"leave {DRILL_DB} in place for inspection")
    args = ap.parse_args(argv)
    try:
        return drill(database=args.database, keep=args.keep)
    except ScwError as exc:  # never carries a call's output (scw_cli)
        print(f"restore_drill: FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:  # libpq quotes the connection string: type and SQLSTATE only
        print(f"restore_drill: FAILED: {type(exc).__name__}, SQLSTATE {exc.sqlstate or 'none'}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
