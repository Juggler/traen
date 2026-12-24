"""`traen sync` — pull Garmin data into Postgres, per athlete (step 6).

Each athlete syncs through their own stored, encrypted Garmin Personal API key (pasted on the
Profile screen; WORKLOG D272). Target one athlete with `--athlete <subject>` or every provisioned
athlete with `--all`. After each
athlete's pull, the pages they open are rebuilt here, so the next view is a hit
(`traen.pages.rebuild`; nothing while the page cache is off).
"""

import json
import sys
from typing import Annotated, Optional

import typer


class _Skipped(Exception):
    """The athlete's pull did not run and did not fail: another pull for them was landing."""


def _sync_one(name: str, athlete_id, days: int | None) -> dict | None:
    """One athlete's pull, in their scope: its stats (what arrived, by key, is the tool's to name),
    or None after saying on stderr why it failed. Raises ``_Skipped`` while another pull for the
    athlete (the dashboard's, the ``sync_now`` tool's) holds their pull lock: that pull lands the
    same data, so the skip is said on stderr and is not a failure. ``name`` is how the output names
    the athlete (``traen.commands.subject.athlete_targets``)."""
    from traen.db.context import use_athlete
    from traen.db.errors import safe_text
    from traen.garmin.service import GarminAuthError, GarminNotOnboarded, PullAlreadyRunning, sync_current_athlete

    try:
        with use_athlete(athlete_id):
            stats = sync_current_athlete(days=days)
        stats.pop("arrived", None)
        return stats
    except PullAlreadyRunning:
        typer.echo(f"{name}: a pull is already running — skipped", err=True)
        raise _Skipped from None
    except GarminNotOnboarded:
        typer.echo(f"{name}: no Garmin key stored — Garmin is not connected for them", err=True)
    except GarminAuthError as exc:
        typer.echo(f"{name}: {safe_text(exc)}", err=True)
    except Exception as exc:  # noqa: BLE001 — one athlete must never abort the rest
        # The Job's log keeps this line: never a database error's text (traen.db.errors).
        typer.echo(f"{name}: sync failed: {safe_text(exc)}", err=True)
    return None


def sync(
    days: Annotated[
        Optional[int],
        typer.Option(help="Sync window in days back from today. Default: since the last completed sync."),
    ] = None,
    athlete: Annotated[Optional[str], typer.Option("--athlete", help="Sync one provisioned subject.")] = None,
    all_athletes: Annotated[bool, typer.Option("--all", help="Sync every provisioned athlete.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Emit results as JSON on stdout.")] = False,
) -> None:
    """Pull activities and wellness from Garmin into Postgres and compute training
    metrics. Idempotent: re-running never duplicates data. Run before any analysis."""
    from traen.commands.subject import athlete_targets
    from traen.db.context import require_explicit_athlete
    from traen.db.locks import athlete_batch
    from traen.pages.rebuild import rebuild_pages
    from traen.sync.own_hr import refresh_own_hr
    from traen.sync.settled_loads import settle_ride_loads

    if bool(athlete) == all_athletes:
        raise typer.BadParameter("pass exactly one of --athlete <subject> or --all")
    # Multi-tenant entry point: a forgotten athlete scope must error, never
    # fall back to the CLI's default tenant.
    require_explicit_athlete()

    # Under --all (the mirror-sync Job) each athlete is named by id, never by subject: the output is the Job's log.
    targets = athlete_targets(None if all_athletes else athlete)
    results: list[tuple[str, dict]] = []  # (the athlete's name in the output, their JSON entry)
    failures = 0
    # One CLI sync at a time, machine-wide (advisory lock, see traen/db/locks.py):
    # serializes overlapping mirror-sync fires — the job the retired sync.yml's
    # `concurrency: group: sync` did — and lets the deploy gate (`db wait-idle`)
    # wait a sync out instead of a deploy killing it mid-pull. The app's in-process sync-now path is
    # deliberately not behind this lock.
    from traen.db.locks import SYNC_RUN_LOCK_KEY, hold_advisory_lock

    with hold_advisory_lock(SYNC_RUN_LOCK_KEY, lock_timeout_s=20 * 60, what="sync"):
        for name, athlete_id in targets:
            if athlete_id is None:
                typer.echo(f"{name}: not a provisioned user — skipping", err=True)
                failures += 1
                continue
            # The athlete's batch: the pull, their own heart-rate line fitted on what it brought
            # (traen.sync.own_hr), their past rides' loads on the power curve as it now reads them
            # (traen.sync.settled_loads), then their opened pages rebuilt here, on this
            # machine, while the web's rebuilder waits (traen.pages.rebuild). A failed pull may
            # still have written, so the rebuild runs either way; a page already current is skipped.
            with athlete_batch(athlete_id):
                try:
                    result = _sync_one(name, athlete_id, days)
                except _Skipped:
                    # No rebuild over a pull still writing: the web's page rebuilder takes that
                    # pull's writes once no batch holds the athlete (traen/app/page_rebuilder.py).
                    continue
                refresh_own_hr(athlete_id)
                settle_ride_loads(athlete_id)
                rebuild_pages(athlete_id, "sync")
            if result is None:
                failures += 1
                continue
            results.append((name, {"athlete": str(athlete_id), **result}))

    if as_json:
        sys.stdout.write(json.dumps([r for _, r in results]) + "\n")
        sys.stdout.flush()
    else:
        for name, r in results:
            line = (
                f"{name}: {r['new_activities']} new activities, "
                f"{r['transformed']} transformed, {r['wellness_days']} wellness days"
            )
            if r.get("transform_failed"):
                line += f" (WARNING: {r['transform_failed']} failed to transform — retry next sync)"
            typer.echo(line)
        if not results:
            typer.echo("no athletes synced")
    # A run where nothing synced is a FAILURE, not a quiet no-op — a green
    # scheduled sync that pulled nothing hides a stale mirror for weeks. A skip
    # (another pull for the athlete was landing) is neither a result nor a failure;
    # `traen doctor --all`, run after the sync, still catches a feed that went dead.
    if failures and not results:
        raise typer.Exit(1)
