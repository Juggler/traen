"""The measures a goal without a race rests on: how regularly the athlete trained (``weekly_sessions``) and the best
they logged of one exercise (``exercise_best``).

Two of the closed list's printers (``traen.analytics.plan_measures`` says what a printer is, and dispatches them).
Neither says whether a goal is reached or on track: they print what is on record, what is not, and from when, and
the coach judges. What a value says since the goal began is read off it by ``traen.plan.goal_progress``, so a value
holds each week and each day it was read from.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.orm import Session

from traen.analytics.weight_measures import MeasureValue
from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType
from traen.plan.dates import iso_week_of, monday_of, session_date
from traen.plan.goal_progress import exercise_name, set_rank
from traen.schemas.plan_items import ExerciseBestMeasure, WeeklySessionsMeasure
from traen.schemas.strength import PERFORMED, performed_set_count
from traen.timezone import athlete_day, athlete_today, athlete_zone, utc_bounds_for_local_days

_CFG = ConfigDict(extra="forbid", frozen=True)
_WEEK = dt.timedelta(days=7)

# ── sessions a week ──────────────────────────────────────────────────────────

#: Whether a week held its number (``kept``), did not (``short``), or would have if the planned sessions nobody
#: traced were done (``unknown``): a session with no recording and no word is neither done nor missed (E-S327).
WeekReads = Literal["kept", "short", "unknown"]
WEEKLY_SESSIONS_LABEL = (
    "days with a recorded or logged session, and the sessions; a multisport file is one session; commutes and other "
    "commitments, and rehab, mobility and breathwork where the plan or the watch names them so, are counted apart"
)
#: The watch's own names for a recording that is no training session here, planned or not (E-S326).
_APART_TYPE_KEYS = ("mobility", "breathwork")


class SessionWeek(BaseModel):
    """One ISO week's count. ``planned`` is how many such sessions its stored plan held, None with no stored plan.
    ``untraced`` are planned ones with no activity; a review that names one as a deviation says it went otherwise, not
    that nothing was done, so it stays here. ``not_done`` are ones whose every set was logged as skipped."""

    model_config = _CFG

    iso_week: str
    reads: WeekReads | None = None
    days: int = 0
    sessions: int = 0
    minutes: int = 0
    planned: int | None = None
    untraced: int = 0
    not_done: int = 0
    ill_days: int = 0
    commitments: int = 0
    rehab: int = 0


class WeeklySessionsValue(MeasureValue):
    measure: Literal["weekly_sessions"] = "weekly_sessions"
    label: str = WEEKLY_SESSIONS_LABEL
    sport: str
    per: str
    at_least: int
    #: The whole weeks before this one, oldest first, from the first Monday on or after the athlete's first activity.
    whole: list[SessionWeek] = []
    #: This week through ``through``; it reads ``kept`` once it is, and nothing before that.
    running: SessionWeek | None = None
    through: dt.date
    #: False when this connection may not read the plan store: no illness was looked at.
    store_read: bool = True


class _Counted(NamedTuple):
    day: dt.date
    minutes: int


class _Week:
    """What one week holds, gathered before it is read."""

    def __init__(self) -> None:
        self.done: dict[str, _Counted] = {}
        self.commitments = self.rehab = self.ill = self.not_done = 0
        self.planned: int | None = None
        self.untraced: list[dt.date] = []


def _sessions_of(session: Session, activities: Sequence[ActivityResult]) -> dict[uuid.UUID, str]:
    """The session each activity belongs to: itself, but the legs of one multisport file are one session. The file's
    own row is left out where its legs are stored too, since they hold its minutes."""
    files = [a for a in activities if "multisport_fit" in (a.anomalies or [])]
    rows = {raw: (key, parent) for raw, key, parent in session.execute(
        select(RawActivity.id, RawActivity.provider_activity_id, RawActivity.raw_data["parentId"].as_string())
        .where(RawActivity.id.in_([a.raw_activity_id for a in files])))} if files else {}
    with_legs = {parent for _, parent in rows.values() if parent}
    out: dict[uuid.UUID, str] = {}
    for a in activities:
        key, parent = rows.get(a.raw_activity_id, (None, None))
        if parent is None and key in with_legs:
            continue
        out[a.id] = parent or str(a.id)
    return out


def _apart_ids(session: Session, activities: Sequence[ActivityResult]) -> set[uuid.UUID]:
    """The recordings the watch itself names mobility or breathwork."""
    raw_ids = [a.raw_activity_id for a in activities if a.sport_type == SportType.OTHER]
    if not raw_ids:
        return set()
    found = set(session.scalars(select(RawActivity.id).where(
        RawActivity.id.in_(raw_ids),
        RawActivity.raw_data["activityType"]["typeKey"].as_string().in_(_APART_TYPE_KEYS))))
    return {a.id for a in activities if a.raw_activity_id in found}


def _commitment_ids(session: Session, activities: Sequence[ActivityResult], zone) -> set[str]:
    """The commitment-shaped activities, by the week reader's attribution, one ISO week at a time."""
    from traen.analytics.week import resolving_session_links
    from traen.plan.commitment_read import list_commitments
    from traen.plan.completion import commitment_shaped_activity_ids

    if not any(c.match_rule is not None for c in list_commitments(session)):
        return set()
    by_week: dict[dt.date, list[ActivityResult]] = defaultdict(list)
    for a in activities:
        by_week[monday_of(athlete_day(a.started_at, zone))].append(a)
    return {found for monday, rows in by_week.items() for found in commitment_shaped_activity_ids(
        session, rows, resolving_session_ids=resolving_session_links(session, rows, monday))}


def _reads(week: _Week, ref: WeeklySessionsMeasure) -> WeekReads:
    days = {counted.day for counted in week.done.values()}
    held, could = (len(days), len(days | set(week.untraced))) if ref.per == "day" else (
        len(week.done), len(week.done) + len(week.untraced))
    if held >= ref.at_least:
        return "kept"
    return "unknown" if could >= ref.at_least else "short"


def _view(iso_week: str, week: _Week, reads: WeekReads | None) -> SessionWeek:
    return SessionWeek(
        iso_week=iso_week, reads=reads, days=len({counted.day for counted in week.done.values()}),
        sessions=len(week.done), minutes=sum(counted.minutes for counted in week.done.values()),
        planned=week.planned, untraced=len(week.untraced), not_done=week.not_done, ill_days=week.ill,
        commitments=week.commitments, rehab=week.rehab,
    )


def print_weekly_sessions(session: Session, ref: WeeklySessionsMeasure, *, on: dt.date) -> WeeklySessionsValue:
    """How many days (``per: session``: sessions) of ``sport`` each of the last ``weeks`` whole ISO weeks held,
    against ``at_least``, and this week so far apart from them (E-S326). A week reads ``kept``, ``short`` or
    ``unknown`` (:data:`WeekReads`); its recorded ill days and the sessions its plan held stand beside it, since
    neither is a lapse. A commitment, a rehab, mobility or breathwork session and a strength log with every set
    skipped are no session here. No streak, no share of weeks and no trend (E-S325)."""
    from traen.analytics.activity_history import activities_on_days, hydrate_activity_columns
    from traen.analytics.audit.common import is_rehab
    from traen.plan.completion import completions_between
    from traen.plan.items_read import illness_window
    from traen.plan.loader import readable_weeks

    zone = athlete_zone()
    empty = WeeklySessionsValue(available=False, sport=ref.sport, per=ref.per, at_least=ref.at_least, through=on)
    first_at = session.execute(select(func.min(ActivityResult.started_at))).scalar_one_or_none()
    if first_at is None or athlete_day(first_at, zone) > on:
        return empty.model_copy(update={"missing": "no recorded activity yet"})
    this_monday = monday_of(on)
    # A week the athlete's record begins inside is not a whole one.
    first_monday = monday_of(athlete_day(first_at, zone) + dt.timedelta(days=6))
    start = min(this_monday, max(this_monday - ref.weeks * _WEEK, first_monday))
    weeks = {iso_week_of(start + i * _WEEK): _Week() for i in range((this_monday - start).days // 7 + 1)}

    planned = {s.id: (week.iso_week, s) for week in readable_weeks(session, weeks) for s in week.sessions if s.id}
    for iso_week in {iso_week for iso_week, _ in planned.values()}:
        weeks[iso_week].planned = 0
    # Through the week's last day: a session planned for Friday may be done on Tuesday.
    completed = completions_between(session, start, this_monday + dt.timedelta(days=6))

    activities = activities_on_days(session, start, on)
    hydrate_activity_columns(session, activities, ActivityResult.anomalies)
    strength = [a for a in activities if a.sport_type == SportType.STRENGTH]
    hydrate_activity_columns(session, strength, ActivityResult.strength_sets)
    skipped = {a.id for a in strength if a.strength_sets and not performed_set_count(a.strength_sets)}
    rehab = _apart_ids(session, activities) | {
        c.activity.id for sid, c in completed.items() if sid in planned and is_rehab(planned[sid][1])}
    commitments = _commitment_ids(session, activities, zone)
    belongs = _sessions_of(session, activities)
    for a in activities:
        if a.id in skipped or a.id not in belongs or (ref.sport != "all" and a.sport_type.value != ref.sport):
            continue
        day = athlete_day(a.started_at, zone)
        week, name = weeks[iso_week_of(day)], belongs[a.id]
        if a.id in rehab:
            week.rehab += 1
        elif str(a.id) in commitments:
            week.commitments += 1
        else:
            leg = week.done.get(name)
            minutes = int(a.duration_minutes or 0)
            week.done[name] = _Counted(leg.day, leg.minutes + minutes) if leg else _Counted(day, minutes)

    illness = illness_window(session, start, on, today=athlete_today())
    for day in illness.days if illness is not None else ():
        weeks[iso_week_of(day)].ill += 1
    for sid, (iso_week, s) in planned.items():
        if is_rehab(s) or (ref.sport != "all" and s.sport != ref.sport):
            continue
        week, day = weeks[iso_week], session_date(iso_week, s.day)
        week.planned = (week.planned or 0) + 1
        completion = completed.get(sid)
        if completion is not None and completion.activity.id not in skipped:
            continue
        if completion is not None:
            week.not_done += 1
        elif day < on:
            week.untraced.append(day)

    views = [_view(iso_week, week, _reads(week, ref)) for iso_week, week in weeks.items()]
    running = views.pop()
    return WeeklySessionsValue(
        available=True, sport=ref.sport, per=ref.per, at_least=ref.at_least, through=on, whole=views,
        running=running if running.reads == "kept" else running.model_copy(update={"reads": None}),
        store_read=illness is not None,
    )


# ── the best logged of one exercise ──────────────────────────────────────────

#: How a set was done, each ranked by its own rule and never against another
#: (``traen.plan.goal_progress.set_rank``): reps at body weight; the load added to it; an outside weight; the help
#: taken off; a hold at body weight, with a load, or with help.
SetForm = Literal["body_weight", "added", "external", "assisted", "hold", "hold_loaded", "hold_assisted"]
EXERCISE_BEST_LABEL = "the best logged in training, not a maximal test"


class LoggedBest(BaseModel):
    """One day's best set of one form. ``reps_left`` is the athlete's own word, never added to ``reps``; ``ticked``
    marks a set logged as done to plan, its numbers the plan's."""

    model_config = _CFG

    form: SetForm
    side: Literal["bilateral", "each_side", "alternating"]
    reps: int | None = None
    seconds: float | None = None
    load: float | None = None
    unit: str | None = None
    reps_left: float | None = None
    ticked: bool = False


class ExerciseSession(BaseModel):
    model_config = _CFG

    day: dt.date
    bests: list[LoggedBest] = []


class OneRepMax(BaseModel):
    model_config = _CFG

    estimate: float
    low: float
    high: float
    unit: str


class ExerciseBestValue(MeasureValue):
    measure: Literal["exercise_best"] = "exercise_best"
    label: str = EXERCISE_BEST_LABEL
    exercise: str
    #: Its latest logged name.
    title: str | None = None
    starts_on: dt.date
    ends_on: dt.date
    #: Each day it was logged in the window, oldest first.
    sessions: list[ExerciseSession] = []
    #: The last day it was logged at all, inside a year.
    last_day: dt.date | None = None
    #: Strength sessions in the window with no set log: what was lifted in them is not known.
    without_log: int = 0
    one_rep_max: OneRepMax | None = None


def _best_of(logged) -> LoggedBest | None:
    """One performed set as a :class:`LoggedBest`; None for a set with no rep, or whose reps or load nobody stated.
    A load of 0 is a load: no help on an assisted set, which stays apart from one logged at body weight."""
    done = logged.done
    left = None
    if done.actual_effort is not None and done.mode == "reps":
        left = done.actual_effort.value if done.actual_effort.mode == "rir" else 10 - done.actual_effort.value
    semantics, load = done.load_semantics, done.actual_load
    if semantics == "bodyweight" or (semantics == "added_to_bodyweight" and load == 0):
        semantics, load = "bodyweight", None
    # Weight added to the body and help taken off it are logged in kg (``web/src/lib/strength.js``).
    unit = done.load_unit if done.load_unit in ("kg", "lb") else "kg"
    shown = {"side": done.side, "reps_left": left, "ticked": done.status == "as_prescribed",
             "load": load, "unit": unit if load is not None else None}
    if done.mode == "time":
        if not done.actual_seconds:
            return None
        form: SetForm = {"assistance": "hold_assisted", "bodyweight": "hold"}.get(semantics, "hold_loaded")
        return LoggedBest(form=form, seconds=done.actual_seconds, **shown)
    if not done.actual_reps or (load is None and semantics in ("added_to_bodyweight", "external")):
        return None
    form = {"assistance": "assisted", "bodyweight": "body_weight", "added_to_bodyweight": "added"}.get(
        semantics, "external")
    return LoggedBest(form=form, reps=done.actual_reps, **shown)


def _day_bests(sets: Iterable) -> list[LoggedBest]:
    best: dict[tuple[str, str], LoggedBest] = {}
    for logged in sets:
        found = _best_of(logged) if logged.done.status in PERFORMED else None
        if found is None:
            continue
        kept = best.get(key := (found.form, found.side))
        if kept is None or set_rank(found.model_dump()) > set_rank(kept.model_dump()):
            best[key] = found
    return [best[key] for key in sorted(best)]


def _named(histories: Sequence, exercise: str) -> list:
    """The histories ``exercise`` names, by stable id or by name, and any other logged under one of their names (an
    exercise logged with and without its id is two)."""
    wanted = exercise_name(exercise)
    found = [h for h in histories if not h.kind.warm_up and wanted in (
        exercise_name(h.key), exercise_name(h.key.partition(":")[2]), exercise_name(h.title))]
    titles = {exercise_name(h.title) for h in found}
    return [h for h in histories if not h.kind.warm_up and (h in found or exercise_name(h.title) in titles)]


def _without_log(session: Session, start: dt.date, on: dt.date) -> int:
    lo, hi = utc_bounds_for_local_days(start, on)
    # An empty log is stored as [] and says as little as none.
    return session.execute(select(func.count()).select_from(ActivityResult).where(
        ActivityResult.sport_type == SportType.STRENGTH, ActivityResult.started_at >= lo,
        ActivityResult.started_at <= hi,
        or_(ActivityResult.strength_sets.is_(None), cast(ActivityResult.strength_sets, Text) == "[]"))).scalar_one()


def print_exercise_best(session: Session, ref: ExerciseBestMeasure, *, on: dt.date) -> ExerciseBestValue:
    """The best logged sets of ``exercise`` on each day of the 84 to ``on``: at body weight the most reps, with added
    or outside weight the heaviest, with help the least, a hold in the same three ways by its seconds; one side apart
    from both (E-S321). Reps left are printed as the athlete said them and never counted as done. Beside them the
    days it was logged, the last one, the strength sessions with no set log, and traen's one rep max estimate where
    the lift has one (E-S304). Not a maximal test, and no verdict: what a change must exceed to be real is the
    coach's to weigh (E-S321, E-S322)."""
    from traen.analytics.plan_measures import BEST_EFFORT_DAYS
    from traen.analytics.strength_history import exercise_histories, strength_logs, strength_maxes
    from traen.analytics.strength_max import LAPSES_DAYS

    start = on - dt.timedelta(days=BEST_EFFORT_DAYS - 1)
    logs = [log for log in strength_logs(session, as_of=on, lookback_days=LAPSES_DAYS) if log.day <= on]
    histories = _named(exercise_histories(logs, [m for m in strength_maxes(session) if m.lifted_on <= on]),
                       ref.exercise)
    value = ExerciseBestValue(
        available=False, exercise=ref.exercise, starts_on=start, ends_on=on,
        without_log=_without_log(session, start, on),
    )
    if not histories:
        return value.model_copy(update={
            "missing": "never logged under this id or name in the last year (the table strength_exercises of "
                       "query_training_data lists both)"})
    by_day: dict[dt.date, list] = defaultdict(list)
    for history in histories:
        for day in history.days:
            by_day[day.log.day] += day.sets
    last = max(by_day)
    sessions = [ExerciseSession(day=day, bests=_day_bests(by_day[day])) for day in sorted(by_day) if day >= start]
    estimate = next(((found, h.unit) for h in histories if h.unit and (found := h.estimate(on)) is not None), None)
    return value.model_copy(update={
        "available": bool(sessions), "title": histories[0].title, "sessions": sessions, "last_day": last,
        "missing": None if sessions else f"not logged in the {BEST_EFFORT_DAYS} days, last on {last.isoformat()}",
        "one_rep_max": None if estimate is None else OneRepMax(
            estimate=round(estimate[0].one, 1), low=round(estimate[0].one_low, 1),
            high=round(estimate[0].one_high, 1), unit=estimate[1]),
    })
