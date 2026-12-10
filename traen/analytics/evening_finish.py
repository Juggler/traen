"""The evening before a night: its last session's finish, beside the morning's readings (WORKLOG D237).

In 14,689 wearable users, a harder session went with a higher resting HR and a lower HRV that night whenever it
ended, more when it ended near or after the person's habitual sleep onset; sleep was delayed and shortened by
sessions ending within about 4 h of that onset, the paper's advice being to end 4 h or more before it (Leota 2025,
E-S220). So a reader of a morning's readings is handed the evening's last finish: ``session_context`` names it
beside each morning with that night's habitual onset, the overview's daily table prints each day's ``end``, and
the dose's ``latest`` names it, with the onset, only when it ended less than :data:`LATE_HOURS` before the
athlete's habitual onset. Facts only: the finish and its session, never a word on the night.

- **The evening** before a morning: the activities started from noon of the day before, on the athlete's clock,
  to that night's sleep start (``wellness_view.sleep_windows``, Garmin's own), or to the morning's noon when the
  night has no window. So a session from 00:10 to 01:00 before a 01:20 sleep is that night's evening and never
  the next one's, which starts at noon; one started after the night's sleep start is no evening's.
- **Its last finish**: of the evening's activities with a clock time (``activity_clock.raw_clocks``), the one
  that ended last (``activity_clock.activity_end``, the elapsed time counted): its sport, its timer's minutes, its
  end on the athlete's clock (``+1`` past the evening's day) and the workout type of the session its stored link
  names.
- **Habitual onset** (:func:`habitual_onset`): the median sleep start over the :data:`ONSET_NIGHTS` nights before
  the night, each as wall-clock minutes after its evening's noon, so a median runs across midnight (Leota measured
  timing against each person's habitual onset). The nights of a recorded illness are left out and the reach goes
  back for 28 outside one, as every 28-night reference's does (``wellness_view.reference_days`` on the caller's
  ill days, WORKLOG D221); a role that cannot read the plan store reads no illness, so there every night counts,
  as in its references. From ``LADDER_PROVISIONAL_MIN_N`` nights with a window, the fewest a 28-night reference
  stands on in the wellness view; with fewer there is no habitual onset, and then no finish is called late: no
  clock time stands in for the athlete's own.
- **Late** (:attr:`Evening.late`): the last finish ended less than :data:`LATE_HOURS` before that night's
  habitual onset, or after it: 4 h 00 min before is not late, 3 h 59 min is (Leota's 4 h advice, the sleep
  outcome's line). Wall clock against wall clock: the hour a clock change moves falls after both on any evening
  it could matter.
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.activity_clock import clock_text, clocked_end, raw_clocks
from traen.analytics.wellness_view import (
    ILL_REACH_DAYS,
    LADDER_PROVISIONAL_MIN_N,
    SleepWindow,
    reference_days,
    sleep_windows,
)
from traen.db.models import RawActivity
from traen.timezone import athlete_local, athlete_zone, naive_utc

#: A finish this close to the habitual onset, or after it, is named in the dose's ``latest`` (E-S220).
LATE_HOURS = 4
#: The nights before a night whose sleep starts make its habitual onset: the wellness references' 28.
ONSET_NIGHTS = 28
#: The fewest of them with a sleep window a habitual onset stands on (the module docstring).
ONSET_MIN_NIGHTS = LADDER_PROVISIONAL_MIN_N
_NOON = dt.time(12)


@dataclass(frozen=True, slots=True)
class Finish:
    """An evening's last finish (:func:`evening_before`)."""

    activity_key: str
    #: The evening's day, on the athlete's calendar: its clock's ``+1`` counts from it.
    day: dt.date
    sport: str
    #: The linked session's workout type; None unlinked, or for a session with none.
    workout_type: str | None
    #: Its timer's minutes.
    minutes: int
    #: Its end, naive UTC (``activity_clock.activity_end``).
    ended: dt.datetime

    def clock(self, zone: dt.tzinfo | None = None) -> str:
        """Its end on the athlete's clock, ``HH:MM`` (``+1`` past midnight: ``activity_clock.clock_text``)."""
        return clock_text(self.ended, self.day, zone)


@dataclass(frozen=True, slots=True)
class Evening:
    """The evening before a morning (:func:`evening_before`)."""

    #: Its last finish; None when none of its activities has a clock time.
    finish: Finish | None
    #: The night's habitual onset (:func:`habitual_onset`) on the evening's wall clock, naive; None with fewer than
    #: :data:`ONSET_MIN_NIGHTS` nights.
    habitual_onset: dt.datetime | None
    #: Whether the finish ended less than :data:`LATE_HOURS` before the onset, or after it; False without either.
    late: bool

    def onset_clock(self) -> str | None:
        """The habitual onset as ``HH:MM`` on the athlete's clock; None when none stands."""
        return self.habitual_onset.strftime("%H:%M") if self.habitual_onset is not None else None


def _wall(instant: dt.datetime, zone: dt.tzinfo) -> dt.datetime:
    """A stored instant (naive UTC) as the athlete's wall clock, naive."""
    return athlete_local(instant, zone).replace(tzinfo=None)


def _noon(day: dt.date, zone: dt.tzinfo) -> dt.datetime:
    """``day``'s noon on the athlete's clock, naive UTC."""
    return naive_utc(dt.datetime.combine(day, _NOON, tzinfo=zone))


def _last_finish(session: Session, evening: dt.date, start: dt.datetime, end: dt.datetime) -> Finish | None:
    """The last to end of the activities with a clock time started from ``start`` up to ``end`` (naive UTC)."""
    from traen.analytics.activity_history import activities_between
    from traen.plan.match_source import linked_workout_types

    started = [a for a in activities_between(session, start, end) if naive_utc(a.started_at) < end]
    clocks = raw_clocks(session, [a.raw_activity_id for a in started])
    ends = [(stop, a) for a in started if (stop := clocked_end(a, clocks)) is not None]
    if not ends:
        return None
    ended, last = max(ends, key=lambda pair: (pair[0], pair[1].started_at, str(pair[1].id)))
    key = session.scalar(select(RawActivity.provider_activity_id).where(RawActivity.id == last.raw_activity_id))
    types = linked_workout_types(session, [last.planned_session_id])
    return Finish(activity_key=key or str(last.id), day=evening, sport=last.sport_type.value,
                  workout_type=types.get(last.planned_session_id or ""), minutes=last.duration_minutes, ended=ended)


def habitual_onset(windows: Mapping[dt.date, SleepWindow], morning: dt.date, zone: dt.tzinfo,
                   ill: Collection[dt.date] = frozenset()) -> dt.datetime | None:
    """The habitual sleep onset of the night that ends on ``morning``, as that evening's wall clock (naive): the
    median of the sleep starts of the :data:`ONSET_NIGHTS` nights before it, each as minutes after its evening's
    noon, a night whose morning is in ``ill`` left out and the reach extended for 28 outside them
    (``wellness_view.reference_days``); None with fewer than :data:`ONSET_MIN_NIGHTS` of them in ``windows``
    (keyed by morning)."""
    nights, _ = reference_days(morning - dt.timedelta(days=1), ONSET_NIGHTS, ill)
    offsets = []
    for night in nights:
        window = windows.get(night)
        if window is not None:
            noon = dt.datetime.combine(night - dt.timedelta(days=1), _NOON)
            offsets.append((_wall(window.start, zone) - noon) / dt.timedelta(minutes=1))
    if len(offsets) < ONSET_MIN_NIGHTS:
        return None
    return dt.datetime.combine(morning - dt.timedelta(days=1), _NOON) + dt.timedelta(minutes=statistics.median(offsets))


def evening_before(session: Session, morning: dt.date, *, ill: Collection[dt.date] = frozenset(),
                   zone: dt.tzinfo | None = None) -> Evening:
    """The evening before ``morning`` (the module docstring): its last finish, the night's habitual onset and
    whether the finish ended late. ``ill`` are the days of a recorded illness over the onset's reach
    (``traen.plan.items_read.ill_days``), as the caller hands them to its wellness references; none on a role
    that cannot read them."""
    zone = zone or athlete_zone()
    evening = morning - dt.timedelta(days=1)
    windows = sleep_windows(session, morning - dt.timedelta(days=ILL_REACH_DAYS), morning)
    night = windows.get(morning)
    finish = _last_finish(session, evening, _noon(evening, zone), night.start if night else _noon(morning, zone))
    onset = habitual_onset(windows, morning, zone, ill)
    late = (finish is not None and onset is not None
            and onset - _wall(finish.ended, zone) < dt.timedelta(hours=LATE_HOURS))
    return Evening(finish=finish, habitual_onset=onset, late=late)
