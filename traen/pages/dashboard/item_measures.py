"""An item's measures as the screens print them (the Plan's goals, Memory's goals and hypotheses): what each stood
at in the item's latest stamp and, a threshold only, what the pipeline selects today.

A measure prints what the item's latest stamp stored (a W/kg in ``weight_measures.w_per_kg_text``'s wording), and an
ongoing goal's also what it stood at when the goal began (``traen.plan.goal_progress``, the brief's own rule); a
threshold also prints what the pipeline selects today (``get_threshold_state``), and no other measure is
recomputed. It imports none of the brief's measure printers (``plan_measures``; ``page-cache-reads``).
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from typing import Any

import structlog
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.weight_measures import w_per_kg_text
from traen.db.errors import log_swallowed
from traen.plan.goal_progress import (
    Began,
    after_began,
    began,
    best_alone,
    bests_since,
    exercise_name,
    kept,
    nothing_newer,
    set_text,
    weeks_from,
    weeks_since,
    window_from,
)
from traen.schemas.dashboard import PlanMeasureView

logger = structlog.get_logger(__name__)

#: An anchor's name on screen.
ANCHOR_LABELS = {
    "ftp": "FTP", "critical_power": "Critical power", "w_prime": "W′", "lt1_power": "LT1 power",
    "lthr_bike": "LTHR, bike", "hr_max_bike": "Max HR, bike", "threshold_pace": "Threshold pace",
    "critical_speed": "Critical speed", "d_prime": "D′", "lt1_pace": "LT1 pace", "lthr_run": "LTHR, run",
    "hr_max_run": "Max HR, run", "css": "CSS", "lt1_pace_swim": "LT1 pace, swim",
}
#: A measure's name on screen, by its ``measure``.
MEASURE_LABELS = {
    "test_result": "Test result", "load_model": "Fitness, fatigue and form (model)",
    "week_volume": "Week volume", "done_of_planned": "Done of planned", "session_rpe": "Session RPE",
    "efficiency_factor": "Efficiency factor", "hrv_7d": "HRV, 7-day average", "resting_hr": "Resting heart rate",
    "checkin_answers": "Check-in answers", "race_time": "Race time", "best_effort": "Best effort",
    "longest_session": "Longest session", "body_weight": "Body weight", "w_per_kg": "W/kg",
    "weekly_sessions": "Weeks trained", "exercise_best": "Best logged set",
}

# ── values ───────────────────────────────────────────────────────────────────


def _clock(hours: float) -> str:
    """Hours as the screens write them: 8, 9:30, 2:05 (the client's ``hoursPart``), a half minute
    rounded up as the client's ``Math.round`` does (Python's ``round`` would round it to even)."""
    minutes = math.floor(hours * 60 + 0.5)
    return f"{minutes // 60}" if minutes % 60 == 0 else f"{minutes // 60}:{minutes % 60:02d}"


def _hours(minutes: float) -> str:
    return f"{_clock(minutes / 60)} h"


def hours_range(low: float, high: float) -> str:
    """An hours range, "8–9:30 h", one figure when both ends agree: the client's ``hoursText``."""
    return f"{_clock(low)} h" if _clock(low) == _clock(high) else f"{_clock(low)}–{_clock(high)} h"


#: A pace unit as the screens write it (``DESIGN.md``, Copy: "4:18 /km", "1:38 /100 m").
PACE_UNITS = {"min/km": "/km", "min/100m": "/100 m", "min/mi": "/mi"}


def _shown(display_value: object, display_unit: object) -> str | None:
    """A threshold's value and unit as one text, a pace in the screens' form: the one rule for both
    the stamped value and today's."""
    if not display_value:
        return None
    unit = PACE_UNITS.get(str(display_unit or ""), str(display_unit or ""))
    return f"{display_value} {unit}".strip()


def _measure_label(ref: dict) -> str:
    measure = ref.get("measure")
    if measure == "threshold":
        return ANCHOR_LABELS.get(str(ref.get("anchor")), str(ref.get("anchor")))
    label = MEASURE_LABELS.get(str(measure), str(measure).replace("_", " ").capitalize())
    if measure == "w_per_kg":
        return f"W/kg ({ANCHOR_LABELS.get(str(ref.get('anchor')), ref.get('anchor'))})"
    if measure == "weekly_sessions":
        sport = "" if ref.get("sport") == "all" else f", {ref.get('sport')}"
        return f"{label}{sport}, at least {_times(ref.get('at_least'), ref.get('per', 'day'))}"
    if measure == "exercise_best":
        return f"{label}, {exercise_name(str(ref.get('exercise')))}"
    if measure in ("longest_session", "week_volume", "best_effort", "efficiency_factor") and ref.get("sport"):
        label += f", {ref['sport']}"
    if measure == "best_effort" and ref.get("effort"):
        label += f" {ref['effort']}"
    if ref.get("iso_week"):
        label += f", {ref['iso_week']}"
    return label


def _times(n: Any, one: str) -> str:
    return f"{n} {one}" if n == 1 else f"{n} {one}s"


def _threshold_text(value: dict) -> str | None:
    if not value.get("available"):
        return None
    return _shown(value.get("display_value"), value.get("display_unit"))


def value_text(value: Any, start: Began | None = None) -> str | None:
    """A stamped value as a short text, for the measures that have one plain number; None for the
    rest (their values are the brief's to print) and for a value that was not available. ``start``: where a
    goal began, for a measure that counts weeks or logged days, so that it counts those after it."""
    if not isinstance(value, dict) or not value.get("available"):
        return None
    measure = value.get("measure")
    if measure == "threshold":
        return _threshold_text(value)
    if measure == "w_per_kg" and isinstance(value.get("w_per_kg"), int | float):
        return w_per_kg_text(value["w_per_kg"])
    if measure == "body_weight":
        mean = (value.get("window") or {}).get("mean_kg")
        return f"{mean:.1f} kg" if isinstance(mean, int | float) else None
    if measure == "hrv_7d" and isinstance(value.get("trend_7d_geomean_ms"), int | float):
        return f"{value['trend_7d_geomean_ms']:.0f} ms"
    if measure == "resting_hr" and isinstance(value.get("mean_7d"), int | float):
        return f"{value['mean_7d']:.0f} bpm"
    if measure == "best_effort" and isinstance(value.get("best"), str):
        return value["best"]
    if measure == "longest_session":
        primary = value.get("by_distance") if value.get("primary") == "distance" else value.get("by_duration")
        if isinstance(primary, dict):
            if value.get("primary") == "distance" and isinstance(primary.get("distance_km"), int | float):
                return f"{primary['distance_km']:.1f} km"
            if isinstance(primary.get("minutes"), int | float):
                return _hours(primary["minutes"])
    if measure == "race_time":
        for key in ("official", "watch_timer", "watch_elapsed", "moving"):
            line = value.get(key)
            if isinstance(line, dict) and isinstance(line.get("clock"), str):
                return line["clock"]
    if measure == "load_model":
        named = (("ctl", "fitness"), ("atl", "fatigue"), ("tsb", "form"))
        parts = [f"{name} {_whole(value[key])}" for key, name in named
                 if isinstance(value.get(key), int | float)]
        return ", ".join(parts) or None
    if measure == "week_volume":
        # A zero is a value: a week with nothing recorded reads "0 h".
        minutes = (value.get("total") or {}).get("minutes")
        return _hours(minutes) if isinstance(minutes, int | float) else None
    if measure == "done_of_planned":
        sports = [row for row in (value.get("by_sport") or {}).values() if isinstance(row, dict)]
        planned = sum(row.get("planned_minutes") or 0 for row in sports)
        done = sum(row.get("done_minutes") or 0 for row in sports)
        return f"planned {_hours(planned)}, done {_hours(done)}" if sports else None
    if measure == "session_rpe":
        rpes = [e.get("rpe") for e in value.get("entries") or [] if isinstance(e, dict)]
        return f"RPE {rpes[0]:g}" if len(rpes) == 1 and isinstance(rpes[0], int | float) else None
    if measure == "weekly_sessions":
        weeks = weeks_since(value, start)
        unknown = sum(week["reads"] == "unknown" for week in weeks)
        latest = "the latest " if weeks_from(value, start) else ""
        return (f"{kept(weeks)} of {latest}{_times(len(weeks), 'week')}" + (f", {unknown} unknown" if unknown else "")
                if weeks else "no full week")
    if measure == "exercise_best":
        return ", ".join(set_text(found.best) for found in bests_since(value, start)) or "logged without reps"
    if measure == "efficiency_factor" and isinstance(value.get("week_ef_median"), int | float):
        return f"{value['week_ef_median']:.2f}"
    return None


def since_text(value: Any, start: Began) -> str | None:
    """A later stamp's value as what it says of the time since the goal began, in the brief's own rule
    (``nothing_newer``): "6 reps since", "5 of the latest 8 weeks", "nothing new since"."""
    if isinstance(value, dict) and nothing_newer(value, start):
        return "none better since" if best_alone(value) else "nothing new since"
    shown = value_text(value, start)
    if shown is None or weeks_from(value, start):
        return shown
    first = window_from(value, start)
    if first is None:
        return f"{shown} since"
    return f"{shown} in the latest {(dt.date.fromisoformat(value['ends_on']) - first).days + 1} days"


def _whole(value: float) -> str:
    """A number to the unit, half up as the client rounds, never "-0"."""
    n = math.floor(value + 0.5)
    return str(n if n != 0 else 0)


#: A stamped value the page cannot print as one plain figure (a test review, check-in answers).
NOT_SHOWN = "not shown here"


class Thresholds:
    """Today's selected thresholds, read once through the pipeline when an item names one, by the
    stamp's own rule (``plan_measures.print_threshold``: ``anchor_statuses`` on the day, its
    selection, a stale one included), so the two columns differ only where the selection moved.
    A failed read leaves today's value out and says so (``unreadable``), never a 500 on the page,
    as the Profile does (m003 ARCH-005); a database failure surfaces."""

    def __init__(self, session: Session, today: dt.date) -> None:
        self._session, self._today = session, today
        self._read: dict[str, tuple[str | None, dt.date | None]] | None = None
        self.unreadable = False

    def get(self, anchor: str) -> tuple[str | None, dt.date | None]:
        if self._read is None:
            try:
                self._read = self._load()
            except SQLAlchemyError:
                raise
            except Exception as exc:  # noqa: BLE001 — see the docstring
                log_swallowed(logger, "item_measures: thresholds unavailable", exc)
                self._read, self.unreadable = {}, True
        return self._read.get(anchor, (None, None))

    def _load(self) -> dict[str, tuple[str | None, dt.date | None]]:
        from traen.analytics.threshold_state.status import anchor_statuses
        from traen.analytics.threshold_state.vocabulary import anchor_name
        from traen.analytics.zones_view import normalise_as_of

        out: dict[str, tuple[str | None, dt.date | None]] = {}
        for anchor_id, standing in anchor_statuses(self._session, as_of=normalise_as_of(self._today)).items():
            selected = standing.anchor
            if selected is None or selected.value is None or not selected.display_value:
                continue
            out[anchor_name(anchor_id)] = (_shown(selected.display_value, selected.display_unit), selected.source_date)
        return out


def measure_views(refs: list[dict], stamp: dict | None, thresholds: Thresholds,
                  *, after_the_fact: bool = False, since_start: Sequence[dict] = ()) -> list[PlanMeasureView]:
    """An item's ``measures`` (each ref as JSON): each as the item's latest ``stamp`` printed it and, a
    threshold only, today. An item recorded afterwards carries no stamp to show. ``since_start``: every stamp of an
    ongoing goal, oldest first, for where it began; a goal written once has its one stamp alone."""
    stamp = stamp or {}
    stamped_on = a_day(stamp.get("athlete_today"))
    values = {repr(_key(pair.get("ref"))): pair.get("value")
              for pair in stamp.get("values", []) if isinstance(pair, dict)}
    out: list[PlanMeasureView] = []
    for ref in refs:
        ref = {k: v for k, v in ref.items() if v is not None}
        stored = values.get(repr(_key(ref)))
        start = began(since_start, ref)
        if start is None or start.value is None or start.value_day == stamped_on:
            start = None  # written once: the one stamp is the beginning
        at_start = value_text(start.value) if start is not None else None
        then = None if after_the_fact else value_text(stored) if at_start is None else since_text(stored, start)
        # A stamped value that is there but no plain figure: said, never a bare dash.
        note = NOT_SHOWN if then is None and isinstance(stored, dict) and stored.get("available") else None
        today, today_on = (None, None)
        if ref.get("measure") == "threshold":
            today, today_on = thresholds.get(str(ref.get("anchor")))
            if at_start is not None and today_on is not None and not after_began(today_on, start):
                today, today_on = None, None  # the value the goal began with, or an older one
        out.append(PlanMeasureView(label=_measure_label(ref), began=at_start,
                                   began_on=start.value_day if at_start else None, then=then, then_note=note,
                                   then_on=stamped_on if then else None, today=today, today_on=today_on))
    return out


def _key(ref: Any) -> Any:
    return tuple(sorted(ref.items())) if isinstance(ref, dict) else ref


def a_day(value: Any) -> dt.date | None:
    """``value`` as a day (a date, or its ISO text), None for anything else."""
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None
