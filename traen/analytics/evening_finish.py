"""The evening before a night: its last session's finish, beside the morning's readings (WORKLOG D237).

In 14,689 wearable users, sessions ending close to a person's habitual sleep onset went with a higher resting
HR and a lower HRV that night, more after a harder session, and sessions ending 4 h or more before it went with
no change in sleep (Leota 2025, E-S220). So a reader of a morning's readings is handed the evening's last
finish: ``session_context`` names it beside each morning, the overview's daily table prints each day's ``end``,
and the dose's ``latest`` names it only when it ended less than :data:`LATE_HOURS` before the athlete's
habitual onset. Facts only: the finish and its session, never a word on the night.

- **The evening's last finish** (:func:`last_finish`): of the activities started on the athlete's day that
  have a clock time (``activity_clock.untimed``), the one that ended last (``activity_clock.activity_end``):
  its sport, minutes, end on the athlete's clock and the workout type of the session its stored link names.
- **A night's sleep start**: the stored window's (``wellness_view.sleep_windows``), Garmin's own.
- **Habitual onset** (:func:`habitual_onset`): the median sleep start over the :data:`ONSET_NIGHTS` nights
  before the night, each as wall-clock minutes after its evening's noon, so a median runs across midnight
  (Leota measured timing against each person's habitual onset); from ``LADDER_PROVISIONAL_MIN_N`` nights with a
  window, the fewest a 28-night reference stands on in the wellness view. With fewer there is no habitual
  onset, and then no finish is called late: no clock time stands in for the athlete's own.
- **Late** (:func:`late_finish`): the evening's last finish ended less than :data:`LATE_HOURS` before that
  night's habitual onset, or after it: 4 h 00 min before is not late, 3 h 59 min is (Leota's ≥ 4 h band, its
  edge kept as published). Wall clock against wall clock: the hour a clock change moves falls after both on
  any evening it could matter.
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.activity_clock import activity_end, clock_text, stated_start_time, untimed
from traen.analytics.wellness_view import LADDER_PROVISIONAL_MIN_N, SleepWindow, sleep_windows
from traen.db.models import RawActivity
from traen.timezone import athlete_local, athlete_zone

#: A finish this close to the habitual onset, or after it, is named in the dose's ``latest`` (E-S220).
LATE_HOURS = 4
#: The nights before a night whose sleep starts make its habitual onset: the wellness references' 28.
ONSET_NIGHTS = 28
#: The fewest of them with a sleep window a habitual onset stands on (the module docstring).
ONSET_MIN_NIGHTS = LADDER_PROVISIONAL_MIN_N
_NOON = dt.time(12)


@dataclass(frozen=True, slots=True)
class Finish:
    """One day's last finish (:func:`last_finish`)."""

    activity_key: str
    #: The day it started, on the athlete's calendar.
    day: dt.date
    sport: str
    #: The linked session's workout type; None unlinked, or for a session with none.
    workout_type: str | None
    minutes: int
    #: Its end, naive UTC (``activity_clock.activity_end``).
    ended: dt.datetime

    def clock(self, zone: dt.tzinfo | None = None) -> str:
        """Its end on the athlete's clock, ``HH:MM`` (``+1`` past midnight: ``activity_clock.clock_text``)."""
        return clock_text(self.ended, self.day, zone)


def last_finish(session: Session, day: dt.date) -> Finish | None:
    """The last of ``day``'s activities to end, of those with a clock time; None when none has one."""
    from traen.analytics.activity_history import activities_on_days
    from traen.plan.match_source import linked_workout_types

    activities = activities_on_days(session, day, day)
    if not activities:
        return None
    raws = {raw_id: (key, provider, start_time) for raw_id, key, provider, start_time in session.execute(
        select(RawActivity.id, RawActivity.provider_activity_id, RawActivity.provider, stated_start_time())
        .where(RawActivity.id.in_({a.raw_activity_id for a in activities})))}
    timed = [a for a in activities if a.raw_activity_id in raws and not untimed(*raws[a.raw_activity_id][1:])]
    if not timed:
        return None
    last = max(timed, key=lambda a: (activity_end(a), a.started_at, str(a.id)))
    types = linked_workout_types(session, [last.planned_session_id])
    return Finish(activity_key=raws[last.raw_activity_id][0], day=day, sport=last.sport_type.value,
                  workout_type=types.get(last.planned_session_id or ""), minutes=last.duration_minutes,
                  ended=activity_end(last))


def _wall(instant: dt.datetime, zone: dt.tzinfo) -> dt.datetime:
    """A stored instant (naive UTC) as the athlete's wall clock, naive."""
    return athlete_local(instant, zone).replace(tzinfo=None)


def habitual_onset(windows: Mapping[dt.date, SleepWindow], morning: dt.date, zone: dt.tzinfo) -> dt.datetime | None:
    """The habitual sleep onset of the night that ends on ``morning``, as that evening's wall clock (naive): the
    median of the sleep starts of the :data:`ONSET_NIGHTS` nights before it, each as minutes after its evening's
    noon; None with fewer than :data:`ONSET_MIN_NIGHTS` of them in ``windows`` (keyed by morning)."""
    offsets = []
    for back in range(1, ONSET_NIGHTS + 1):
        night = morning - dt.timedelta(days=back)
        window = windows.get(night)
        if window is not None:
            noon = dt.datetime.combine(night - dt.timedelta(days=1), _NOON)
            offsets.append((_wall(window.start, zone) - noon) / dt.timedelta(minutes=1))
    if len(offsets) < ONSET_MIN_NIGHTS:
        return None
    return dt.datetime.combine(morning - dt.timedelta(days=1), _NOON) + dt.timedelta(minutes=statistics.median(offsets))


def late_finish(session: Session, morning: dt.date, zone: dt.tzinfo | None = None) -> Finish | None:
    """The evening before ``morning``'s last finish when it ended less than :data:`LATE_HOURS` before that
    night's habitual onset (the module docstring); None when no session that evening has a clock time, when no
    habitual onset stands, or when it ended earlier."""
    finish = last_finish(session, morning - dt.timedelta(days=1))
    if finish is None:
        return None
    zone = zone or athlete_zone()
    windows = sleep_windows(session, morning - dt.timedelta(days=ONSET_NIGHTS), morning - dt.timedelta(days=1))
    onset = habitual_onset(windows, morning, zone)
    if onset is None or onset - _wall(finish.ended, zone) >= dt.timedelta(hours=LATE_HOURS):
        return None
    return finish
