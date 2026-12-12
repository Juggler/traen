"""`traen commitments` — the athlete's own standing commitments (gap 22).

The owner's hands, at a terminal. This is one of the four surfaces that may write
a commitment; the coach's plan write pipeline is not one of them.

Thin, like every command module: parse args, call the store, render.

CLI output stays inside cp1252 — em dashes are fine, arrows are not.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import typer
import yaml
from pydantic import ValidationError

from traen.coach import commitments as store
from traen.commands.subject import require_subject
from traen.db.session import get_engine, session_scope
from traen.plan.commitment_read import list_commitments
from traen.plan.commitments import StandingCommitment, briefing_line

commitments_app = typer.Typer(
    help="Standing commitments: recurring activity the plan may not author."
)

#: The one form a day is typed in: Typer refuses anything else with exit 2.
_DAY = "%Y-%m-%d"


def _render(c: StandingCommitment) -> str:
    state = "standing" if c.active_to is None else f"ended {c.active_to}"
    head = f"  {c.id}  [{state}]  {briefing_line(c)}"
    lines = [head]
    for skip in c.recurrence.skips:
        span = (
            f"{skip.start_date}"
            if skip.start_date == skip.end_date
            else f"{skip.start_date}..{skip.end_date}"
        )
        declared = f", declared {skip.declared_at}" if skip.declared_at else ""
        lines.append(f"      skip {span} — {skip.reason}{declared}")
    return "\n".join(lines)


@commitments_app.command("list")
def commitments_list(
    active_only: bool = typer.Option(
        False, "--active-only", help="Only what stands today (default: include ended)."
    ),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Every declared commitment. Ended ones are kept — they explain past windows."""
    require_subject("traen commitments list reads one athlete's data")
    engine = get_engine()
    with session_scope(engine) as s:
        rows = list_commitments(s, include_ended=not active_only)
    if as_json:
        typer.echo(json.dumps({"commitments": [c.model_dump(mode="json") for c in rows]}, indent=2, default=str))
        return
    if not rows:
        typer.echo("No standing commitments declared.")
        return
    typer.echo("Standing commitments — athlete-owned; the plan may not author or modify these.")
    for c in rows:
        typer.echo(_render(c))


@commitments_app.command("add")
def commitments_add(
    file: str = typer.Option(
        None, "--file", "-f", help="YAML file with the declaration. Omit to read stdin."
    ),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Declare a commitment (or replace one, by including its `id`).

    The YAML shape is the `StandingCommitment` model. Example:

    \b
      label: Bike commute
      sport: bike
      active_from: 2026-08-10
      recurrence: {days: [mon, tue, wed, thu, fri], times_per_day: 2}
      expected: {duration_minutes: 30, distance_km: 13, intensity_zone: 1, estimated_load: 17}
      load_basis: device
      consumes_availability: false
      match_rule: {duration_minutes_min: 20, duration_minutes_max: 45,
                   distance_km_min: 10, distance_km_max: 18}
    """
    require_subject("traen commitments add writes one athlete's data")
    text = Path(file).read_text(encoding="utf-8") if file else sys.stdin.read()
    try:
        model = StandingCommitment.model_validate(yaml.safe_load(text) or {})
    except (ValidationError, yaml.YAMLError) as exc:
        typer.echo(f"Invalid declaration: {exc}", err=True)
        raise typer.Exit(2)
    engine = get_engine()
    with session_scope(engine) as s:
        saved = store.put_commitment(s, model)
    if as_json:
        typer.echo(json.dumps(saved.model_dump(mode="json"), indent=2, default=str))
        return
    typer.echo(f"Declared {saved.id}:")
    typer.echo(_render(saved))


@commitments_app.command("end")
def commitments_end(
    commitment_id: str = typer.Argument(..., help="The commitment id ('c_...')."),
    on: dt.datetime = typer.Option(..., "--on", help="Last ISO date it stands (inclusive).", formats=[_DAY]),
) -> None:
    """Retire a commitment. The row survives — it explains what past windows held."""
    require_subject("traen commitments end writes one athlete's data")
    engine = get_engine()
    with session_scope(engine) as s:
        try:
            saved = store.end_commitment(s, commitment_id, on=on.date())
        except store.CommitmentError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(2)
    typer.echo(_render(saved))


@commitments_app.command("skip")
def commitments_skip(
    commitment_id: str = typer.Argument(..., help="The commitment id ('c_...')."),
    start: dt.datetime = typer.Option(..., "--start", help="First ISO date it does not happen.", formats=[_DAY]),
    end: dt.datetime = typer.Option(None, "--end", help="Last ISO date (inclusive). Defaults to --start.",
                                    formats=[_DAY]),
    reason: str = typer.Option(None, "--reason", help="Why. Required when adding."),
    clear: bool = typer.Option(
        False, "--clear", help="Remove the span instead of declaring it (a cancelled holiday)."
    ),
) -> None:
    """Declare — or withdraw — a dated span where the commitment does not happen."""
    require_subject("traen commitments skip writes one athlete's data")
    start_d = start.date()
    end_d = end.date() if end else start_d
    if not reason:
        typer.echo("--reason is required (it is what makes a past week readable).", err=True)
        raise typer.Exit(2)
    engine = get_engine()
    with session_scope(engine) as s:
        try:
            saved = (
                store.clear_skip(s, commitment_id, start_date=start_d, end_date=end_d, reason=reason)
                if clear
                else store.add_skip(
                    s, commitment_id, start_date=start_d, end_date=end_d, reason=reason
                )
            )
        except store.CommitmentError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(2)
    typer.echo(_render(saved))
