"""Week-YAML builders shared by the plan-audit tests.

The prescription union resolves sport by shape, so every builder uses a
sport-unique workout_type default (run: easy/long/hills; bike: endurance/
over_under; swim: aerobic_endurance/threshold_css) — a minimal payload with a
shared type like "threshold" would resolve to the wrong arm and fail the
sport-match validator.
"""

from __future__ import annotations

import datetime as dt

from traen.plan.dates import iso_week_of, week_monday
from traen.plan.schema import WeekFile

_OF_FOR_SPORT = {"run": "threshold_pace", "bike": "ftp", "swim": "css"}


def endurance_session(
    *,
    sport: str,
    day: str,
    minutes: float | None,
    workout_type: str,
    sid: str,
    title: str | None = None,
    percent: float = 70.0,
    difficulty: int = 5,
    structure_yaml: str | None = None,
    key_session: str | None = None,
) -> str:
    """One run/bike/swim session as a YAML list item (2-space indent base).

    ``minutes=None`` omits ``estimated_duration_minutes`` entirely, reproducing
    a session whose duration could not be derived at write time (validation's
    DURATION_UNRESOLVED warning, which does not block the write). One such
    session exists in the live store.

    ``key_session`` links the session to one of its block's key sessions
    (``general_info.key_session``), written as given — quoted, so a test can
    keep its case and inner spacing.
    """
    title = title or f"{sport}-{workout_type}"
    structure = structure_yaml or (
        "        - type: segment\n"
        "          intent: work\n"
        "          name: main\n"
        f"          prescription: {{mode: time, time_minutes: {minutes or 30}}}\n"
        f"          targets: {{intensity: {{percent: {percent}, of: {_OF_FOR_SPORT[sport]}}}}}\n"
    )
    duration_line = (
        "" if minutes is None else f"        estimated_duration_minutes: {minutes}\n"
    )
    link_line = "" if key_session is None else f'        key_session: "{key_session}"\n'
    return (
        f"  - id: {sid}\n"
        f"    day: {day}\n"
        f"    sport: {sport}\n"
        f"    title: {title}\n"
        "    purpose: test\n"
        "    prescription:\n"
        f"      description: {title}\n"
        "      general_info:\n"
        f"        title: {title}\n"
        f"        workout_type: {workout_type}\n"
        + duration_line
        + "        purpose: test\n"
        f"        difficulty: {difficulty}\n"
        + link_line
        + "      session_structure:\n" + structure
    )


def strength_session(
    *, day: str, minutes: float, workout_type: str, sid: str, title: str | None = None, difficulty: int = 5,
) -> str:
    title = title or f"strength-{workout_type}"
    return (
        f"  - id: {sid}\n"
        f"    day: {day}\n"
        "    sport: strength\n"
        f"    title: {title}\n"
        "    purpose: test\n"
        "    export_to_garmin: false\n"
        "    prescription:\n"
        f"      description: {title}\n"
        "      general_info:\n"
        f"        title: {title}\n"
        f"        workout_type: {workout_type}\n"
        f"        estimated_duration_minutes: {minutes}\n"
        "        purpose: test\n"
        "        equipment_needed: []\n"
        f"        difficulty: {difficulty}\n"
        "      blocks: []\n"
    )


def week_yaml(iso_week: str, sessions: list[str]) -> str:
    head = f"iso_week: {iso_week}\n"
    if not sessions:
        return head + "sessions: []\n"
    return head + "sessions:\n" + "".join(sessions)


def week_before(week: WeekFile) -> WeekFile:
    """The ISO week before ``week`` with no stored session: what the audit hands a section
    for a previous week nothing is planned in."""
    return WeekFile(iso_week=iso_week_of(week_monday(week.iso_week) - dt.timedelta(days=7)), sessions=[])
