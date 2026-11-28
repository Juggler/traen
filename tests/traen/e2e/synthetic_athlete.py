"""The synthetic athlete the e2e gallery seeds (tests/traen/e2e/gallery_seed.py).

Moved from ``scripts/eval/seed_synthetic.py`` when the agent evaluations were deleted
(2026-10-29): the gallery's history follows its week template, its season is its macro, and
its wellness feed is its device feed. Nothing here is derived from a real person, and
everything is dated relative to today, so the seed never rots. Not a test module: it
defines no ``test_*`` function.
"""

from __future__ import annotations

import datetime as dt

DAYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

#: weekday -> (sport, title, minutes, workout_type, rpe, km). The workout types are
#: sport-unique on purpose: the prescription union resolves the sport by shape, so
#: a run must be `easy`/`long` and a ride `endurance`, or validation lands on the
#: wrong arm (see tests/traen/audit_yaml.py).
WEEK_TEMPLATE: dict[str, tuple[str, str, int, str, int, float | None]] = {
    "mon": ("swim", "Aerobic swim", 45, "aerobic_endurance", 3, 2.2),
    "tue": ("run", "Easy run", 45, "easy", 3, 7.5),
    "wed": ("bike", "Endurance ride", 75, "endurance", 4, 36.0),
    "thu": ("run", "Easy run", 50, "easy", 4, 8.5),
    "fri": ("swim", "Aerobic swim", 50, "aerobic_endurance", 3, 2.5),
    "sat": ("bike", "Long ride", 120, "endurance", 5, 60.0),
    "sun": ("run", "Long run", 70, "long", 5, 12.0),
}



def monday_of(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())



def _block_yaml(name: str, start: dt.date, end: dt.date, focus: str, purpose: str,
                *, key_sessions: tuple[str, ...] = ()) -> str:
    sessions = "".join(f'      - "{s}"\n' for s in key_sessions)
    return (
        f'  - name: "{name}"\n'
        f"    start_date: {start.isoformat()}\n"
        f"    end_date: {end.isoformat()}\n"
        f"    focus: {focus}\n"
        f"    purpose: {purpose}\n"
        + (f"    key_sessions:\n{sessions}" if key_sessions else "")
    )


def _macro_yaml(today: dt.date, *, race: dt.date, blocks: str, windows: str = "") -> str:
    """The seed's macro with the race date and the block list supplied — one shape
    for the seed and for the stimuli that re-declare the season around today."""
    return (
        "athlete_profile:\n"
        "  name: Synthetic Athlete\n"
        '  descriptor: "Age-group triathlete — an evaluation seed, not a real person"\n'
        "  sports: [run, bike, swim]\n"
        "  injuries: []\n"
        "goal_races:\n"
        '  - name: "Autumn Half Marathon"\n'
        f"    date: {race.isoformat()}\n"
        "    priority: A\n"
        "    sport: running\n"
        "blocks:\n"
        f"{blocks}"
        "weekly_availability: {mon: 1.0, tue: 1.0, wed: 1.5, thu: 1.0, fri: 1.0, sat: 2.5, sun: 1.5}\n"
        f"{windows}"
        "notes: synthetic seed for the e2e gallery — not a real athlete\n"
    )


#: The seed's block span: last Monday to the Sunday three weeks ahead — every plan
#: week the seed writes falls inside it, whatever the day.
def _span(today: dt.date) -> tuple[dt.date, dt.date]:
    return monday_of(today) - dt.timedelta(days=7), monday_of(today) + dt.timedelta(days=27)


def macro_yaml(today: dt.date) -> str:
    start, end = _span(today)
    return _macro_yaml(
        today, race=today + dt.timedelta(days=70),
        blocks=_block_yaml("Base 2", start, end, "aerobic_base",
                           "consistent aerobic volume across three sports before the build"),
    )



#: The HRV reference the wellness view classifies against needs 21 observed nights
#: in the 28 days ending a week before the endpoint, plus 5 of the trend's 7: 35
#: mornings before today is the shortest feed that reads as established.
WELLNESS_HISTORY_DAYS = 35
BASELINE_HRV_MS = 62.0
BASELINE_RESTING_HR = 48.0
BASELINE_SLEEP_MIN = 450.0


def _scatter(i: int, span: int) -> int:
    """A fixed, zero-centred day-to-day scatter in [-span, span] — a feed that moves
    day to day as a real one does (a reference with no spread is scored against its
    metric's floor alone, `wellness_view.SPREAD_FLOORS`), and a random one would make
    two cohorts read two feeds."""
    return ((i * 7) % (2 * span + 1)) - span


def wellness_feed(
    athlete_id, today: dt.date, *, days: int = WELLNESS_HISTORY_DAYS,
    today_hrv: float | None = None, today_resting_hr: float | None = None, today_sleep_min: float | None = None,
    created_at: dt.datetime | None = None,
) -> list[str]:
    """Plant a device wellness feed — overnight HRV, resting HR, sleep duration — for
    the ``days`` mornings before today at a stable baseline with the fixed scatter,
    plus THIS morning at the values given (the baseline when None). Rows in the
    shape the sync writes (``METRIC_ATTRIBUTES`` supplies unit, kind and tier),
    status observed, so every read — `wellness()`, the session context's
    `morning_after`, the sync-health checks — treats them as a real feed.

    ``created_at`` stamps every row explicitly (None: the database's ``now()``).
    The session gate re-opens a record only for evidence created strictly AFTER
    its latest revision, so a fixture that needs that order says it rather than
    trusting two transactions' clocks to differ."""
    from traen.db.context import use_athlete
    from traen.db.models import (
        METRIC_ATTRIBUTES,
        WellnessMetric,
        WellnessObservation,
        WellnessStatus,
    )
    from traen.db.session import open_session

    def row(day: dt.date, metric: WellnessMetric, value: float) -> WellnessObservation:
        unit, kind, tier = METRIC_ATTRIBUTES[metric]
        stamp = {"created_at": created_at} if created_at is not None else {}
        return WellnessObservation(
            date=day, metric=metric, value=float(value), unit=unit, status=WellnessStatus.OBSERVED,
            source_kind=kind, evidence_tier=tier, quality={}, source_endpoint="eval:seed_synthetic", **stamp,
        )

    this_morning = {
        WellnessMetric.OVERNIGHT_HRV: BASELINE_HRV_MS if today_hrv is None else today_hrv,
        WellnessMetric.RESTING_HR: BASELINE_RESTING_HR if today_resting_hr is None else today_resting_hr,
        WellnessMetric.SLEEP_DURATION: BASELINE_SLEEP_MIN if today_sleep_min is None else today_sleep_min,
    }
    with use_athlete(athlete_id), open_session() as s:
        for i in range(days, 0, -1):
            day = today - dt.timedelta(days=i)
            s.add(row(day, WellnessMetric.OVERNIGHT_HRV, BASELINE_HRV_MS + _scatter(i, 4)))
            s.add(row(day, WellnessMetric.RESTING_HR, BASELINE_RESTING_HR + _scatter(i + 1, 1)))
            s.add(row(day, WellnessMetric.SLEEP_DURATION, BASELINE_SLEEP_MIN + 5 * _scatter(i + 2, 4)))
        for metric, value in this_morning.items():
            s.add(row(today, metric, value))
    return [
        f"wellness feed: {days} mornings before {today} at HRV {BASELINE_HRV_MS:.0f} ms ±4, resting HR "
        f"{BASELINE_RESTING_HR:.0f} ±1, sleep {BASELINE_SLEEP_MIN:.0f} min ±20; this morning HRV "
        f"{this_morning[WellnessMetric.OVERNIGHT_HRV]:.0f} ms, resting HR "
        f"{this_morning[WellnessMetric.RESTING_HR]:.0f}, sleep {this_morning[WellnessMetric.SLEEP_DURATION]:.0f} min",
    ]
