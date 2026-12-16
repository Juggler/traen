"""Per-sport executed-history baselines for the plan audit.

Pure aggregation over ActivityResult-shaped rows (only sport_type, started_at,
duration_minutes/load_score and a run's distance_km are touched, so tests can duck-type). The
caller passes end_date = the day before the audited week's Monday — history
never includes the week being audited.

**A projected baseline** (E-S137, WORKLOG D175): when ``end_date`` is on or after the
athlete's ``today`` (the audited week starts after today), the windows reach days that have
not happened. Those days hold no activity, and counting them as zero shrank the 28-day
average and the 30-day longest run of every week ahead. So days up to and including
``today`` read the executed activities, and the plan (:class:`PlannedExposure`: the
authored sessions from ``today`` on that no activity has matched yet, and the standing
commitments' occurrences after it) counts as if done as written. A planned day before
``today`` that was not done never counts. The 30-day longest run takes authored planned
runs only, never a commitment's occurrence; ``planned_days`` says how many of the 28 days
are planned. The 52-week series stays on completed executed ISO weeks before ``today``'s
week.

**The 30-day longest by distance** (:class:`DistanceReference`, E-S07's construct, E-S210), for a
run alone (the construct is studied for running only, E-S92): the farthest recorded run of the
window (:func:`recorded_km`: its distance as stored, a device's to 10 m, never rounded further before
a comparison), dated; on a projected baseline an authored planned run's estimated distance
(``forecast.distance.estimate_distance``, on :class:`PlannedExposure`) when farther, with the
executed one beside it. The window's sessions it could not read are counted, each side apart: a
recording with no distance (``without_distance``), a planned run with no estimate (``without_estimate``).

**The previous week** (:func:`previous_week`) is the seven days ending ``end_date``, every sport,
read by the same split: executed through ``today``, the plan after it, so a week before today is
``done`` (an unplanned week the athlete trained in included), one straddling today ``done+planned``
and one wholly after it ``planned``. The session write's answer reads it (``traen.coach.dose``).

Every activity is keyed on the athlete's day (``athlete_day``), as the audited weeks
are: on its UTC date a run in the audited Monday's first local hours counted as history
before the week, and west of UTC a Sunday-evening run moved into the next week (BH-28).
"""

from __future__ import annotations

import datetime as dt
from typing import Collection, Literal, NamedTuple, Sequence

from pydantic import BaseModel, ConfigDict, Field

from traen.analytics.audit.common import REHAB
from traen.db.models import ActivityResult
from traen.plan.dates import monday_of
from traen.timezone import athlete_day, athlete_zone

_CFG = ConfigDict(extra="forbid")

_28D_DAYS = 28
_30D_DAYS = 30
_SERIES_WEEKS = 52


#: The sports whose 30-day longest is read by distance too.
DISTANCE_SPORTS = ("run",)


class DistanceReference(BaseModel):
    """A run's 30-day longest by distance (the module docstring): its km and day, whether it is a
    planned run's estimate (``planned``, on a projected baseline), the executed longest through today
    beside it, and the window's sessions with no distance to read: recordings (``without_distance``) and
    planned runs (``without_estimate``)."""

    model_config = _CFG
    km: float | None = None
    day: dt.date | None = None
    planned: bool = False
    done_km: float | None = None
    done_day: dt.date | None = None
    without_distance: int = 0
    without_estimate: int = 0


class SportBaselines(BaseModel):
    """Executed-history comparators for one sport, as of an end date."""

    model_config = _CFG
    sport: str
    weekly_avg_minutes_28d: float
    weekly_avg_load_28d: float
    longest_minutes_30d: float | None = None
    #: The last executed session of the sport on or before the end date (``today`` on a projected baseline), at
    #: any age within the history read, and its minutes; of sessions on one day the longest; one of 0 minutes
    #: never. The spike check's info names it when the 30 days hold none (``ramp._no_reference``, WORKLOG D243).
    last_day: dt.date | None = None
    last_minutes: float | None = None
    #: The day of the longest EXECUTED session in the 30-day window (through ``today`` when the
    #: baseline is projected); of equal ones the oldest.
    longest_executed_day_30d: dt.date | None = None
    # ISO Mon-Sun weekly minute totals for the 52 weeks before the audited
    # week, oldest -> newest; leading pre-history zero weeks trimmed.
    weekly_minutes_52w: list[float] = Field(default_factory=list)
    #: Projected only (None on executed history alone): how many of the 28 days are planned
    #: rather than executed, and the longest authored planned run in the 30-day window, with
    #: its day — the run the spike reference depends on being done.
    planned_days: int | None = None
    longest_executed_minutes_30d: float | None = None
    longest_planned_minutes_30d: float | None = None
    longest_planned_day_30d: dt.date | None = None
    #: The 30-day longest by distance (:class:`DistanceReference`).
    distance_30d: DistanceReference = Field(default_factory=DistanceReference)


class PlannedExposure(BaseModel):
    """One planned exposure a projected baseline counts: an authored session (``authored``)
    or a standing commitment's occurrence, with its minutes and its estimated load, and an authored
    run's estimated distance in km, unrounded (None without one; ``forecast.distance.estimate_distance``)."""

    model_config = _CFG
    day: dt.date
    sport: str
    minutes: float
    load: float
    authored: bool
    km: float | None = None


def recorded_km(activity: ActivityResult) -> float | None:
    """A recording's distance as stored, or None for none (a strength session, a treadmill with no
    footpod, a self-report without one)."""
    return float(activity.distance_km) if activity.distance_km else None


def _farther(
    reference: DistanceReference, km: float | None, on: dt.date, *, planned: bool = False
) -> DistanceReference:
    """``reference`` with one more session of the window: farther, it is the new longest (of equal ones
    the oldest); with no distance it is counted on its side (a recording's, or a planned run's estimate)."""
    if km is None:
        side = "without_estimate" if planned else "without_distance"
        return reference.model_copy(update={side: getattr(reference, side) + 1})
    if reference.km is None or km > reference.km or (km == reference.km and reference.day is not None
                                                     and on < reference.day):
        return reference.model_copy(update={"km": km, "day": on, "planned": planned})
    return reference


def compute_baselines(
    activities: Sequence[ActivityResult],
    *,
    end_date: dt.date,
    sports: Sequence[str],
    zone: dt.tzinfo | None = None,
    today: dt.date | None = None,
    planned: Sequence[PlannedExposure] = (),
) -> dict[str, SportBaselines]:
    """Aggregate history per sport over windows of the athlete's days ending at end_date
    (inclusive). ``zone`` defaults to the athlete's (``athlete_zone``).

    With ``today`` on or before ``end_date`` the baseline is projected (the module's
    docstring): ``planned`` holds the exposures to count, already limited to the days from
    ``today`` on and to the sessions no activity has matched. Otherwise ``planned`` is
    ignored and the result is the executed history alone."""
    zone = zone or athlete_zone()
    if today is not None and today <= end_date:
        return _projected(activities, end_date=end_date, sports=sports, zone=zone, today=today, planned=planned)
    # The audited week starts the day after end_date; the series is the 52 ISO weeks before it.
    series_end = monday_of(end_date + dt.timedelta(days=1))
    out: dict[str, SportBaselines] = {}
    for sport in sports:
        done = _executed(activities, sport, end_date=end_date, through=end_date, zone=zone)
        out[sport] = SportBaselines(
            sport=sport,
            weekly_avg_minutes_28d=round(done.minutes_28d / (_28D_DAYS / 7), 1),
            weekly_avg_load_28d=round(done.load_28d / (_28D_DAYS / 7), 1),
            longest_minutes_30d=done.longest_30d,
            last_day=done.last[0] if done.last else None,
            last_minutes=done.last[1] if done.last else None,
            longest_executed_day_30d=done.longest_day,
            weekly_minutes_52w=_weekly_series(activities, sport, before=series_end, zone=zone),
            distance_30d=done.distance,
        )
    return out


class _Executed(NamedTuple):
    """One sport's executed activities in the windows ending ``end_date``, read through ``through``
    (:func:`_executed`)."""

    minutes_28d: float
    load_28d: float
    longest_30d: float | None
    longest_day: dt.date | None
    #: The last session of more than 0 minutes, at any age, and its minutes.
    last: tuple[dt.date, float] | None
    distance: DistanceReference


def _executed(
    activities: Sequence[ActivityResult], sport: str, *, end_date: dt.date, through: dt.date, zone: dt.tzinfo,
) -> _Executed:
    """``sport``'s activities on or before ``through`` (``end_date``, or today on a projected baseline):
    the 28-day minutes and load and the 30-day longest of the windows ending ``end_date``, by minutes
    and, for a :data:`DISTANCE_SPORTS` sport, by distance (its ``done_*`` the same)."""
    start_28d = end_date - dt.timedelta(days=_28D_DAYS - 1)
    start_30d = end_date - dt.timedelta(days=_30D_DAYS - 1)
    minutes_28d = load_28d = 0.0
    longest_30d: float | None = None
    longest_day: dt.date | None = None
    last: tuple[dt.date, float] | None = None
    distance = DistanceReference()
    for a in activities:
        if a.sport_type.value != sport:
            continue
        d = athlete_day(a.started_at, zone)
        if d > through:
            continue
        minutes = float(a.duration_minutes or 0)
        if start_28d <= d:
            minutes_28d += minutes
            load_28d += float(a.load_score or 0.0)
        if start_30d <= d:
            longest_30d, longest_day = _longer(longest_30d, longest_day, minutes, d)
            if sport in DISTANCE_SPORTS:
                distance = _farther(distance, recorded_km(a), d)
        if minutes > 0:
            last = max(last or (d, minutes), (d, minutes))
    distance = distance.model_copy(update={"done_km": distance.km, "done_day": distance.day})
    return _Executed(minutes_28d, load_28d, longest_30d, longest_day, last, distance)


def _weekly_series(
    activities: Sequence[ActivityResult], sport: str, *, before: dt.date, zone: dt.tzinfo
) -> list[float]:
    """``sport``'s ISO Mon-Sun minute totals of the 52 whole weeks before the Monday ``before``,
    oldest first."""
    series_start = before - dt.timedelta(weeks=_SERIES_WEEKS)
    series = [0.0] * _SERIES_WEEKS
    for a in activities:
        if a.sport_type.value == sport and series_start <= (d := athlete_day(a.started_at, zone)) < before:
            series[(d - series_start).days // 7] += float(a.duration_minutes or 0)
    # Trim weeks before the first recorded activity — they are pre-history, not zero-training weeks.
    while series and series[0] == 0.0:
        series = series[1:]
    return series


def _longer(
    longest: float | None, day: dt.date | None, minutes: float, on: dt.date
) -> tuple[float | None, dt.date | None]:
    """The longer of the longest so far and one session of ``minutes`` on ``on``; of equal ones
    the oldest, whatever order the rows come in."""
    if longest is None or minutes > longest or (minutes == longest and day is not None and on < day):
        return minutes, on
    return longest, day


def _counted(
    activities: Sequence[ActivityResult], planned: Sequence[PlannedExposure], *, today: dt.date,
    end_date: dt.date, zone: dt.tzinfo, rehab_ids: Collection[str] = frozenset(),
) -> list[PlannedExposure]:
    """The planned exposures a projected window ending ``end_date`` counts: those from ``today`` to
    ``end_date``, a session planned today only while no activity of its row is on record today
    (once one is, today is the executed side's, whatever the matcher made of it)."""
    ran_today = {_row(a, rehab_ids) for a in activities if athlete_day(a.started_at, zone) == today}
    return [
        p for p in planned
        if today <= p.day <= end_date and not (p.day == today and p.sport in ran_today)
    ]


def _projected(
    activities: Sequence[ActivityResult],
    *,
    end_date: dt.date,
    sports: Sequence[str],
    zone: dt.tzinfo,
    today: dt.date,
    planned: Sequence[PlannedExposure],
) -> dict[str, SportBaselines]:
    """The projected baseline: executed through ``today``, ``planned`` after it (:func:`_counted`).
    The last session (``last_day``) is the executed one on or before today, so the spike check's info
    names what the athlete has done."""
    start_28d = end_date - dt.timedelta(days=_28D_DAYS - 1)
    start_30d = end_date - dt.timedelta(days=_30D_DAYS - 1)
    counted = _counted(activities, planned, today=today, end_date=end_date, zone=zone)
    # Every window day after today is planned, a planned rest day too; today is, per sport,
    # when a session of that sport on it is still to be done.
    days_after = (end_date - max(today, start_28d - dt.timedelta(days=1))).days

    out: dict[str, SportBaselines] = {}
    for sport in sports:
        done = _executed(activities, sport, end_date=end_date, through=today, zone=zone)
        minutes_28d, load_28d, longest_30d, distance = done.minutes_28d, done.load_28d, done.longest_30d, done.distance
        longest_planned: PlannedExposure | None = None
        for p in sorted(counted, key=lambda p: p.day):
            if p.sport != sport:
                continue
            if start_28d <= p.day:
                minutes_28d += p.minutes
                load_28d += p.load
            if p.authored and start_30d <= p.day and (longest_planned is None or p.minutes > longest_planned.minutes):
                longest_planned = p
            if sport in DISTANCE_SPORTS and p.authored and start_30d <= p.day and p.minutes > 0:
                distance = _farther(distance, p.km, p.day, planned=True)
        if longest_planned is not None and longest_planned.minutes > 0:
            longest_30d = max(longest_30d or 0.0, longest_planned.minutes)
        else:
            longest_planned = None
        out[sport] = SportBaselines(
            sport=sport,
            weekly_avg_minutes_28d=round(minutes_28d / (_28D_DAYS / 7), 1),
            weekly_avg_load_28d=round(load_28d / (_28D_DAYS / 7), 1),
            longest_minutes_30d=longest_30d,
            last_day=done.last[0] if done.last else None,
            last_minutes=done.last[1] if done.last else None,
            longest_executed_day_30d=done.longest_day,
            # The 52-week rank reads completed executed weeks only: those before today's ISO week.
            weekly_minutes_52w=_weekly_series(activities, sport, before=monday_of(today), zone=zone),
            planned_days=days_after + (
                1 if start_28d <= today and any(p.day == today and p.sport == sport for p in counted) else 0
            ),
            longest_executed_minutes_30d=done.longest_30d,
            longest_planned_minutes_30d=longest_planned.minutes if longest_planned else None,
            longest_planned_day_30d=longest_planned.day if longest_planned else None,
            distance_30d=distance,
        )
    return out


#: How a previous week's minutes were read (:func:`previous_week`): executed only, executed through
#: today with the plan after it, or the plan only.
PreviousWeekBasis = Literal["done", "done+planned", "planned"]


class PreviousWeek(BaseModel):
    """The seven days ending an audited week's Sunday before, per sport, and how they were read."""

    model_config = _CFG
    basis: PreviousWeekBasis
    #: Minutes per sport: every recorded and self-reported activity of the days through ``today``,
    #: and the planned exposures after it (:func:`_counted`).
    minutes: dict[str, float] = Field(default_factory=dict)


def _row(activity: ActivityResult, rehab_ids: Collection[str]) -> str:
    """The row a recorded activity counts on: its sport, or ``rehab`` when it completed a rehab session
    (its id in ``rehab_ids``; ``common.REHAB_TYPES``)."""
    return REHAB if rehab_ids and str(activity.id) in rehab_ids else activity.sport_type.value


def previous_week(
    activities: Sequence[ActivityResult],
    *,
    end_date: dt.date,
    today: dt.date,
    planned: Sequence[PlannedExposure] = (),
    zone: dt.tzinfo | None = None,
    rehab_ids: Collection[str] = frozenset(),
) -> PreviousWeek:
    """The week ending ``end_date`` (a Sunday), every sport, by the projected baseline's split (the
    module's docstring): its days through ``today`` executed, the rest the plan. ``planned`` is
    :func:`compute_baselines`' (ignored when the week is before today). An activity whose id is in
    ``rehab_ids`` counts on the ``rehab`` row, as a planned rehab session does (``common.row_sport``)."""
    zone = zone or athlete_zone()
    start = end_date - dt.timedelta(days=6)
    through = min(end_date, today)
    minutes: dict[str, float] = {}
    for a in activities:
        if start <= athlete_day(a.started_at, zone) <= through:
            row = _row(a, rehab_ids)
            minutes[row] = minutes.get(row, 0.0) + float(a.duration_minutes or 0)
    if today <= end_date:
        for p in _counted(activities, planned, today=today, end_date=end_date, zone=zone, rehab_ids=rehab_ids):
            if start <= p.day:
                minutes[p.sport] = minutes.get(p.sport, 0.0) + p.minutes
    basis: PreviousWeekBasis = "done" if end_date < today else "planned" if today < start else "done+planned"
    return PreviousWeek(basis=basis, minutes={sport: round(m, 1) for sport, m in sorted(minutes.items())})


#: The longest-session window: 30 days counting the day it ends on (E-S07, sourced for running only;
#: E-S92).
LONGEST_SESSION_DAYS = _30D_DAYS


class LongestOne(BaseModel):
    """One session, by its analytics id (a reader resolves its durable key), its day, distance and
    minutes."""

    model_config = _CFG
    activity_id: str
    day: dt.date
    distance_km: float | None = None
    minutes: int


class LongestSession(BaseModel):
    """A sport's longest session over a window, twice: by distance and by duration."""

    model_config = _CFG
    by_distance: LongestOne | None = None
    by_duration: LongestOne | None = None


def longest_session_30d(
    activities: Sequence[ActivityResult],
    *,
    end_date: dt.date,
    sport: str,
    zone: dt.tzinfo | None = None,
) -> LongestSession:
    """The longest ``sport`` session over the 30 athlete days ending on ``end_date`` (inclusive): by
    distance and by duration, each with its day. Unlike :func:`compute_baselines`' minutes, this keeps
    the distance and the day, and leaves nothing out (flagged and self-reported sessions count): it is
    the plan store's ``longest_session`` printer's read. Of equal sessions the oldest wins."""
    zone = zone or athlete_zone()
    start = end_date - dt.timedelta(days=LONGEST_SESSION_DAYS - 1)
    by_distance: LongestOne | None = None
    by_duration: LongestOne | None = None
    for a in sorted(activities, key=lambda a: a.started_at):
        if a.sport_type.value != sport:
            continue
        d = athlete_day(a.started_at, zone)
        if not start <= d <= end_date:
            continue
        one = LongestOne(
            activity_id=str(a.id), day=d, distance_km=recorded_km(a), minutes=int(a.duration_minutes or 0)
        )
        if one.distance_km is not None and (by_distance is None or one.distance_km > by_distance.distance_km):
            by_distance = one
        if by_duration is None or one.minutes > by_duration.minutes:
            by_duration = one
    return LongestSession(by_distance=by_distance, by_duration=by_duration)
