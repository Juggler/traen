"""The brief's training block (WORKLOG D225): the weeks around this one, one TSV row per ISO week, so
the athlete's Claude sees where this week sits in the block before it reads the plan's text. Read at
the brief alone (``traen.coach.items.brief`` takes :func:`brief_block` injected: this module reaches
the commitments); a session write answers with its own weeks (``traen.coach.dose``).

**The weeks** (:func:`block_weeks`): the :data:`WEEKS_BEFORE` ISO weeks before this one, this week,
and the weeks after it to the one holding the current phase's last day (the set phase whose
``starts_on`` … ``ends_on`` holds today), at most :data:`MAX_AHEAD`; :data:`AHEAD_NO_PHASE` when no
phase holds today; the next week always, since the dose part shows it beside this one.

**Each row** (:data:`COLUMNS`): the week item's ``role`` and ``hours`` (``min``-``max``), or ``-``;
the hours and load planned and done; each sport's minutes, rehab on its own column beside strength;
the longest run and ride by minutes; the farthest run recorded; and every open goal dated in the
week, by id and priority.

- **Planned** is what the dated audit counts for a week (``traen.analytics.audit.ramp``): each stored
  session's minutes (``session_minutes``: an unresolved duration counts 0) and its load estimated on
  the set for its date (``estimate_session_tss`` on ``zones_view.day_inputs``, so a day before today
  is costed on today's set, as the audit costs any session), and each commitment occurrence's
  minutes and estimated load. The longest planned is the authored sessions' alone, as the ramp's.
- **Done** is the activities on the athlete's days through today, each sport's minutes and stored
  load summed as the audit's baselines sum them (``traen.analytics.audit.baselines``); the longest
  by its minutes, the farthest run by its recorded distance.
- **Rehab** is counted by the dose's one rule (WORKLOG D223, E-S207): a planned strength session
  typed ``rehab`` or ``mobility`` on ``rehab_min`` (``audit.common.row_sport``), and on the done side
  a recording that completed one (``executed_sessions.activity_kinds``, read only for a week that
  holds a rehab session, the one week it can name one in); ``strength_min`` is the rest of
  strength. Its hours and load stay in the week's totals.
- A week before this one prints its sport and longest cells done, a week after it planned, and this
  week ``done/planned``; ``planned_h`` and ``load_planned`` are planned in every row, ``done_h`` and
  ``load_done`` done where a day of the week has passed. The legend line above the table says so.

Facts side by side: no ratio and no difference between the sides (E-S20, E-S35), no verdict.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy.orm import Session

from traen.analytics.audit.common import REHAB
from traen.output import tsv_table
from traen.plan.dates import iso_week_of, monday_of, session_date, week_monday
from traen.plan.schema import WeekFile
from traen.schemas.plan_items import GoalFormat, PhaseFormat, WeekFormat

#: The ISO weeks before this one the block shows.
WEEKS_BEFORE = 4
#: The most weeks after this one: to the current phase's end, at most these.
MAX_AHEAD = 8
#: The weeks after this one when no phase holds today.
AHEAD_NO_PHASE = 4
#: The rows with a minutes column, in order, rehab apart from strength (``audit.common.REHAB``); another
#: sport's minutes count in the hours alone.
SPORTS = ("run", "bike", "swim", "strength", REHAB)
#: The table's columns, in order.
COLUMNS = [
    "week", "role", "hours", "planned_h", "done_h", "load_planned", "load_done", "run_min", "bike_min", "swim_min",
    "strength_min", "rehab_min", "longest_run_min", "longest_run_km", "longest_ride_min", "goal",
]

When = Literal["past", "this", "ahead"]


@dataclass
class Tally:
    """One side, planned or done, of one week."""

    minutes: float = 0.0
    load: float = 0.0
    sport_minutes: dict[str, float] = field(default_factory=dict)
    #: The longest session by minutes, per sport.
    longest: dict[str, float] = field(default_factory=dict)
    #: The farthest run, in kilometres (the done side alone: no planned session carries a distance).
    run_km: float | None = None

    def add(self, sport: str, minutes: float, load: float, *, longest: bool = True, km: float | None = None) -> None:
        self.minutes += minutes
        self.load += load
        self.sport_minutes[sport] = self.sport_minutes.get(sport, 0.0) + minutes
        if longest:
            self.longest[sport] = max(self.longest.get(sport, 0.0), minutes)
        if sport == "run" and km is not None:
            self.run_km = max(self.run_km or 0.0, km)


def block_weeks(today: dt.date, phase: PhaseFormat | None) -> list[str]:
    """The block's ISO weeks, earliest first (the module docstring)."""
    this = monday_of(today)
    ahead = AHEAD_NO_PHASE if phase is None else min(MAX_AHEAD, max(1, (monday_of(phase.ends_on) - this).days // 7))
    return [iso_week_of(this + dt.timedelta(weeks=n)) for n in range(-WEEKS_BEFORE, ahead + 1)]


def _when(iso_week: str, this: str) -> When:
    return "past" if iso_week < this else "this" if iso_week == this else "ahead"


def _whole(value: float | None) -> str:
    return "-" if value is None else f"{value:.0f}"


def _hours(minutes: float | None) -> str:
    return "-" if minutes is None else f"{minutes / 60:.1f}"


def _side(when: When, done: float | None, planned: float | None) -> str:
    """A sport or longest cell: done for a past week, planned for a week ahead, ``done/planned`` this week."""
    if when == "past":
        return _whole(done)
    if when == "ahead":
        return _whole(planned)
    return f"{_whole(done)}/{_whole(planned)}"


def block_rows(
    weeks: Sequence[str], *, today: dt.date, items: dict[str, WeekFormat], goals: Iterable[GoalFormat],
    planned: dict[str, Tally], done: dict[str, Tally],
) -> list[dict[str, str]]:
    """One row per week of ``weeks``: the week item's role and hours, the two sides' figures, and the open
    goals dated in the week (``on``), by id and priority."""
    this = iso_week_of(today)
    dated: dict[str, list[str]] = {}
    for goal in goals:
        dated.setdefault(iso_week_of(goal.on), []).append(f"{goal.id} {goal.priority}")
    rows: list[dict[str, str]] = []
    for iso in weeks:
        when = _when(iso, this)
        item = items.get(iso)
        plan = planned.get(iso, Tally())
        did = None if when == "ahead" else done.get(iso, Tally())
        hours = item.hours if item is not None else None
        row = {
            "week": iso,
            "role": item.role if item is not None else "-",
            "hours": f"{hours.min:g}-{hours.max:g}" if hours is not None else "-",
            "planned_h": _hours(plan.minutes),
            "done_h": _hours(did.minutes if did else None),
            "load_planned": _whole(plan.load),
            "load_done": _whole(did.load if did else None),
        }
        for sport in SPORTS:
            row[f"{sport}_min"] = _side(when, did.sport_minutes.get(sport, 0.0) if did else None,
                                        plan.sport_minutes.get(sport, 0.0))
        row["longest_run_min"] = _side(when, did.longest.get("run") if did else None, plan.longest.get("run"))
        row["longest_run_km"] = "-" if did is None or did.run_km is None else f"{did.run_km:.1f}"
        row["longest_ride_min"] = _side(when, did.longest.get("bike") if did else None, plan.longest.get("bike"))
        row["goal"] = ", ".join(dated.get(iso, [])) or "-"
        rows.append(row)
    return rows


def legend(today: dt.date) -> str:
    """The line above the table: which side each cell reads."""
    return (f"sport and longest cells: done before {iso_week_of(today)}, planned after it, done/planned in it (done "
            f"through {today.isoformat()}); rehab_min: strength typed rehab or mobility, done when it completed one, "
            f"not in strength_min; longest_run_km: the farthest run recorded")


def _planned(session: Session, weeks: Sequence[str], stored: Sequence[WeekFile], *, today: dt.date) -> dict[str, Tally]:
    """Each week's planned side: its stored sessions (``stored``, a rehab one on its own row,
    ``row_sport``) and its commitment occurrences."""
    from traen.analytics.audit.common import row_sport, session_minutes
    from traen.analytics.commitment_view import occurrences_for
    from traen.analytics.forecast.estimator import estimate_session_tss
    from traen.analytics.zones_view import day_inputs

    inputs = day_inputs(session, as_of=today)
    out: dict[str, Tally] = {}
    for week in stored:
        tally = out.setdefault(week.iso_week, Tally())
        for planned in week.sessions:
            load = estimate_session_tss(planned, *inputs.on(session_date(week.iso_week, planned.day))).tss
            tally.add(row_sport(planned), session_minutes(planned), load)
    first, last = week_monday(weeks[0]), week_monday(weeks[-1]) + dt.timedelta(days=6)
    for occurrence in occurrences_for(session, start=first, end=last):
        out.setdefault(iso_week_of(occurrence.day), Tally()).add(
            occurrence.sport, occurrence.duration_minutes, occurrence.estimated_load or 0.0, longest=False)
    return out


def _done(session: Session, weeks: Sequence[str], stored: Sequence[WeekFile], *, today: dt.date) -> dict[str, Tally]:
    """Each week's done side, through today: a recording that completed a rehab session on the rehab row
    (``executed_sessions.activity_kinds``, read for the weeks of ``stored`` through today holding one)."""
    from traen.analytics.activity_history import activities_on_days
    from traen.analytics.audit.common import is_rehab
    from traen.analytics.executed_sessions import activity_kinds
    from traen.timezone import athlete_day, athlete_zone

    this = iso_week_of(today)
    rehab: set[str] = set()
    for week in stored:
        if week.iso_week <= this and any(is_rehab(s) for s in week.sessions):
            rehab |= {key for key, kind in activity_kinds(session, week.iso_week).items() if kind == REHAB}
    zone = athlete_zone()
    out: dict[str, Tally] = {}
    for activity in activities_on_days(session, week_monday(weeks[0]), today):
        out.setdefault(iso_week_of(athlete_day(activity.started_at, zone)), Tally()).add(
            REHAB if str(activity.id) in rehab else activity.sport_type.value, float(activity.duration_minutes or 0),
            float(activity.load_score or 0.0), km=activity.distance_km)
    return out


def read_block(session: Session, *, today: dt.date) -> list[dict[str, str]]:
    """The block's rows for the athlete the session is scoped to, on their ``today``."""
    from traen.plan import items_read
    from traen.plan.loader import load_weeks

    phase = next((p for p in items_read.set_phases(session) if p.starts_on <= today <= p.ends_on), None)
    weeks = block_weeks(today, phase)
    stored = load_weeks(session, list(weeks))
    return block_rows(
        weeks, today=today, items=items_read.set_weeks(session, weeks), goals=items_read.open_goals(session),
        planned=_planned(session, weeks, stored, today=today), done=_done(session, weeks, stored, today=today),
    )


def brief_block(session: Session, *, today: dt.date) -> list[str]:
    """The brief's block part: the legend line, then the TSV table."""
    return [legend(today), *tsv_table(read_block(session, today=today), columns=COLUMNS).splitlines()]
