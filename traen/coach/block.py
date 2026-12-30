"""The brief's weeks back and ahead (WORKLOG D225): the weeks around this one, one TSV row per ISO
week, so the athlete's Claude sees where this week sits in its phase before it reads the plan's text.
Read at the brief alone (``traen.coach.items.brief`` takes :func:`brief_block` injected: this module
reaches the commitments); a session write answers with its own weeks (``traen.coach.dose``).

**The weeks** (:func:`block_weeks`): the :data:`WEEKS_BEFORE` ISO weeks before this one, this week,
and the weeks after it to the one holding the current phase's last day (``items_read.phase_holding``),
at most :data:`MAX_AHEAD`; :data:`AHEAD_NO_PHASE` when no phase holds today; the next week always,
since the dose part shows it beside this one.

**Each row** (:data:`COLUMNS`): the week item's ``role`` and ``hours`` (``min``-``max``), or ``-``;
the hours and load planned and done; each sport's minutes, rehab on its own column beside strength;
the runs (``runs``: each planned session, commitment occurrence or recording counted in ``run_min`` is
one, WORKLOG D243, E-S232; traen merges no recordings, E-S210); the longest run and ride by minutes; the
farthest run recorded; and the open goals dated in the week, by id and priority, the A goals first, at most
:data:`GOALS_SHOWN` and the rest counted.

- **Planned** is what the dated audit counts for a week (``traen.analytics.audit.ramp``): each stored
  session's minutes (``session_minutes``: an unresolved duration counts 0) and its load estimated on
  the set for its date (``estimate_session_tss`` on ``zones_view.day_inputs``, so a day before today
  is costed on today's set, as the audit costs any session), and each commitment occurrence's
  minutes and estimated load. The longest planned is the authored sessions' alone, as the ramp's.
  A week with no stored session and no occurrence reads ``-`` on the planned side, never ``0``: no
  plan was stored, which is not a plan of nothing beside what was done. A week holding a stored
  session that no longer reads (a free-text ``day``, content that no longer validates) reads ``-``
  there too and is named under the table with the count (:func:`_stored_weeks`): one row never
  takes the other weeks with it.
- **Done** is the activities on the athlete's days through today, each sport's minutes and stored
  load summed as the audit's baselines sum them (``traen.analytics.audit.baselines``); the longest
  by its minutes, the farthest run by its recorded distance. A commitment-shaped recording (the
  week reader's attribution, ``completion.commitment_shaped_activity_ids``) counts in the minutes and
  load but is never a longest, as a commitment never is on the planned side.
- **Rehab** is counted by the dose's one rule (WORKLOG D223, E-S207): a planned strength session
  typed ``rehab`` or ``mobility`` on ``rehab_min`` (``audit.common.row_sport``), and on the done side
  a recording that completed one (``executed_sessions.activity_kinds``, read only for a week that
  holds a rehab session, the one week it can name one in); ``strength_min`` is the rest of
  strength. Its hours and load stay in the week's totals.
- A week before this one prints its sport and longest cells done, a week after it planned, and this
  week ``done/planned``; ``planned_h`` and ``load_planned`` are planned in every row, ``done_h`` and
  ``load_done`` done where a day of the week has passed. The legend line above the table says so,
  and that a planned load is estimated on today's thresholds while a done load is as stored.

Facts side by side: no ratio and no difference between the sides (E-S20, E-S35), no verdict.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from sqlalchemy.orm import Session

from traen.analytics.audit.common import REHAB
from traen.output import tsv_table
from traen.plan.dates import iso_week_of, monday_of, session_date, week_monday, week_span
from traen.plan.schema import PlannedSession
from traen.schemas.plan_items import GoalFormat, PhaseFormat, WeekFormat

if TYPE_CHECKING:
    from traen.db.models import ActivityResult
    from traen.plan.commitments import StandingCommitment

#: The ISO weeks before this one the table shows.
WEEKS_BEFORE = 4
#: The most weeks after this one: to the current phase's end, at most these.
MAX_AHEAD = 8
#: The weeks after this one when no phase holds today.
AHEAD_NO_PHASE = 4
#: The most goals a week's ``goal`` cell names; the rest are counted (``+N``).
GOALS_SHOWN = 2
#: The rows with a minutes column, in order, rehab apart from strength (``audit.common.REHAB``); another
#: sport's minutes count in the hours alone.
SPORTS = ("run", "bike", "swim", "strength", REHAB)
#: The table's columns, in order.
COLUMNS = [
    "week", "role", "hours", "planned_h", "done_h", "load_planned", "load_done", "run_min", "runs", "bike_min",
    "swim_min", "strength_min", "rehab_min", "longest_run_min", "longest_run_km", "longest_ride_min", "goal",
]

When = Literal["past", "this", "ahead"]


@dataclass
class Tally:
    """One side, planned or done, of one week."""

    minutes: float = 0.0
    load: float = 0.0
    sport_minutes: dict[str, float] = field(default_factory=dict)
    #: The sessions or recordings, per sport: each one, a commitment's included, as its minutes are.
    count: dict[str, int] = field(default_factory=dict)
    #: The longest session by minutes, per sport.
    longest: dict[str, float] = field(default_factory=dict)
    #: The farthest run, in kilometres (the done side alone: no planned session carries a distance).
    run_km: float | None = None

    def add(self, sport: str, minutes: float, load: float, *, longest: bool = True, km: float | None = None) -> None:
        """One session or recording; ``longest`` false (a commitment's) counts in the minutes and load
        alone, never as a longest or the farthest run."""
        self.minutes += minutes
        self.load += load
        self.sport_minutes[sport] = self.sport_minutes.get(sport, 0.0) + minutes
        self.count[sport] = self.count.get(sport, 0) + 1
        if not longest:
            return
        self.longest[sport] = max(self.longest.get(sport, 0.0), minutes)
        if sport == "run" and km is not None:
            self.run_km = max(self.run_km or 0.0, km)


def block_weeks(today: dt.date, phase: PhaseFormat | None) -> list[str]:
    """The table's ISO weeks, earliest first (the module docstring): ``phase`` is the one holding today."""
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


def _goal_cell(goals: list[GoalFormat]) -> str:
    """The open goals dated in a week, A first, then by day and id: at most :data:`GOALS_SHOWN`, the rest
    counted."""
    if not goals:
        return "-"
    ranked = sorted(goals, key=lambda g: (g.priority, g.on, g.id or ""))
    cell = ", ".join(f"{goal.id} {goal.priority}" for goal in ranked[:GOALS_SHOWN])
    return cell + (f" +{len(ranked) - GOALS_SHOWN}" if len(ranked) > GOALS_SHOWN else "")


def block_rows(
    weeks: Sequence[str], *, today: dt.date, items: Mapping[str, WeekFormat], goals: Iterable[GoalFormat],
    planned: Mapping[str, Tally], done: Mapping[str, Tally], unread: Collection[str] = (),
) -> list[dict[str, str]]:
    """One row per week of ``weeks``: the week item's role and hours, the two sides' figures, and the open
    events dated in the week (``on``), by id and priority. A week absent from ``planned`` (nothing stored)
    or in ``unread`` (a stored session that no longer reads) prints ``-`` on the planned side."""
    this = iso_week_of(today)
    dated: dict[str, list[GoalFormat]] = {}
    for goal in goals:
        if not goal.ongoing:  # only an event lies on a day
            dated.setdefault(iso_week_of(goal.on), []).append(goal)
    rows: list[dict[str, str]] = []
    for iso in weeks:
        when = _when(iso, this)
        item = items.get(iso)
        plan = None if iso in unread else planned.get(iso)
        did = None if when == "ahead" else done.get(iso, Tally())
        hours = item.hours if item is not None else None
        row = {
            "week": iso,
            "role": item.role if item is not None else "-",
            "hours": f"{hours.min:g}-{hours.max:g}" if hours is not None else "-",
            "planned_h": _hours(plan.minutes if plan else None),
            "done_h": _hours(did.minutes if did else None),
            "load_planned": _whole(plan.load if plan else None),
            "load_done": _whole(did.load if did else None),
        }
        for sport in SPORTS:
            row[f"{sport}_min"] = _side(when, did.sport_minutes.get(sport, 0.0) if did else None,
                                        plan.sport_minutes.get(sport, 0.0) if plan else None)
            if sport == "run":
                row["runs"] = _side(when, did.count.get(sport, 0) if did else None,
                                    plan.count.get(sport, 0) if plan else None)
        row["longest_run_min"] = _side(when, did.longest.get("run") if did else None,
                                       plan.longest.get("run") if plan else None)
        row["longest_run_km"] = "-" if did is None or did.run_km is None else f"{did.run_km:.1f}"
        row["longest_ride_min"] = _side(when, did.longest.get("bike") if did else None,
                                        plan.longest.get("bike") if plan else None)
        row["goal"] = _goal_cell(dated.get(iso, []))
        rows.append(row)
    return rows


def legend(today: dt.date) -> str:
    """The line above the table: which side each cell reads, and how each load is had."""
    return (f"sport, runs, longest: done before {iso_week_of(today)}, planned after, done/planned in it, - if no "
            f"plan stored; a run: a recording or session; load_planned on today's thresholds, load_done as stored; "
            f"rehab_min: strength typed rehab/mobility, not in strength_min; longest_run_km done; no longest is a "
            f"commitment")


def unread_line(iso_week: str, count: int) -> str:
    """The line under the table for a week whose stored plan did not read whole (:func:`_stored_weeks`)."""
    what = f"{count} stored session{'' if count == 1 else 's'}" if count else "its stored week"
    return f"{iso_week}: {what} could not be read, so its planned cells read -"


def _unreadable_count(session: Session, iso_week: str) -> int:
    """How many of ``iso_week``'s stored sessions no longer read: content that fails its schema, or a
    ``day`` that names no date in the week."""
    from pydantic import ValidationError
    from sqlalchemy import select

    from traen.db.coach_models import PlanSession
    from traen.plan.session_row import session_of

    monday, sunday = week_span(iso_week)
    unreadable = 0
    for row in session.scalars(select(PlanSession).where(PlanSession.iso_week == iso_week)):
        try:
            planned = PlannedSession.model_validate(session_of(row))
            readable = monday <= session_date(iso_week, planned.day) <= sunday
        except (ValidationError, ValueError):
            readable = False
        unreadable += not readable
    return unreadable


def _stored_weeks(session: Session, weeks: Sequence[str]) -> tuple[dict[str, list[PlannedSession]], dict[str, int]]:
    """Each week's stored sessions by ISO week, and each week that did not load whole with the count of
    its sessions that no longer read (0 when the week failed on another field). The weeks load in one
    read (``loader.load_weeks``); only when that fails is each read alone, so one row never blanks the
    rest."""
    from traen.plan.file_io import PlanLoadError
    from traen.plan.loader import load_weeks

    try:
        return {week.iso_week: list(week.sessions) for week in load_weeks(session, list(weeks))}, {}
    except PlanLoadError:
        pass
    stored: dict[str, list[PlannedSession]] = {}
    unread: dict[str, int] = {}
    for iso in weeks:
        try:
            stored |= {week.iso_week: list(week.sessions) for week in load_weeks(session, [iso])}
        except PlanLoadError:
            unread[iso] = _unreadable_count(session, iso)
    return stored, unread


def _planned(
    session: Session, weeks: Sequence[str], stored: Mapping[str, list[PlannedSession]], *, today: dt.date,
    commitments: list[StandingCommitment],
) -> dict[str, Tally]:
    """Each week's planned side: its stored sessions (``stored``, a rehab one on its own row,
    ``row_sport``) and its commitment occurrences; a week with neither is absent."""
    from traen.analytics.audit.common import row_sport, session_minutes
    from traen.analytics.commitment_view import occurrences_for
    from traen.analytics.forecast.estimator import estimate_session_tss
    from traen.analytics.zones_view import day_inputs

    inputs = day_inputs(session, as_of=today)
    out: dict[str, Tally] = {}
    for iso, sessions in stored.items():
        for planned in sessions:
            load = estimate_session_tss(planned, *inputs.on(session_date(iso, planned.day))).tss
            out.setdefault(iso, Tally()).add(row_sport(planned), session_minutes(planned), load)
    first, last = week_monday(weeks[0]), week_monday(weeks[-1]) + dt.timedelta(days=6)
    for occurrence in occurrences_for(session, start=first, end=last, commitments=commitments):
        out.setdefault(iso_week_of(occurrence.day), Tally()).add(
            occurrence.sport, occurrence.duration_minutes, occurrence.estimated_load or 0.0, longest=False)
    return out


def _kinds(
    session: Session, iso_week: str, activities: list[ActivityResult], *, rehab: bool, matching: bool,
) -> dict[str, str]:
    """The recordings of ``iso_week`` that are rehab or commitment-shaped, by ``ActivityResult`` id: through
    ``executed_sessions.activity_kinds`` in a week that holds a rehab session (``rehab``), else the
    commitment-shaped alone, read only when a commitment has a match rule (``matching``)."""
    from traen.analytics.executed_sessions import activity_kinds
    from traen.analytics.week import resolving_session_links
    from traen.plan.completion import commitment_shaped_activity_ids

    if rehab:
        return dict(activity_kinds(session, iso_week))
    if not matching:
        return {}
    shaped = commitment_shaped_activity_ids(
        session, activities, resolving_session_ids=resolving_session_links(session, activities, week_monday(iso_week)))
    return dict.fromkeys(shaped, "commitment")


def _done(
    session: Session, weeks: Sequence[str], stored: Mapping[str, list[PlannedSession]], *, today: dt.date,
    commitments: list[StandingCommitment],
) -> dict[str, Tally]:
    """Each week's done side, through today: a recording that completed a rehab session on the rehab row,
    a commitment-shaped one never a longest (:func:`_kinds`)."""
    from traen.analytics.activity_history import activities_on_days
    from traen.analytics.audit.common import is_rehab
    from traen.timezone import athlete_day, athlete_zone

    zone = athlete_zone()
    by_week: dict[str, list[ActivityResult]] = {}
    for activity in activities_on_days(session, week_monday(weeks[0]), today):
        by_week.setdefault(iso_week_of(athlete_day(activity.started_at, zone)), []).append(activity)
    matching = any(c.match_rule is not None for c in commitments)
    out: dict[str, Tally] = {}
    for iso, activities in by_week.items():
        rehab = any(is_rehab(s) for s in stored.get(iso, ()))
        kinds = _kinds(session, iso, activities, rehab=rehab, matching=matching)
        tally = out.setdefault(iso, Tally())
        for activity in activities:
            kind = kinds.get(str(activity.id))
            tally.add(REHAB if kind == REHAB else activity.sport_type.value, float(activity.duration_minutes or 0),
                      float(activity.load_score or 0.0), longest=kind != "commitment", km=activity.distance_km)
    return out


def read_block(session: Session, *, today: dt.date) -> tuple[list[dict[str, str]], list[str]]:
    """The table's rows for the athlete the session is scoped to, on their ``today``, and a line for each
    week whose stored plan did not read whole (:func:`unread_line`)."""
    from traen.plan import items_read
    from traen.plan.commitment_read import list_commitments

    weeks = block_weeks(today, items_read.phase_holding(items_read.set_phases(session), today))
    stored, unread = _stored_weeks(session, weeks)
    commitments = list_commitments(session)
    rows = block_rows(
        weeks, today=today, items=items_read.set_weeks(session, weeks), goals=items_read.open_goals(session),
        planned=_planned(session, weeks, stored, today=today, commitments=commitments),
        done=_done(session, weeks, stored, today=today, commitments=commitments), unread=unread,
    )
    return rows, [unread_line(iso, count) for iso, count in unread.items()]


def brief_block(session: Session, *, today: dt.date) -> list[str]:
    """The brief's weeks back and ahead: the legend line, the TSV table, then any week whose stored plan
    did not read whole."""
    rows, unread = read_block(session, today=today)
    return [legend(today), *tsv_table(rows, columns=COLUMNS).splitlines(), *unread]
