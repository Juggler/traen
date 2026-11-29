"""Prove a scheduled snapshot restores: the path a real loss of the database would take.

    python scripts/infra/snapshot_drill.py          # restore the newest snapshot as a copy, compare, delete it
    python scripts/infra/snapshot_drill.py --keep   # leave the copy for inspection

The six-hourly backups are volume snapshots of the whole instance (`traen-db_autobackup`, kept 14
days, `wiki/operations.md`), and a snapshot restores as a NEW instance, never into a database. The
monthly restore drill (`restore_drill.py`) proves a logical backup it takes itself and cannot prove
this. It runs on demand from `.github/workflows/snapshot-drill.yml` with the deployer key (the
owner's yes to one run, 2026-11-29). The steps:
1. Find the live instance and its newest `ready` snapshot.
2. Restore that snapshot as a new instance, `traen-db-snapshot-drill-<UTC stamp>`, on the
   snapshot's node type, without HA; wait until it is ready and time it.
3. Fence the copy's public endpoint to this machine's address alone (its ACL) before anything
   connects: the copy holds every athlete's data.
4. Count the live `traen` database and the copy's, both as `traen_owner` with the live password:
   the snapshot is the whole instance, so it carries every role, password and grant with it.
5. Compare (`compare`), report.
6. Delete the copy, unless `--keep`.

**What must match, and what may not.** The copy is the database as it was when the snapshot was
taken, up to six hours ago, so its row counts are listed beside the live ones and never fail the
drill. Its shape must equal the live database's: the same tables, each with the same row-level
security flags, the same forced-table and policy totals, the same Alembic head (a migration since
the snapshot fails it: run again after the next snapshot), and the same privileges, none exposed
(`restore_drill.census` reads them, read-only). A copy with no rows at all fails too.

**It only ever deletes the copy this run made.** The delete takes the instance this run's restore
returned, and refuses it unless its name carries the drill's prefix and it is neither the live
instance's name nor its id. A copy left by an earlier run (by its name prefix) is deleted first,
as `restore_drill.py` removes its leftover database. Every other instance is only ever read.

Output: table names, counts and timings, never rows, a host or a password. Exit 0 on success, 2 on
a mismatch, 1 on a failure.

Tests: `tests/traen/scripts/test_snapshot_drill.py`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.infra.bootstrap_db import libpq_url  # noqa: E402
from scripts.infra.restore_drill import INSTANCE_NAME, Census, census, instance_id  # noqa: E402
from scripts.infra.scw_cli import ScwError, json_out, secret_value  # noqa: E402

DATABASE = "traen"
SNAPSHOT_NAME = "traen-db_autobackup"
COPY_PREFIX = "traen-db-snapshot-drill-"
#: Where this machine learns its own public address, for the copy's ACL.
ADDRESS_URL = "https://api.ipify.org"

Scw = Callable[..., object]


def compare(live: Census, copy: Census) -> tuple[list[str], bool]:
    """The report lines and whether the copy's shape matches the live database (module docstring)."""
    lines: list[str] = []
    equal = changed = 0
    missing = sorted(set(live.counts) ^ set(copy.counts))
    for table in missing:
        side = "the copy" if table in live.counts else "the live database"
        lines.append(f"MISMATCH {table}: missing from {side}")
    for table in sorted(set(live.counts) & set(copy.counts)):
        if live.counts[table] == copy.counts[table]:
            equal += 1
        else:
            changed += 1
            lines.append(f"since the snapshot {table}: copy {copy.counts[table]}, live {live.counts[table]}")
    flag_drift = sorted(t for t in set(live.flags) & set(copy.flags) if live.flags[t] != copy.flags[t])
    for table in flag_drift:
        lines.append(f"MISMATCH flags {table}: live {live.flags[table]}, copy {copy.flags[table]}")
    for exposure in copy.exposures:
        lines.append(f"EXPOSED in the copy: {exposure}")
    privileges_ok = not copy.exposures and sorted(live.exposures) == sorted(copy.exposures)
    if sorted(live.exposures) != sorted(copy.exposures):
        lines.append(f"MISMATCH privileges: live {len(live.exposures)} exposures, copy {len(copy.exposures)}")
    totals_ok = (live.forced, live.policies, live.head) == (copy.forced, copy.policies, copy.head)
    if not totals_ok:
        lines.append(
            f"MISMATCH shape: forced {live.forced} vs {copy.forced}, policies {live.policies} vs "
            f"{copy.policies}, head {live.head} vs {copy.head}"
        )
    copy_rows, live_rows = sum(copy.counts.values()), sum(live.counts.values())
    empty = copy_rows == 0 and live_rows > 0
    if empty:
        lines.append("MISMATCH rows: the copy holds no rows")
    lines.append(
        f"{len(set(live.counts) | set(copy.counts))} tables: {equal} equal, {changed} changed since the snapshot, "
        f"{len(missing)} missing; rows copy {copy_rows}, live {live_rows}; forced {copy.forced}, "
        f"policies {copy.policies}, head {copy.head}"
    )
    return lines, not missing and not flag_drift and privileges_ok and totals_ok and not empty


def newest_snapshot(instance: str, scw: Scw) -> dict:
    """The live instance's newest `ready` scheduled snapshot."""
    found = [
        s for s in scw("rdb", "snapshot", "list", f"instance-id={instance}", "order-by=created_at_desc")
        if s.get("instance_id") == instance and s.get("name") == SNAPSHOT_NAME and s.get("status") == "ready"
    ]
    if not found:
        raise ScwError(f"no ready {SNAPSHOT_NAME} snapshot of {INSTANCE_NAME}")
    return max(found, key=lambda s: s["created_at"])


def public_endpoint(instance: dict) -> tuple[str, int] | None:
    """The address of an instance's public (load-balancer) endpoint, or None when it has none."""
    for endpoint in instance.get("endpoints") or []:
        if endpoint.get("load_balancer") is not None and endpoint.get("ip") and endpoint.get("port"):
            return endpoint["ip"], int(endpoint["port"])
    return None


def copy_url(owner_url: str, host: str, port: int) -> str:
    """The owner's libpq URL for the live `traen` database, pointed at the copy's endpoint."""
    parts = urlsplit(libpq_url(owner_url, DATABASE))
    credentials = parts.netloc.rpartition("@")[0]
    return parts._replace(netloc=f"{credentials}@{host}:{port}").geturl()


def delete_copy(copy: dict, live_id: str, scw: Scw, out: Callable[[str], None]) -> None:
    """Delete one drill copy; nothing that is not one can reach the call."""
    name = copy.get("name") or ""
    if copy.get("id") == live_id or name == INSTANCE_NAME or not name.startswith(COPY_PREFIX):
        raise RuntimeError(f"refusing to delete instance {name!r}: the drill deletes only its own copy")
    scw("rdb", "instance", "delete", copy["id"])
    out(f"cleanup: {name} deleted")


def own_address() -> str:
    with urllib.request.urlopen(ADDRESS_URL, timeout=20) as response:  # noqa: S310 (a fixed https URL)
        return response.read().decode().strip()


def drill(
    *, keep: bool = False, scw: Scw = json_out, count: Callable[[str], Census] = census,
    owner_url: Callable[[], str] = lambda: secret_value("DATABASE_URL"), address: Callable[[], str] = own_address,
    out: Callable[[str], None] = print, now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    clock: Callable[[], float] = time.monotonic,
) -> int:
    live_id = instance_id(scw)
    for leftover in scw("rdb", "instance", "list", f"name={COPY_PREFIX}"):
        if str(leftover.get("name", "")).startswith(COPY_PREFIX):
            out(f"{leftover['name']} is left from an earlier run; removing it first")
            delete_copy(leftover, live_id, scw, out)
    snapshot = newest_snapshot(live_id, scw)
    started = now()
    taken = dt.datetime.fromisoformat(snapshot["created_at"].replace("Z", "+00:00"))
    age_hours = (started - taken).total_seconds() / 3600
    out(f"snapshot {snapshot['id']}: taken {snapshot['created_at']} ({age_hours:.1f} h ago), "
        f"node {snapshot['node_type']}")
    url = owner_url()
    live = count(libpq_url(url, DATABASE))
    out(f"live ({DATABASE}): {len(live.counts)} tables, {sum(live.counts.values())} rows")
    name = f"{COPY_PREFIX}{started:%Y%m%dt%H%M%Sz}"
    restore_started = clock()
    copy = scw(
        "rdb", "snapshot", "restore", snapshot["id"], f"instance-name={name}", f"node-type={snapshot['node_type']}",
        "high-availability-mode=disabled",
    )
    copy = {**copy, "name": copy.get("name") or name}
    ok = False
    try:
        if copy["name"] != name:
            raise ScwError(f"the restore made an instance named {copy['name']!r}, not {name!r}")
        out(f"restoring as {name}")
        address_now = address()
        copy = scw("rdb", "instance", "wait", copy["id"], "timeout=60m")
        out(f"copy {copy.get('status')} after {(clock() - restore_started) / 60:.1f} min")
        if copy.get("status") != "ready":
            raise ScwError(f"the copy ended {copy.get('status')}, not ready")
        scw("rdb", "acl", "set", f"{address_now}/32", f"instance-id={copy['id']}",
            "descriptions.0=snapshot drill runner")
        if public_endpoint(copy) is None:
            scw("rdb", "endpoint", "create", copy["id"], "load-balancer=true")
        copy = scw("rdb", "instance", "wait", copy["id"], "timeout=30m")
        endpoint = public_endpoint(copy)
        if endpoint is None:
            raise ScwError("the copy has no public endpoint to reach it by")
        out("acl: the copy's endpoint admits this runner alone")
        restored = count(copy_url(url, *endpoint))
        out(f"copy ({DATABASE}): {len(restored.counts)} tables, {sum(restored.counts.values())} rows, "
            f"ready to read {(clock() - restore_started) / 60:.1f} min after the restore began")
        lines, ok = compare(live, restored)
        for line in lines:
            out(line)
    finally:
        if keep:
            out(f"--keep: {copy['name']} left in place; delete it when done")
        else:
            try:
                delete_copy(copy, live_id, scw, out)
            except (ScwError, RuntimeError) as exc:
                out(f"WARNING: cleanup failed ({exc}); delete the instance {copy['name']} by hand")
                ok = False
    return 0 if ok else 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Restore the newest scheduled snapshot as a copy, compare, delete it.")
    ap.add_argument("--keep", action="store_true", help="leave the copy in place for inspection")
    args = ap.parse_args(argv)
    try:
        return drill(keep=args.keep)
    except ScwError as exc:  # never carries a call's output (scw_cli)
        print(f"snapshot_drill: FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:  # libpq quotes the connection string: type and SQLSTATE only
        print(f"snapshot_drill: FAILED: {type(exc).__name__}, SQLSTATE {exc.sqlstate or 'none'}", file=sys.stderr)
        return 1
    except OSError as exc:  # the address lookup
        print(f"snapshot_drill: FAILED: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
