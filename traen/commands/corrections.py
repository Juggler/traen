"""`traen findings scan` and `traen corrections ...`: the heart-rate detector over the archive, and corrections
the operator applies and undoes (WP47 PR 1).

Thin, like every command module: parse, call ``traen.hr_quality.service``, render. This module is the only
caller of apply and undo in traen (``tests/traen/hr_quality/test_nothing_applies_by_itself.py``). The two
read-only forms (``findings scan --dry-run`` and ``corrections holdout``) print counts and numbers only: no
activity key, date or value of any recording.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Annotated

import typer
from pydantic import ValidationError

from traen.commands.subject import require_subject

findings_app = typer.Typer(no_args_is_help=True)
corrections_app = typer.Typer(no_args_is_help=True)

_JSON_HELP = "Structured JSON output."
_SINCE_HELP = "Only recordings started on or after this day (YYYY-MM-DD)."


def _invalid(exc: ValidationError) -> typer.Exit:
    for error in exc.errors():
        field = ".".join(str(part) for part in error["loc"]) or "input"
        typer.echo(f"error: {field}: {error['msg']}", err=True)
    return typer.Exit(2)


@findings_app.command("scan")
def scan(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Write nothing; print the counts only.")] = False,
    since: Annotated[dt.datetime | None, typer.Option("--since", help=_SINCE_HELP, formats=["%Y-%m-%d"])] = None,
) -> None:
    """Run the heart-rate detector over every stored recording and count its findings per sport, sensor,
    output channel and shape. Without --dry-run it stores the findings it has not stored yet (it never
    applies a correction). With --dry-run it writes nothing, so it runs on the read-only role."""
    from traen.db.session import open_session
    from traen.hr_quality.service import scan_findings

    require_subject("traen findings scan reads one athlete's recordings")
    with open_session() as session:
        report = scan_findings(session, dry_run=dry_run, since=since.date() if since else None)
        if dry_run:
            session.rollback()
    typer.echo(report.render())


@corrections_app.command("holdout")
def holdout(
    hidden: Annotated[
        int, typer.Option("--hidden", min=300, help="Seconds hidden at the start of each recording.")
    ] = 900,
    since: Annotated[dt.datetime | None, typer.Option("--since", help=_SINCE_HELP, formats=["%Y-%m-%d"])] = None,
) -> None:
    """Measure the estimates on clean recordings: hide the first --hidden seconds, estimate them by each method
    as a correction would, and print the mean absolute error and the bias (estimate minus measured) side by
    side, and every recording left out by its reason. Read-only; numbers only."""
    from traen.db.session import open_session
    from traen.hr_quality.service import measure_estimate

    require_subject("traen corrections holdout reads one athlete's recordings")
    with open_session() as session:
        report = measure_estimate(session, hidden_s=hidden, since=since.date() if since else None)
        session.rollback()
    typer.echo(report.render())


@corrections_app.command("apply")
def apply(
    activity: Annotated[str, typer.Argument(help="The activity_key, or an id prefix.")],
    start_s: Annotated[int, typer.Option("--from", help="The stretch's first elapsed second.")],
    end_s: Annotated[int, typer.Option("--to", help="The elapsed second after its last.")],
    method: Annotated[
        str, typer.Option("--method", help="estimate_same_output, estimate_drift_aware or no_reading.")
    ],
    finding: Annotated[uuid.UUID | None, typer.Option("--finding", help="The finding's id it answers.")] = None,
    as_json: Annotated[bool, typer.Option("--json", help=_JSON_HELP)] = False,
) -> None:
    """Apply a heart-rate correction over [--from, --to) of one recording, made by the operator, and
    re-transform that recording at once. The recording stays as the device sent it; `traen corrections
    withdraw` undoes it. Refuses an overlap and an estimate the method refuses (it names no_reading)."""
    from traen.db.session import open_session
    from traen.hr_quality.service import CorrectionError, CorrectionRequest, apply_correction

    require_subject("traen corrections apply writes one athlete's data")
    try:
        request = CorrectionRequest(
            activity=activity, start_s=start_s, end_s=end_s, method=method, made_by="operator",
            finding_id=finding,
        )
    except ValidationError as exc:
        raise _invalid(exc) from exc
    try:
        with open_session() as session:
            outcome = apply_correction(session, request)
    except CorrectionError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    if as_json:
        typer.echo(outcome.model_dump_json())
        return
    view, layer = outcome.correction, outcome.hr_layer
    typer.echo(f"applied {view.id}: {view.method.value} over [{view.start_s}, {view.end_s}) of {view.activity_key}")
    if layer is not None:
        typer.echo(f"  {layer.estimated_s} s estimated, {layer.no_reading_s} s without a reading")


@corrections_app.command("withdraw")
def withdraw(
    correction: Annotated[str, typer.Argument(help="The correction's id (`traen corrections list`).")],
    reason: Annotated[str, typer.Option("--reason", help="Why it is undone.")],
    as_json: Annotated[bool, typer.Option("--json", help=_JSON_HELP)] = False,
) -> None:
    """Undo a correction: it is stamped withdrawn with the reason (never deleted), and the recording is
    re-transformed at once, every figure back as before."""
    from traen.db.session import open_session
    from traen.hr_quality.service import CorrectionError, WithdrawRequest, withdraw_correction

    require_subject("traen corrections withdraw writes one athlete's data")
    try:
        request = WithdrawRequest(correction_id=uuid.UUID(correction), reason=reason)
    except (ValidationError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    try:
        with open_session() as session:
            outcome = withdraw_correction(session, request)
    except CorrectionError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    if as_json:
        typer.echo(outcome.model_dump_json())
        return
    typer.echo(f"withdrew {outcome.correction.id} on {outcome.correction.activity_key}: {request.reason}")


@corrections_app.command("list")
def list_(
    include_withdrawn: Annotated[bool, typer.Option("--all", help="Also the withdrawn ones.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help=_JSON_HELP)] = False,
) -> None:
    """List the standing corrections, newest first: id, activity, stretch, method, who made it."""
    from traen.db.session import open_session
    from traen.hr_quality.service import list_corrections

    require_subject("traen corrections list reads one athlete's data")
    with open_session() as session:
        views = list_corrections(session, include_withdrawn=include_withdrawn)
    if as_json:
        typer.echo(json.dumps([view.model_dump(mode="json") for view in views], indent=2))
        return
    if not views:
        typer.echo("no corrections")
        return
    for v in views:
        state = "standing" if v.withdrawn_at is None else f"withdrawn: {v.withdraw_reason}"
        typer.echo(
            f"{v.id}  {v.activity_key}  [{v.start_s}, {v.end_s})  {v.method.value}  by {v.made_by.value}  {state}"
        )
