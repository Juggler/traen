"""`traen db` — database maintenance (re-transform, repredict, the deploy gate)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

import typer

from traen.enums import SportType

db_app = typer.Typer(no_args_is_help=True, help="Database maintenance.")


def mark_unprocessed(session, since, sport=None) -> int:
    """Flag raw activities for re-transform: all of them without a scope, else those
    ``traen.sync.retransform_dry_run.scoped_raw_ids`` selects for ``since`` and ``sport``."""
    from sqlalchemy import update

    from traen.db.models import RawActivity
    from traen.sync.retransform_dry_run import scoped_raw_ids

    stmt = update(RawActivity)
    if (ids := scoped_raw_ids(since, sport)) is not None:
        stmt = stmt.where(RawActivity.id.in_(ids))
    result = session.execute(stmt.values(processed=False))
    session.commit()
    return result.rowcount


@db_app.command("retransform")
def db_retransform(
    since: Annotated[
        datetime | None,
        typer.Option("--since", help="Only activities started on/after this date (YYYY-MM-DD).", formats=["%Y-%m-%d"]),
    ] = None,
    all_history: Annotated[
        bool, typer.Option("--all-history", help="Re-transform the entire history.")
    ] = False,
    sport: Annotated[
        SportType | None,
        typer.Option(
            "--sport",
            help="With --since or --all-history: only activities stored as this sport, plus what was already queued.",
        ),
    ] = None,
    athlete: Annotated[
        str | None, typer.Option("--athlete", help="Re-transform one provisioned subject.")
    ] = None,
    all_athletes: Annotated[
        bool, typer.Option("--all-athletes", help="Re-transform every provisioned athlete.")
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Transform in memory on a read-only connection and print the reload diff as JSON; write nothing.",
        ),
    ] = False,
    detail: Annotated[
        bool,
        typer.Option(
            "--detail", help="With --dry-run: also list each activity whose load, basis, label or fields change."
        ),
    ] = False,
    reverse: Annotated[
        bool,
        typer.Option(
            "--reverse",
            help="With --dry-run: run the same raws in reverse order; every figure must come out the same.",
        ),
    ] = False,
) -> None:
    """Rebuild derived activity rows (results, splits, peaks, streams, adherence)
    from the stored raw payloads + FIT bytes — no Garmin calls.

    THE sanctioned re-derivation after a threshold declaration (audit §2.1).
    Every activity is transformed against the anchors and zones that were in
    force ON ITS OWN DAY, so `--since <declaration date>` re-derives exactly
    the activities the new anchor covers and history before it keeps the
    anchors it had. A sync transforms only new or changed activities: a
    declaration queues its sport's Garmin activities of the last 180 days for
    the next sync, and older activities and manual logs change only when this
    runs. Also the step after a transformer
    change, a timezone change (plan links and supersession are keyed at
    transform time) or the rich-sync schema upgrade.

    `--sport` narrows either scope to the activities stored as that sport (a rule that
    moved one sport alone). The run still transforms what was already queued, of any
    sport, and `--dry-run` selects and reports the same.

    `--dry-run` computes what it would change and writes nothing
    (`traen.sync.retransform_dry_run`): the same transform, in memory, in a
    session whose every transaction is read-only. The plan and registry reads
    along the way (`plan_compare`'s week files, the subject lookup) go through
    the runtime engine and only read; against production, run it with a DSN
    that forces read-only (`options=-c default_transaction_read_only=on`) so
    every connection is. It prints one JSON object keyed by athlete id (never
    the login, which is an email) — per sport the load before and after with
    its basis mix, the HR-based load, CTL (all sports and runs) before and
    after, `plan_compare`'s run load deltas over the last 8 weeks, per sport
    the executed labels and the other fields that change, and the anchors the
    run resolved — ids, dates, labels and numbers only (the full list is the
    module's). `--detail` adds each activity that changes. It runs the raws in
    the real run's order, `--reverse` in reverse (the figures must not move),
    and reports its progress on stderr."""
    from sqlalchemy import select

    from traen.db.context import require_explicit_athlete, use_athlete
    from traen.db.identity import User
    from traen.db.session import open_session
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id
    from traen.sync.service import SyncService
    from traen.sync.settled_loads import settle_ride_loads

    if (since is None) == (not all_history):
        typer.echo("error: pass exactly one of --since YYYY-MM-DD or --all-history", err=True)
        raise typer.Exit(2)
    if bool(athlete) == all_athletes:
        typer.echo("error: pass exactly one of --athlete SUBJECT or --all-athletes", err=True)
        raise typer.Exit(2)

    require_explicit_athlete()
    if all_athletes:
        with open_session() as session:
            targets = list(session.execute(select(User.subject).order_by(User.subject)).scalars())
    else:
        targets = [athlete]

    since_date = since.date() if since else None
    if dry_run:
        _dry_run(targets, since_date, sport=sport, detail=detail, reverse=reverse)
        return
    for flag, given in (("--detail", detail), ("--reverse", reverse)):
        if given:
            typer.echo(f"error: {flag} belongs to --dry-run", err=True)
            raise typer.Exit(2)
    failures = 0
    for subject in targets:
        try:
            athlete_id = resolve_athlete_id(subject)
        except UnknownSubjectError:
            typer.echo(f"{subject}: not a provisioned user", err=True)
            failures += 1
            continue
        with use_athlete(athlete_id), open_session() as session:
            n = mark_unprocessed(session, since_date, sport)
            stats = SyncService(session, match_plan=True).retransform()
        settle_ride_loads(athlete_id)
        typer.echo(
            f"{subject}: marked {n}; retransformed {stats['transformed']} ok, "
            f"{stats['transform_failed']} failed"
        )
        failures += int(stats["transform_failed"] > 0)
    if failures:
        raise typer.Exit(3)


def _dry_run(
    subjects: list[str], since: date | None, *, sport: SportType | None, detail: bool, reverse: bool
) -> None:
    """Print each subject's reload diff (``--dry-run``); nothing is written.

    It reads at the live schema (``traen.db.live_schema``): the design session runs it on
    production before the merge, and production sits at main's Alembic head until then,
    so what the branch maps and the database lacks reads as None or empty on the stored
    side, and stderr names it."""
    import json

    from traen.db.context import use_athlete
    from traen.db.live_schema import at_live_schema
    from traen.db.session import create_read_only_engine, session_scope
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id
    from traen.sync.retransform_dry_run import retransform_dry_run

    engine = create_read_only_engine()
    out: dict[str, dict] = {}
    failures = 0
    try:
        with at_live_schema(engine) as gap:
            if not gap.empty:
                typer.echo(gap.describe(), err=True)
            for subject in subjects:
                try:
                    athlete_id = resolve_athlete_id(subject)
                except UnknownSubjectError:
                    typer.echo(f"{subject}: not a provisioned user", err=True)
                    failures += 1
                    continue
                with use_athlete(athlete_id), session_scope(engine) as session:
                    report = retransform_dry_run(session, since=since, sport=sport, detail=detail, reverse=reverse)
                # Keyed by the athlete id, never the subject: a subject is the login, an email
                # in production, and this output is recorded in the repo (the runbook's census).
                out[str(athlete_id)] = report.model_dump(mode="json")
    finally:
        engine.dispose()
    typer.echo(json.dumps(out, indent=2))
    if failures:
        raise typer.Exit(3)


@db_app.command("load-census")
def db_load_census(
    athlete: Annotated[str, typer.Option("--athlete", help="The provisioned subject to read.")],
) -> None:
    """Print one athlete's load census on a read-only connection; write nothing.

    What the stored load rests on (`traen.sync.load_census` names every section): the basis
    mix per sport and year with the flat-rate rules told apart, load per hour by basis and by
    executed label, the plan's forecast on each matched session's own day against its load,
    how the anchors each day was scored on were admitted and how old they were, and device
    recordings that overlap. One compact JSON line per section, `{"athlete", "section", "data"}`,
    keyed by the athlete id (never the login, an email), so each line stays under a log
    line's limit; progress goes to stderr. It reads at the code's schema, so it runs on a
    deployed build; against production, with a DSN that forces read-only, as
    `retransform --dry-run`."""
    import json
    import sys

    from traen.db.context import require_explicit_athlete, use_athlete
    from traen.db.session import create_read_only_engine, session_scope
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id
    from traen.sync.load_census import load_census

    require_explicit_athlete()
    try:
        athlete_id = resolve_athlete_id(athlete)
    except UnknownSubjectError:
        typer.echo("not a provisioned user", err=True)
        raise typer.Exit(3) from None

    def progress(stage: str, done: int, total: int) -> None:
        typer.echo(f"load census: {done}/{total} {stage}", err=True)

    engine = create_read_only_engine()
    try:
        with use_athlete(athlete_id), session_scope(engine) as session:
            census = load_census(session, progress=progress)
    finally:
        engine.dispose()
    for section, data in census.model_dump(mode="json").items():
        typer.echo(json.dumps({"athlete": str(athlete_id), "section": section, "data": data},
                              separators=(",", ":"), sort_keys=True))
        sys.stdout.flush()


@db_app.command("spike-agreement")
def db_spike_agreement(
    athlete: Annotated[str, typer.Option("--athlete", help="The provisioned subject to read.")],
    year: Annotated[
        int | None, typer.Option("--year", help="The year of the runs read (default: the athlete's current year).")
    ] = None,
) -> None:
    """Print which basis of the running spike agrees with the source's, on a read-only connection; write nothing.

    For every run of the year planned and done, the spike by its planned minutes (a), by its estimated
    distance on what was known on its day (b) and by its recorded distance (c, Frandsen's), each at 1.10
    against the 30 days before it: how often (c) fired, (a) and (b) each set against (c), agreement and the
    four cells, on every run and on each week's longest planned run; the switch rule's comparison and the
    basis it picks (it reports, and sets nothing); the runs split over recordings, skipped, with no estimate
    and the estimates' methods counted (`traen.analytics.spike_agreement` names each; WORKLOG D229). One
    compact JSON line per section, `{"athlete", "section", "data"}`, keyed by the athlete id (never the
    login, an email): counts only. Against production, with a DSN that forces read-only, as
    `load-census`."""
    import json
    import sys

    from traen.analytics.spike_agreement import spike_agreement
    from traen.db.context import require_explicit_athlete, use_athlete
    from traen.db.session import create_read_only_engine, session_scope
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id
    from traen.timezone import athlete_today

    require_explicit_athlete()
    try:
        athlete_id = resolve_athlete_id(athlete)
    except UnknownSubjectError:
        typer.echo("not a provisioned user", err=True)
        raise typer.Exit(3) from None

    engine = create_read_only_engine()
    try:
        with use_athlete(athlete_id), session_scope(engine) as session:
            measured = spike_agreement(session, year=year if year is not None else athlete_today().year)
    finally:
        engine.dispose()
    for section, data in measured.model_dump(mode="json").items():
        typer.echo(json.dumps({"athlete": str(athlete_id), "section": section, "data": data},
                              separators=(",", ":"), sort_keys=True))
        sys.stdout.flush()


@db_app.command("export-snapshot")
def db_export_snapshot(
    athlete: Annotated[str, typer.Option("--athlete", help="The provisioned subject to read.")],
    out: Annotated[str, typer.Argument(help="A new folder, outside every git work tree.")],
) -> None:
    """Write one athlete's training-data snapshot to OUT, on a read-only connection; write nothing.

    The snapshot is the one `query_training_data` queries (`traen.analytics.training_query.snapshot`
    says what it holds: the athlete's own numbers, no notes or comments, titles cut short), as
    `training.sqlite` and one CSV per table, `data_dictionary.csv` saying what each column means.
    OUT must not exist and must lie outside every git work tree: athlete data never enters git. It
    is how the owner's outside advisors read his data, on his word (D208; the `outside-advisors`
    skill): training numbers only, so it never reads the plan store and leaves
    `days.illness_id` out (D221), on any role. Prints one JSON line keyed by the athlete id (never the
    login, an email): the athlete's today and each table's rows. Against production, run it on the
    read-only role."""
    import csv
    import json
    import sqlite3
    from pathlib import Path

    from traen.analytics.training_query.dictionary import TABLES
    from traen.analytics.training_query.snapshot import current_snapshot
    from traen.db.context import require_explicit_athlete, use_athlete
    from traen.db.session import create_read_only_engine, session_scope
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id

    folder = Path(out).expanduser().resolve()
    if folder.exists():
        typer.echo(f"{out} exists: name a new folder", err=True)
        raise typer.Exit(2)
    if any((parent / ".git").exists() for parent in folder.parents):
        typer.echo(f"{out} lies inside a git work tree: athlete data never enters git", err=True)
        raise typer.Exit(2)
    require_explicit_athlete()
    try:
        athlete_id = resolve_athlete_id(athlete)
    except UnknownSubjectError:
        typer.echo("not a provisioned user", err=True)
        raise typer.Exit(3) from None

    engine = create_read_only_engine()
    try:
        with use_athlete(athlete_id), session_scope(engine) as session:
            snap = current_snapshot(session, illness=False)
    finally:
        engine.dispose()

    (folder / "csv").mkdir(parents=True)
    (folder / "training.sqlite").write_bytes(snap.data)
    conn = sqlite3.connect(":memory:")
    rows: dict[str, int] = {}
    try:
        conn.deserialize(snap.data)
        for table in TABLES:
            cursor = conn.execute(f'SELECT * FROM "{table.name}"')  # the names are the dictionary's
            with (folder / "csv" / f"{table.name}.csv").open("w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow([c[0] for c in cursor.description])
                rows[table.name] = 0
                for row in cursor:
                    writer.writerow(row)
                    rows[table.name] += 1
    finally:
        conn.close()
    typer.echo(json.dumps({"athlete": str(athlete_id), "today": snap.today.isoformat(), "rows": rows},
                          separators=(",", ":"), sort_keys=True))


@db_app.command("refreeze-strength")
def db_refreeze_strength(
    athlete: Annotated[str, typer.Option("--athlete", help="The provisioned subject whose ticks to re-freeze.")],
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Print what would change as JSON; write nothing.")
    ] = False,
) -> None:
    """Freeze each strength tick's plan estimate again at today's rule, and re-transform it.

    A tick of a planned strength session freezes the plan's load into its stored payload, so
    ``traen db retransform`` replays the old number after a rate change (the 40/h ticks before
    issue 829). This is that replay (``traen.sync.manual.refreeze_strength_plan_loads`` says what
    it reads and leaves). It prints one JSON object keyed by the athlete id (never the login):
    the rows examined, those whose planned session no longer resolves, and each row that changes,
    by activity key, day, minutes and load before and after. ``--dry-run`` writes nothing; run it
    first, and against production on the read-only role."""
    import json

    from traen.db.context import require_explicit_athlete, use_athlete
    from traen.db.session import open_session
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id
    from traen.sync.manual import refreeze_strength_plan_loads

    require_explicit_athlete()
    try:
        athlete_id = resolve_athlete_id(athlete)
    except UnknownSubjectError:
        typer.echo(f"{athlete}: not a provisioned user", err=True)
        raise typer.Exit(3) from None
    with use_athlete(athlete_id), open_session() as session:
        report = refreeze_strength_plan_loads(session, write=not dry_run)
        if dry_run:
            session.rollback()
    typer.echo(json.dumps({str(athlete_id): {"dry_run": dry_run, **report.model_dump(mode="json")}}, indent=2))


#: The revision reason a repredict stamps when none is given: what a reader of plan_history sees.
REPREDICT_REASON = "Prediction re-issued under the current rules; the session's content is unchanged."


@db_app.command("repredict")
def db_repredict(
    athlete: Annotated[
        str | None, typer.Option("--athlete", help="Repredict one provisioned subject.")
    ] = None,
    all_athletes: Annotated[
        bool, typer.Option("--all-athletes", help="Repredict every provisioned athlete.")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="On a read-only connection: list what would change; write nothing."),
    ] = False,
    reason: Annotated[
        str, typer.Option("--reason", help="The revision reason plan_history shows.")
    ] = REPREDICT_REASON,
) -> None:
    """Re-issue the prediction of each run, bike and swim session still to come (dated today or
    later, no matched activity) whose record the current rules would issue differently, after a
    change to those rules (`traen.coach.write.repredict_sessions`). Past and done sessions keep
    the record they were scored against. Prints one JSON object keyed by athlete id (never the
    login): per athlete the sessions re-issued with their class, effective intensity and load
    before and after, and the counts left unchanged and skipped as done. No push."""
    import json

    from sqlalchemy import select
    from sqlalchemy.exc import DBAPIError, IntegrityError

    from traen.analytics.executed_sessions import executed_session_ids_in
    from traen.analytics.zones_view import anchor_reader
    from traen.build_info import build_commit
    from traen.coach.write import PlanWriteError, repredict_sessions
    from traen.db.context import require_explicit_athlete, use_athlete
    from traen.db.errors import LOCK_NOT_AVAILABLE, error_fields
    from traen.db.identity import User
    from traen.db.session import create_read_only_engine, get_engine, open_session
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id

    if bool(athlete) == all_athletes:
        typer.echo("error: pass exactly one of --athlete SUBJECT or --all-athletes", err=True)
        raise typer.Exit(2)
    require_explicit_athlete()
    if all_athletes:
        with open_session() as session:
            targets = list(session.execute(select(User.subject).order_by(User.subject)).scalars())
    else:
        targets = [athlete]
    engine = create_read_only_engine() if dry_run else get_engine()
    out: dict[str, dict] = {}
    failures = 0
    try:
        for subject in targets:
            try:
                athlete_id = resolve_athlete_id(subject)
            except UnknownSubjectError:
                typer.echo(f"subject #{targets.index(subject) + 1}: not a provisioned user", err=True)
                failures += 1
                continue
            try:
                with use_athlete(athlete_id):
                    result = repredict_sessions(
                        engine, reason=reason, dry_run=dry_run,
                        read_anchors=anchor_reader(engine, build=build_commit()), read_executed=executed_session_ids_in,
                    )
            # One athlete's refusal never costs the others' record; nor does an integrity error, which
            # surfaces as itself unless it is the create race (``coach.write.txn.write_txn``).
            except (PlanWriteError, IntegrityError) as exc:
                out[str(athlete_id)] = {"error": type(exc).__name__}
                failures += 1
                continue
            # Nor does a wait for its week locks running out (``db.scoped.LOCK_WAIT``): its one transaction
            # rolled back, and a later run retries it. Named by type and SQLSTATE alone, never its text.
            except DBAPIError as exc:
                kind, sqlstate = error_fields(exc)
                if sqlstate != LOCK_NOT_AVAILABLE:
                    raise
                out[str(athlete_id)] = {"error": kind, "sqlstate": sqlstate}
                failures += 1
                continue
            out[str(athlete_id)] = result.model_dump(mode="json")
    finally:
        if dry_run:
            engine.dispose()
    typer.echo(json.dumps(out, indent=2))
    if failures:
        raise typer.Exit(3)


@db_app.command("wait-idle")
def db_wait_idle(
    max_minutes: Annotated[
        int,
        typer.Option(
            "--max-minutes",
            help="Give up (exit 1) after this many minutes while a CLI sync holds its lock.",
        ),
    ] = 50,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Block until no CLI sync is in flight anywhere, then exit 0.

    The deploy gate. CI starts the Scaleway `migrate` Job (infra/scaleway/jobs.tf)
    and rolls nothing unless it succeeded; the Job runs this before `traen coach
    upgrade`, so a schema change never lands under a run that holds an advisory
    lock in traen/db/locks.py — the CLI-sync lock (``CLI_SYNC_LOCK_KEYS``). Exit
    1 is a truthful "still busy": the deploy fails loudly and is simply re-run once
    the holder finishes, rather than migrating under it. ``--max-minutes`` bounds the wait inside the Job's own
    one-hour timeout: long enough for a healthy holder, never long enough to wait
    out, or cut short, a long or hung one.
    """
    import json

    from traen.db.locks import wait_for_idle

    idle, waited = wait_for_idle(max_wait_s=max_minutes * 60)
    if as_json:
        typer.echo(json.dumps({"idle": idle, "waited_s": waited}))
    elif idle:
        typer.echo(f"no CLI sync in flight (waited {waited}s)")
    else:
        typer.echo(
            f"a CLI sync still holds its lock after {waited}s; re-run the deploy once it finishes",
            err=True,
        )
    raise typer.Exit(code=0 if idle else 1)
