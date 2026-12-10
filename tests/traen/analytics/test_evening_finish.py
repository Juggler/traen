"""The evening before a night (WORKLOG D237, E-S220): its last finish, the night's sleep window as the sync stored
it, the athlete's habitual onset over the 28 nights before, and the 4-hour line the dose's ``latest`` names a late
finish by (the science pre-review's test: a session ending 4 h 00 min before habitual onset shows no line, 3 h 59
min shows it). Made-up data only, on a UTC calendar so each clock time reads as written.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import seed_week
from tests.traen.wellness_fixtures import add_garmin_day
from traen.analytics.evening_finish import (
    LATE_HOURS,
    ONSET_MIN_NIGHTS,
    ONSET_NIGHTS,
    Finish,
    habitual_onset,
    last_finish,
    late_finish,
)
from traen.analytics.wellness_view import LADDER_PROVISIONAL_MIN_N, SleepWindow, sleep_windows
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.timezone import use_athlete_zone

pytestmark = pytest.mark.fail_closed

SUBJECT = "evening-finish@example.invalid"
#: The morning after the evening read: a Thursday.
MORNING = dt.date(2026, 12, 10)
EVENING = MORNING - dt.timedelta(days=1)
UTC = dt.UTC


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _at(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=UTC)


def _naive(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    """An instant as the store keeps it: naive UTC."""
    return dt.datetime.combine(day, dt.time(hour, minute))


def _nights(s, mornings, *, in_bed: float = 450.0) -> None:
    """Each morning's night as the sync stores it: the fixture wakes at 05:30, so ``in_bed`` minutes in bed (half
    an hour of it awake) start the night at 22:00 by default."""
    for morning in mornings:
        add_garmin_day(s, morning, sleep_min=in_bed - 30, awake_min=30.0)


def _before(n: int) -> list[dt.date]:
    """The ``n`` nights before :data:`MORNING`'s, newest first."""
    return [MORNING - dt.timedelta(days=back) for back in range(1, n + 1)]


def test_the_onset_rests_on_the_wellness_references_28_nights_and_their_provisional_floor():
    assert (ONSET_NIGHTS, ONSET_MIN_NIGHTS, LATE_HOURS) == (28, LADDER_PROVISIONAL_MIN_N, 4) == (28, 14, 4)


def test_a_nights_window_is_garmins_sleep_start_and_end_as_the_sync_stored_them(athlete):
    """The sync keeps the sleep's end and its minutes over its time in bed: the start is Garmin's own, to the
    second; a night with no sleep time holds no window, and one with no minute awake reads the sleep time back."""
    with use_athlete(athlete), open_session() as s:
        add_garmin_day(s, MORNING, sleep_min=431.0, awake_min=37.0)
        add_garmin_day(s, EVENING, sleep_min=None)
        add_garmin_day(s, EVENING - dt.timedelta(days=1), sleep_min=400.0, awake_min=0.0)
        windows = sleep_windows(s, EVENING - dt.timedelta(days=1), MORNING)
    woke = _naive(MORNING, 5, 30)
    assert windows[MORNING] == SleepWindow(start=woke - dt.timedelta(minutes=431 + 37), end=woke)
    assert EVENING not in windows
    earlier = woke - dt.timedelta(days=2)
    assert windows[EVENING - dt.timedelta(days=1)] == SleepWindow(start=earlier - dt.timedelta(minutes=400),
                                                                   end=earlier)


@pytest.mark.parametrize(("minutes", "named"), [(60, False), (61, True)], ids=["4h00-before", "3h59-before"])
def test_a_finish_4h00_before_the_habitual_onset_is_not_named_and_3h59_is(athlete, minutes, named):
    """Onset 22:00 every night; a run from 17:00 ends 18:00 (4 h 00 min before, no line) or 18:01 (3 h 59 min,
    named)."""
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, _before(ONSET_NIGHTS))
        add_activity(s, _at(EVENING, 17), sport=SportType.RUN, minutes=minutes, key="evening-run")
        late = late_finish(s, MORNING)
    if not named:
        assert late is None
        return
    assert late == Finish(activity_key="evening-run", day=EVENING, sport="run", workout_type=None, minutes=61,
                          ended=_naive(EVENING, 18, 1))
    assert late.clock() == "18:01"


def test_the_habitual_onset_is_the_median_of_the_28_nights_before_across_midnight():
    """Fourteen nights starting 23:30 and fourteen at 00:30: the median runs across midnight to 00:00, not to
    noon. The night of the morning itself and a 29th night before are not read."""
    windows = {}
    for n, morning in enumerate(_before(ONSET_NIGHTS)):
        start = _naive(morning - dt.timedelta(days=1), 23, 30) + dt.timedelta(hours=n % 2)
        windows[morning] = SleepWindow(start=start, end=_naive(morning, 7))
    windows[MORNING] = SleepWindow(start=_naive(EVENING, 12), end=_naive(MORNING, 7))
    far = MORNING - dt.timedelta(days=ONSET_NIGHTS + 1)
    windows[far] = SleepWindow(start=_naive(far, 1), end=_naive(far, 7))
    assert habitual_onset(windows, MORNING, UTC) == _naive(MORNING, 0)


def test_the_onset_is_wall_clock_on_the_athletes_zone():
    """A night starting 22:00 in Copenhagen in winter is 21:00 UTC: the onset is read on the athlete's clock."""
    from zoneinfo import ZoneInfo

    windows = {m: SleepWindow(start=_naive(m - dt.timedelta(days=1), 21), end=_naive(m, 6))
               for m in _before(ONSET_NIGHTS)}
    assert habitual_onset(windows, MORNING, ZoneInfo("Europe/Copenhagen")) == _naive(EVENING, 22)


@pytest.mark.parametrize(("nights", "named"), [(ONSET_MIN_NIGHTS - 1, False), (ONSET_MIN_NIGHTS, True)])
def test_with_fewer_than_14_nights_no_onset_stands_and_no_finish_is_named(athlete, nights, named):
    """The fallback: no habitual onset, so no clock time stands in for the athlete's own and nothing is late."""
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, _before(nights))
        add_activity(s, _at(EVENING, 20), sport=SportType.BIKE, minutes=90, key="late-ride")
        windows = sleep_windows(s, MORNING - dt.timedelta(days=ONSET_NIGHTS), EVENING)
        assert (habitual_onset(windows, MORNING, UTC) is not None) is named
        assert (late_finish(s, MORNING) is not None) is named


def test_no_session_that_evening_names_nothing(athlete):
    """A session the morning after, or two evenings before, is not that evening's."""
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, _before(ONSET_NIGHTS))
        add_activity(s, _at(MORNING, 6), minutes=40, key="morning-run")
        add_activity(s, _at(EVENING - dt.timedelta(days=1), 21), minutes=40, key="two-evenings-before")
        assert last_finish(s, EVENING) is None
        assert late_finish(s, MORNING) is None


def test_the_last_to_end_is_named_with_its_linked_sessions_workout_type(athlete):
    """The long ride that started first ends last; its stored link names its session's workout type."""
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        seed_week(week_yaml("2026-W50", [endurance_session(sport="bike", day="wed", minutes=150,
                                                           workout_type="endurance", sid="s_evening00a")]))
        _nights(s, _before(ONSET_NIGHTS))
        add_activity(s, _at(EVENING, 18, 30), sport=SportType.BIKE, minutes=150, key="long-ride",
                     planned_session_id="s_evening00a")
        add_activity(s, _at(EVENING, 19), sport=SportType.RUN, minutes=20, key="short-run")
        finish = last_finish(s, EVENING)
        assert finish is not None and late_finish(s, MORNING) == finish
    assert (finish.activity_key, finish.sport, finish.workout_type, finish.minutes) == (
        "long-ride", "bike", "endurance", 150)
    assert finish.clock(UTC) == "21:00"


def test_a_log_with_no_clock_time_is_left_out_and_one_with_a_clock_time_counts(athlete):
    """A self-report given no start time is stored at local noon, a placeholder: 600 minutes from it would end
    at 22:00, so it would read late. One given a start time is a finish like any other."""
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, _before(ONSET_NIGHTS))
        add_activity(s, _at(EVENING, 12), sport=SportType.STRENGTH, minutes=600, key="untimed", provider="manual",
                     raw_data={"sport": "strength"})
        assert last_finish(s, EVENING) is None and late_finish(s, MORNING) is None
        add_activity(s, _at(EVENING, 19), sport=SportType.SWIM, minutes=45, key="timed", provider="manual",
                     raw_data={"sport": "swim", "start_time": "19:00"})
        finish = late_finish(s, MORNING)
    assert finish is not None and (finish.activity_key, finish.clock(UTC)) == ("timed", "19:45")


def test_a_finish_past_midnight_reads_on_the_next_day_and_is_late(athlete):
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, _before(ONSET_NIGHTS), in_bed=390)  # onset 23:00
        add_activity(s, _at(EVENING, 23, 10), sport=SportType.SWIM, minutes=70, key="night-swim")
        finish = late_finish(s, MORNING)
    assert finish is not None and finish.clock(UTC) == "00:20+1"
