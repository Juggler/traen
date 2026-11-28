"""`traen athlete` — the athlete's own settings: the calendar zone and the recorded sex."""

from __future__ import annotations

from typing import Annotated, Optional

import typer

from traen.coach.athlete import RecordedSex
from traen.commands.subject import require_subject, subject_scope

athlete_app = typer.Typer(
    no_args_is_help=True,
    help=(
        "The athlete's own settings: `athlete timezone` / `athlete set-timezone` the calendar zone, "
        "`athlete sex` / `athlete set-sex` the sex the HR load is weighted by."
    ),
)


def _echo(result, as_json: bool) -> None:
    if as_json:
        typer.echo(result.model_dump_json())
        return
    stored = result.timezone or "(not set)"
    typer.echo(f"timezone: {stored} — effective {result.effective_zone} ({result.source})")
    typer.echo(result.note)


@athlete_app.command("timezone")
def athlete_timezone(
    athlete: Annotated[
        Optional[str], typer.Option("--athlete", help="Provisioned subject (email); default: TRAEN_SUBJECT.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Structured JSON output.")] = False,
) -> None:
    """Show the athlete's stored calendar zone and the zone in force."""
    from traen.coach.athlete import read_athlete_timezone
    from traen.db.session import open_session

    require_subject("traen athlete timezone reads one athlete's data", takes_athlete=True, athlete=athlete)
    with subject_scope(athlete), open_session() as session:
        result = read_athlete_timezone(session)
    _echo(result, as_json)


@athlete_app.command("set-timezone")
def athlete_set_timezone(
    name: Annotated[str, typer.Argument(help="IANA zone name, e.g. Europe/Copenhagen or America/New_York.")],
    athlete: Annotated[
        Optional[str], typer.Option("--athlete", help="Provisioned subject (email); default: TRAEN_SUBJECT.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Structured JSON output.")] = False,
) -> None:
    """Set the athlete's calendar zone (IANA name) — audit §2.14.

    Every day-keyed read (load days, ISO weeks, plan matching, supersession,
    sync windows) converts the UTC ``started_at`` on this calendar. Reads apply
    it at once; links the sync wrote before the change (planned_session_id,
    supersession) re-key only through `traen db retransform`. Unset (NULL) keeps
    the deployment's pinned process zone. The app and the CLI (scoped by
    TRAEN_SUBJECT or --athlete) read the stored one.
    """
    from traen.coach.athlete import set_athlete_timezone
    from traen.db.session import open_session

    require_subject("traen athlete set-timezone writes one athlete's data", takes_athlete=True, athlete=athlete)
    try:
        with subject_scope(athlete), open_session() as session:
            result = set_athlete_timezone(session, name)
    except ValueError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    _echo(result, as_json)


def _echo_sex(result, as_json: bool) -> None:
    if as_json:
        typer.echo(result.model_dump_json())
        return
    typer.echo(f"sex: {result.sex or '(not recorded)'}")
    typer.echo(result.note)


@athlete_app.command("sex")
def athlete_sex(
    athlete: Annotated[
        Optional[str], typer.Option("--athlete", help="Provisioned subject (email); default: TRAEN_SUBJECT.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Structured JSON output.")] = False,
) -> None:
    """Show the sex stored for the athlete — the HR load's weighting input."""
    from traen.coach.athlete import read_athlete_sex
    from traen.db.session import open_session

    require_subject("traen athlete sex reads one athlete's data", takes_athlete=True, athlete=athlete)
    with subject_scope(athlete), open_session() as session:
        result = read_athlete_sex(session)
    _echo_sex(result, as_json)


@athlete_app.command("set-sex")
def athlete_set_sex(
    sex: Annotated[
        RecordedSex,
        typer.Argument(case_sensitive=False, help="female or male (either case)."),
    ],
    athlete: Annotated[
        Optional[str], typer.Option("--athlete", help="Provisioned subject (email); default: TRAEN_SUBJECT.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Structured JSON output.")] = False,
) -> None:
    """Record the athlete's sex, at onboarding — the field's one writer (the MCP pivot's D2).

    It is one input of one load formula: Banister's TRIMP weights the HR load for women
    and for men, on the sync transform and on the forecast of an HR-only bout, when the
    sport has an observed HRmax above LTHR; nothing recorded takes the men's weighting.
    It is shown on the dashboard Profile and used for nothing else. Activities
    transformed before a change keep their stored load until `traen db retransform`.
    """
    from traen.coach.athlete import set_athlete_sex
    from traen.db.session import open_session

    require_subject("traen athlete set-sex writes one athlete's data", takes_athlete=True, athlete=athlete)
    with subject_scope(athlete), open_session() as session:
        result = set_athlete_sex(session, sex)
    _echo_sex(result, as_json)
