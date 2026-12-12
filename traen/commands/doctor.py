"""`traen doctor` — is the mirror COMPLETE? Exits non-zero when it is not.

The counterpart to `traen sync`, which reports what it pulled. This reports what
never arrived: late uploads that fell outside the window, a wellness feed that is
fetched but reports nothing, planned sessions with no recorded activity, and raw
rows that never became results.

Built to be run from cron/CI right after the scheduled sync, where the non-zero
exit is the alert. `--json` emits the same findings for machine consumption.

**Only `critical` findings fail the command by default**, and that calibration is
the point. `critical` means the feed itself is broken and a human has to act.
`--strict` fails on the sync's warnings too, for an interactive check.

**Adherence never fails it, even under `--strict`** (the toolkit evaluation's #10).
`PLANNED_NOT_RECORDED` (a planned session with nothing recorded) and
`MANUAL_OVERLAP_KEPT` (a self-report kept beside a recording) are about the athlete's
sessions, not the mirror (`sync_health.ADHERENCE_CODES`): an athlete legitimately
skipping a session produces the first, and wiring that to a red build would make the
alert fire constantly and therefore be ignored — it is a question for the athlete, not
an outage. They are printed apart, under `adherence`, by code, severity and days only: their
detail names the athlete's sessions (a planned session's title) and this output is the
mirror-sync Job's log, which carries ids, counts and days, never the athlete's text
(`sync_status` serves the detail to the athlete's own Claude).

**A paused athlete's feed alarm is muted: their findings never fail it.** Pausing an
athlete by hand (`traen users pause`, which sets ``users.routines_paused_at``) is how
the operator says a feed is not expected: a watch the athlete no longer wears reports
nothing, and before the mute its SILENT_SYNC failed every sync slot for weeks. Their
findings are still checked and printed, marked as not failing; `traen users resume`
makes them count again.

**The privileges check runs once per run, beside the athletes, never muted.** It runs every
check of `traen/db/readonly_grants.py` read-only: the read-only role's fence (secret and
fenced tables, the stored pages' content, dependent views, definer functions) and the app
role's append-only tables. An exposure fails the command like a critical finding: it catches
a grant made between deploys, or by an older checkout run by hand (a rolled-back image runs
its own older doctor, which has no such check). A role that does not exist is not checked
(every dev and test cluster). It prints as its own `privileges:` block, on stdout, or on
stderr under `--json` so the JSON list keeps its shape.

**Under `--all`, one athlete's check that raises never stops the others.** It is reported
as failed by the error's type alone (``db.errors.error_fields``, never its text, which may
quote a connection string or a row), the next athlete is checked, and the run exits 2 at
the end: one athlete's broken read must not silence every other athlete's dead-feed alarm.
`--athlete` lets the error through, for the operator reading it by hand.

Exit codes: 0 = nothing critical, 1 = a critical sync finding (or a sync warning under
`--strict`; adherence never) or a privilege exposure, 2 = the command could not run (unknown
athlete, no DB) or, under `--all`, an athlete's check raised.
"""

from __future__ import annotations

import json
import sys
from typing import Annotated, Optional

import typer


def _without_detail(finding: dict) -> dict:
    """An adherence finding as the Job's log may carry it: its code, severity and days (the module
    docstring); its detail names the athlete's sessions."""
    return {k: v for k, v in finding.items() if k != "detail"}


def _paused_athletes() -> set:
    """The athlete ids of the provisioned users who are paused (``users.routines_paused_at`` set),
    which mutes their feed alarm."""
    from sqlalchemy import select

    from traen.db.identity import User
    from traen.db.session import open_session

    with open_session() as s:
        return set(s.execute(select(User.athlete_id).where(User.routines_paused_at.is_not(None))).scalars())


def _privileges_exposed(as_json: bool) -> bool:
    """Run the privilege checks read-only and print them as their own block; True on an exposure."""
    from traen.db.errors import error_fields
    from traen.db.readonly_grants import APP_ROLE, READONLY_ROLE, audit_privileges

    err = as_json  # keep the JSON on stdout a list of athlete reports
    try:
        audit = audit_privileges()
    except Exception as exc:  # noqa: BLE001 - reported as type and SQLSTATE only, then exit 2
        error, sqlstate = error_fields(exc)
        typer.echo(f"privileges: could not be checked ({error}, SQLSTATE {sqlstate or 'none'})", err=True)
        raise typer.Exit(2) from None
    checked = [r for r, ok in ((READONLY_ROLE, audit.readonly_checked), (APP_ROLE, audit.app_checked)) if ok]
    if not checked:
        typer.echo("privileges: skipped — no read-only or app role to check", err=err)
    elif not audit.exposures:
        typer.echo(f"privileges: OK — {', '.join(checked)} as defined", err=err)
    else:
        typer.echo("privileges:", err=err)
        for exposure in audit.exposures:
            typer.echo(f"  [CRITICAL] PRIVILEGE_EXPOSED: {exposure}", err=err)
    return bool(audit.exposures)


def doctor(
    athlete: Annotated[
        Optional[str], typer.Option("--athlete", help="Check one provisioned subject.")
    ] = None,
    all_athletes: Annotated[
        bool, typer.Option("--all", help="Check every provisioned athlete.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Emit findings as JSON on stdout.")] = False,
    strict: Annotated[
        bool, typer.Option("--strict", help="Also exit non-zero on warnings, not just critical findings.")
    ] = False,
) -> None:
    """Report gaps in the athlete's data mirror — data that never arrived."""
    from traen.analytics.sync_health import check_sync_health
    from traen.commands.subject import athlete_targets
    from traen.db.context import require_explicit_athlete, use_athlete
    from traen.db.errors import error_fields
    from traen.db.session import open_session

    if bool(athlete) == all_athletes:
        raise typer.BadParameter("pass exactly one of --athlete <subject> or --all")
    require_explicit_athlete()

    fail_on = {"critical", "warn"} if strict else {"critical"}
    paused = _paused_athletes()
    # Under --all (the mirror-sync Job) each athlete is named by id, never by subject: the output is the Job's log.
    targets = athlete_targets(None if all_athletes else athlete)
    reports: list[tuple[str, dict]] = []  # (the athlete's name in the output, their JSON report)
    should_fail = False
    not_checked = False
    for name, athlete_id in targets:
        if athlete_id is None:
            typer.echo(f"{name}: not a provisioned user — skipping", err=True)
            raise typer.Exit(2)
        is_paused = athlete_id in paused
        head = {"athlete": str(athlete_id), "paused": is_paused}
        try:
            with use_athlete(athlete_id), open_session() as session:
                health = check_sync_health(session)
        except Exception as exc:  # noqa: BLE001 - one athlete's failure, by its type only; the rest still run
            if not all_athletes:
                raise
            not_checked = True
            reports.append((name, {**head, "check_failed": error_fields(exc)[0]}))
            continue
        view = health.agent_view()
        if "adherence" in view:
            view["adherence"] = [_without_detail(f) for f in view["adherence"]]
        reports.append((name, {**head, **view}))
        if not is_paused and any(f.severity in fail_on for f in health.sync_findings):
            should_fail = True

    if as_json:
        sys.stdout.write(json.dumps([r for _, r in reports]) + "\n")
        sys.stdout.flush()
    else:
        for name, r in reports:
            if "check_failed" in r:
                typer.echo(f"{name}: [FAILED  ] the check raised {r['check_failed']} — not checked")
                continue
            findings = r.get("findings") or []
            adherence = r.get("adherence") or []
            if not findings:
                typer.echo(f"{name}: OK — no gaps found")
            else:
                note = " (feed alarm muted — not failing)" if r["paused"] else ""
                typer.echo(f"{name}:{note}")
                for f in findings:
                    typer.echo(f"  [{f['severity'].upper():8}] {f['code']}: {f['detail']}")
            if adherence:
                typer.echo("  adherence (the athlete's sessions; never fails the check):")
                for f in adherence:
                    days = f.get("dates") or []
                    typer.echo(f"  [{f['severity'].upper():8}] {f['code']}: {len(days)} day(s): {', '.join(days)}")

    if _privileges_exposed(as_json):
        should_fail = True
    if not_checked:
        raise typer.Exit(2)
    if should_fail:
        raise typer.Exit(1)
