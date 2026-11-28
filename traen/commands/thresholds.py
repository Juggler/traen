"""`traen thresholds declare` — declare an athlete-reported threshold anchor.

The one threshold write the CLI keeps (owner D71): it shapes the core the
`declare_threshold` tool shapes. The anchors themselves are read with
`traen tool thresholds`.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from typing import Annotated, Optional

import typer

from traen.db.session import open_session

thresholds_app = typer.Typer(
    name="thresholds",
    help=(
        "Declare a physiological threshold anchor the athlete reports (`thresholds declare`). "
        "Read the anchors with `traen tool thresholds`."
    ),
    no_args_is_help=True,
)


@thresholds_app.callback()
def thresholds() -> None:
    """Declare a threshold anchor; read them with `traen tool thresholds`."""


@thresholds_app.command(name="declare")
def declare(
    sport: Annotated[
        str,
        typer.Option("--sport", help="Sport for this anchor: bike, run, or swim.", metavar="SPORT"),
    ],
    anchor: Annotated[
        str,
        typer.Option(
            "--anchor",
            help=(
                "Anchor to declare, named as the plan names it. "
                "bike: ftp, critical_power, w_prime, lthr_bike, hr_max_bike, lt1_power. "
                "run: threshold_pace, critical_speed, d_prime, lthr_run, hr_max_run, lt1_pace. "
                "swim: css, lt1_pace_swim."
            ),
            metavar="ANCHOR",
        ),
    ],
    value: Annotated[
        str,
        typer.Option(
            "--value",
            help=(
                "The value in the anchor's unit (W, bpm, kJ, m, m/s), or a pace: '4:15/km' (run), "
                "'1:35/100m' (swim). A swim pace given as a number of 30 or more is s/100m."
            ),
            metavar="VALUE",
        ),
    ],
    declared_date: Annotated[
        Optional[str],
        typer.Option(
            "--date",
            help="Source date for the declaration (YYYY-MM-DD). Defaults to today.",
            metavar="DATE",
        ),
    ] = None,
    protocol: Annotated[
        Optional[str],
        typer.Option(
            "--protocol",
            help=(
                "Canonical test-protocol id, when the athlete actually ran the protocol — "
                "this is what makes the value usable for zones. "
                "bike: ftp_20min, ftp_ramp, cp_multi_trial, cp_3min_allout, lt1_power_talk, "
                "lt1_power_dfa, hr_max_cycling_ramp. "
                "run: threshold_pace_30min, threshold_pace_20min, cs_multi_trial, lt1_pace_talk, "
                "lt1_pace_dfa, hr_max_running_hill. "
                "swim: css_400_200, lt1_swim_step. Must match the anchor being declared."
            ),
            metavar="PROTOCOL",
        ),
    ] = None,
    activity: Annotated[
        Optional[list[str]],
        typer.Option(
            "--activity",
            help=(
                "The completed test's activity_key (`traen tool recent_activities`), when the result was "
                "reviewed from device data: once for a single-activity protocol, once per trial for a "
                "battery (cp_multi_trial, cs_multi_trial). The value must match what is recomputed."
            ),
            metavar="ACTIVITY",
        ),
    ] = None,
    note: Annotated[
        Optional[str],
        typer.Option("--note", help="Optional free-text note stored in evidence_summary."),
    ] = None,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Structured JSON output."),
    ] = False,
) -> None:
    """Declare an athlete-reported threshold value: what the `declare_threshold` tool does.

    One core (`threshold_state.declare.declare_threshold_value`) takes the value, holds it to the
    anchor's band and writes it; this command prints its result, one field per line (or the JSON
    the tool returns, with --json).

    Without --protocol the candidate is source_type=manual_entry: low-trust, so
    the pipeline prefers lab/protocol candidates and the value cannot set zones.
    Pass --protocol when the athlete actually ran a named test protocol — the
    candidate is stored as protocol_test with acceptable quality, which is what
    lets a real field test drive zones and session targets. That matters most for
    the protocols with no automatic FIT extraction (a swim css_400_200 has no
    other route into the system at all). Either way the row records, in
    derivation_method and evidence_summary, that the value was self-reported.

    Add --activity when the value was reviewed from a completed test's device data:
    the protocol's result (its HR or output window, the CSS from its two laps, or a battery's
    fit) is recomputed from the stored samples and the declared value must match, so that tier
    is earned rather than asserted. It stores
    at high quality and is not marked self-reported. An LTHR is declared only this way.

    Activities are transformed against the anchors in force on their OWN day. The
    declaration queues the sport's Garmin activities of the last 180 days for the
    next sync, which re-scores them (`applies_to` says which; a swim's load reads no
    threshold, so a CSS only re-classifies); manual logs and older
    activities re-derive only via `traen db retransform`. Declaring the same value
    again writes nothing.

    Examples:
      traen thresholds declare --sport bike --anchor ftp --value 250
      traen thresholds declare --sport run --anchor threshold_pace --value 4:15/km
      traen thresholds declare --sport bike --anchor lt1_power --value 190
      traen thresholds declare --sport swim --anchor css --value 1:35/100m --protocol css_400_200
      traen thresholds declare --sport bike --anchor ftp --value 260 --date 2026-06-01 --protocol ftp_20min
      traen thresholds declare --sport run --anchor lthr_run --value 171 --protocol threshold_pace_30min --activity KEY
    """
    from traen.analytics.threshold_state.config import BATTERY_REVIEW_RULES
    from traen.analytics.threshold_state.declare import declare_threshold_value
    from traen.commands.subject import require_subject

    require_subject("traen thresholds declare writes one athlete's data")
    if declared_date is not None:
        try:
            date.fromisoformat(declared_date)
        except ValueError:
            typer.echo(f"error: invalid date '{declared_date}'. Use YYYY-MM-DD format.", err=True)
            raise typer.Exit(1)
    # One option names the reviewed activities: a battery's protocol takes one per trial, any
    # other protocol exactly one (the core refuses an activity with no protocol).
    activities = list(activity or [])
    activity_key = activity_keys = None
    if activities and protocol in BATTERY_REVIEW_RULES:
        activity_keys = activities
    elif len(activities) == 1:
        activity_key = activities[0]
    elif activities:
        typer.echo(
            f"error: {protocol or 'a declaration'} is reviewed from one activity — pass --activity once "
            "(a battery, cp_multi_trial or cs_multi_trial, takes one per trial)",
            err=True,
        )
        raise typer.Exit(1)

    with open_session() as session:
        try:
            result = declare_threshold_value(
                session, sport=sport, anchor=anchor, value=value, protocol=protocol,
                activity_key=activity_key, activity_keys=activity_keys, declared_date=declared_date, note=note,
                via="cli",
            )
        except ValueError as exc:
            # A refused value or a failed review gate is a normal outcome, not a traceback.
            typer.echo(f"error: {exc}", err=True)
            raise typer.Exit(1)
    published = result.published()
    if as_json:
        sys.stdout.write(json.dumps(published, indent=2, default=str) + "\n")
        return
    for key, field in published.items():
        shown = json.dumps(field, default=str) if isinstance(field, (dict, list)) else field
        typer.echo(f"{key}: {shown}")

