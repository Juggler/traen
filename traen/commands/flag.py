"""`traen flag`, `traen unflag`, `traen flags`: the athlete's word that a recording is a glitch.

Thin, like every command module: parse, call ``traen.sync.activity_flags``, render. A flag is kept and never
deleted (``traen.db.models.ActivityFlag`` says what it does).
"""

from __future__ import annotations

import json
from typing import Annotated

import typer
from pydantic import ValidationError

from traen.commands.subject import require_subject
from traen.sync.activity_flags import FlagOutcome, FlagView

_ACTIVITY_HELP = "The activity_key `traen tool recent_activities` lists (a Garmin id or a man_ key), or an id prefix."
_JSON_HELP = "Structured JSON output."


def _invalid(exc: ValidationError) -> typer.Exit:
    for error in exc.errors():
        field = ".".join(str(part) for part in error["loc"]) or "input"
        typer.echo(f"error: {field}: {error['msg']}", err=True)
    return typer.Exit(2)


def _when(view: FlagView) -> str:
    if view.activity_day is None:
        return "not in the mirror"
    return f"{view.sport}, {view.activity_day.isoformat()}"


def _echo_outcome(verb: str, outcome: FlagOutcome, as_json: bool) -> None:
    if as_json:
        typer.echo(outcome.model_dump_json())
        return
    view = outcome.flag
    typer.echo(f"{verb} {view.activity_key} ({_when(view)}): {view.reason}")
    if not outcome.retransformed:
        typer.echo("  the mirror does not hold this activity, so nothing was retransformed")
        return
    if outcome.retransform_command is None:
        typer.echo("  its retransform left no result (a self-report a recording supersedes), so nothing was re-scored")
        return
    if outcome.thresholds_changed:
        for change in outcome.thresholds_changed:
            typer.echo(
                f"  threshold moved as of {change.as_of.isoformat()}: {change.anchor} "
                f"{change.before_display or 'none'} -> {change.after_display or 'none'}"
            )
    else:
        # Only two days are read: a day in between can still have moved (the recording entering a
        # pool once older sessions age out of its window), which the dry run shows.
        typer.echo(
            "  no threshold the load model scores with moved on the day after the recording or today; days in "
            f"between may still have moved: `{outcome.retransform_command} --dry-run` shows them"
        )
    typer.echo(
        "  this recording was re-scored; other sessions keep the load they were scored with until "
        f"`{outcome.retransform_command}` re-scores them (add --dry-run first to see what moves); "
        "after an all-out ride, the next sync re-scores the rides around it"
    )
    for declared in outcome.declared_from_recording:
        typer.echo(
            f"  warning: {declared.anchor} {declared.display}, declared on "
            f"{declared.source_date.isoformat()} from this recording, stays as declared"
        )


def flag(
    activity: Annotated[str, typer.Argument(help=_ACTIVITY_HELP)],
    reason: Annotated[
        str, typer.Option("--reason", help="Why the recording is a glitch, e.g. 'no GPS, the wrist guessed the speed'.")
    ],
    as_json: Annotated[bool, typer.Option("--json", help=_JSON_HELP)] = False,
) -> None:
    """Flag a recording as a glitch, so its efforts leave the records and the evidence.

    Its efforts leave every best, record, threshold, test review and trend: the duration curve
    (Stats' Personal bests and Best efforts), the farthest-session record, threshold evidence (the
    protocol scan, the provisional LTHR, test_review and declare_threshold), the execution flags,
    benchmarks, the efficiency trends, the VO2max readings, session_context's comparables and the
    overview's bests, efficiency, HR maxima, swim paces, test list and key sessions; activity_detail
    says the flag and its reason. Its time, distance and load still count, scored against
    thresholds that no longer rest on it, except one declared from it, which stays as declared (this
    command warns of it). Applied at once, in one transaction: the flag, then the activity
    retransformed. Says which threshold moved and the command that re-scores other sessions (they keep
    their load until it runs). Refuses an activity already flagged. The flag is kept, never deleted: `traen
    unflag` takes it back.
    """
    from traen.db.session import open_session
    from traen.sync.activity_flags import FlagError, FlagRequest, flag_activity

    require_subject("traen flag writes one athlete's data")
    try:
        request = FlagRequest(activity=activity, reason=reason)
    except ValidationError as exc:
        raise _invalid(exc) from exc
    try:
        with open_session() as session:
            outcome = flag_activity(session, request)
    except FlagError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    _echo_outcome("flagged", outcome, as_json)


def unflag(
    activity: Annotated[str, typer.Argument(help=_ACTIVITY_HELP)],
    as_json: Annotated[bool, typer.Option("--json", help=_JSON_HELP)] = False,
) -> None:
    """Take a flag back, so the recording's efforts count again.

    Stamps the flag's unflagged_at (the row stays, as history) and retransforms the activity, at once,
    in one transaction, against thresholds that count it again. Says which threshold moved and the
    command that re-scores other sessions. Refuses an activity with no live flag.
    """
    from traen.db.session import open_session
    from traen.sync.activity_flags import FlagError, UnflagRequest, unflag_activity

    require_subject("traen unflag writes one athlete's data")
    try:
        request = UnflagRequest(activity=activity)
    except ValidationError as exc:
        raise _invalid(exc) from exc
    try:
        with open_session() as session:
            outcome = unflag_activity(session, request)
    except FlagError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    _echo_outcome("unflagged", outcome, as_json)


def flags(
    include_unflagged: Annotated[
        bool, typer.Option("--all", help="Also the flags taken back, with when.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help=_JSON_HELP)] = False,
) -> None:
    """List the recordings flagged as a glitch, newest flag first: key, activity, reason, when."""
    from traen.db.session import open_session
    from traen.sync.activity_flags import list_flags
    from traen.timezone import athlete_local

    require_subject("traen flags reads one athlete's data")
    with open_session() as session:
        views = list_flags(session, include_unflagged=include_unflagged)
    if as_json:
        typer.echo(json.dumps([view.model_dump(mode="json") for view in views], indent=2))
        return
    if not views:
        typer.echo("no flagged recordings" if not include_unflagged else "no flags, live or taken back")
        return
    for view in views:
        # The view's instants are on the athlete's clock already; athlete_local keeps them there.
        stamp = f"flagged {athlete_local(view.flagged_at):%Y-%m-%d %H:%M}"
        if view.unflagged_at is not None:
            stamp += f", unflagged {athlete_local(view.unflagged_at):%Y-%m-%d %H:%M}"
        typer.echo(f"{view.activity_key}  ({_when(view)})  {stamp}: {view.reason}")
