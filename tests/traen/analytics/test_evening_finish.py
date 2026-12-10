"""The evening before a night (WORKLOG D237, E-S220): its last finish, the night's sleep window as the sync stored
it, the athlete's habitual onset over the 28 nights before, and the 4-hour line the dose's ``latest`` names a late
finish by (the science pre-review's test: a session ending 4 h 00 min before habitual onset shows no line, 3 h 59
min shows it; the post-review's: the elapsed time beats the timer within its sanity bound, the onset is wall clock
across a clock change, a session after midnight before the night's sleep is that night's evening). Made-up data
only, on a UTC calendar so each clock time reads as written, but for the clock change's Copenhagen.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import seed_week
from tests.traen.wellness_fixtures import add_garmin_day
from traen.analytics.activity_clock import activity_end, raw_clocks
from traen.analytics.evening_finish import (
    LATE_HOURS,
    ONSET_MIN_NIGHTS,
    ONSET_NIGHTS,
    Evening,
    Finish,
    evening_before,
    habitual_onset,
)
from traen.analytics.wellness_view import LADDER_PROVISIONAL_MIN_N, SleepWindow, sleep_windows
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.swim_load import SWIM_CLOCK_SANITY_SECONDS
from traen.timezone import use_athlete_zone

pytestmark = pytest.mark.fail_closed

SUBJECT = "evening-finish@example.invalid"
#: The morning after the evening read: a Thursday.
MORNING = dt.date(2026, 12, 10)
EVENING = MORNING - dt.timedelta(days=1)
UTC = dt.UTC
COPENHAGEN = ZoneInfo("Europe/Copenhagen")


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


def _before(n: int, morning: dt.date = MORNING) -> list[dt.date]:
    """The ``n`` nights before ``morning``'s, newest first."""
    return [morning - dt.timedelta(days=back) for back in range(1, n + 1)]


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
        evening = evening_before(s, MORNING)
    assert evening.habitual_onset == _naive(EVENING, 22) and evening.onset_clock() == "22:00"
    assert evening.late is named
    assert evening.finish == Finish(activity_key="evening-run", day=EVENING, sport="run", workout_type=None,
                                    minutes=minutes, ended=_naive(EVENING, 18, minutes - 60))
    assert evening.finish.clock() == ("18:01" if named else "18:00")


@pytest.mark.parametrize(("raw", "detail", "ends", "named"), [
    ({"duration": 3600.0, "elapsedDuration": 4500.0}, None, (18, 15), True),
    ({"duration": 3600.0}, {"summaryDTO": {"elapsedDuration": 4500.0}}, (18, 15), True),
    ({"duration": 3600.0, "elapsedDuration": 13 * 3600.0}, None, (18, 0), False),
    ({"duration": 3600.0, "elapsedDuration": 3000.0}, None, (18, 0), False),
], ids=["listing-elapsed", "detail-elapsed", "beyond-the-sanity-bound", "elapsed-shorter"])
def test_the_end_counts_the_elapsed_time_within_its_sanity_bound(athlete, raw, detail, ends, named):
    """A Garmin run from 17:00, its timer 3,600 s and its elapsed time 4,500 s (the listing's, else the detail's),
    ends 18:15, 3 h 45 min before a 22:00 onset, and is named; the timer alone would end it at 18:00 and name
    nothing. An elapsed time beyond the sanity bound (13 h) is ignored, as a shorter one is: the timer's end
    stands."""
    assert 13 * 3600.0 > SWIM_CLOCK_SANITY_SECONDS
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, _before(ONSET_NIGHTS))
        run = add_activity(s, _at(EVENING, 17), sport=SportType.RUN, minutes=60, key="paused-run", raw_data=raw,
                           raw_fields={"detail_data": detail} if detail else None)
        clock = raw_clocks(s, [run.raw_activity_id])[run.raw_activity_id]
        evening = evening_before(s, MORNING)
    assert clock.timed and activity_end(run, clock.elapsed_s) == _naive(EVENING, *ends)
    assert evening.finish is not None and evening.finish.ended == _naive(EVENING, *ends)
    assert evening.finish.minutes == 60 and evening.late is named


def test_a_self_report_ends_on_its_timer():
    """No elapsed time is stored for a self-report: its end is its start plus its minutes."""
    logged = SimpleNamespace(started_at=_naive(EVENING, 19), duration_minutes=45)
    assert activity_end(logged, None) == _naive(EVENING, 19, 45)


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
    windows = {m: SleepWindow(start=_naive(m - dt.timedelta(days=1), 21), end=_naive(m, 6))
               for m in _before(ONSET_NIGHTS)}
    assert habitual_onset(windows, MORNING, COPENHAGEN) == _naive(EVENING, 22)


def _local_nights(mornings, clock: dt.time) -> dict[dt.date, SleepWindow]:
    """Each morning's night starting at ``clock`` on the Copenhagen wall clock of its evening, stored naive UTC."""
    windows = {}
    for morning in mornings:
        start = dt.datetime.combine(morning - dt.timedelta(days=1), clock, tzinfo=COPENHAGEN).astimezone(UTC)
        windows[morning] = SleepWindow(start=start.replace(tzinfo=None), end=_naive(morning, 5, 30))
    return windows


@pytest.mark.parametrize("morning", [dt.date(2026, 10, 26), dt.date(2026, 11, 5)], ids=["after", "spanning"])
def test_across_the_clock_change_the_onset_stays_on_the_wall_clock(morning):
    """28 nights at 23:00 Copenhagen time, before the clock change of 2026-10-25 (21:00 UTC) or on both sides of it
    (21:00 and 22:00 UTC): the onset is 23:00 local, not 22:00 or 00:00."""
    windows = _local_nights(_before(ONSET_NIGHTS, morning), dt.time(23))
    assert habitual_onset(windows, morning, COPENHAGEN) == dt.datetime.combine(morning - dt.timedelta(days=1),
                                                                              dt.time(23))


@pytest.mark.parametrize(("clock", "named"), [(dt.time(19), False), (dt.time(19, 1), True)], ids=["19:00", "19:01"])
def test_on_the_evening_of_the_clock_change_a_finish_reads_on_the_wall_clock(athlete, clock, named):
    """The evening of 2026-10-25, the day the clocks went back, against 28 nights at 23:00 Copenhagen time: a ride
    ending 19:01 local (18:01 UTC) is named, one ending 19:00 is not, as on any other evening."""
    morning = dt.date(2026, 10, 26)
    evening_day = morning - dt.timedelta(days=1)
    ended = dt.datetime.combine(evening_day, clock, tzinfo=COPENHAGEN)
    with use_athlete(athlete), use_athlete_zone(COPENHAGEN), open_session() as s:
        for night, window in _local_nights(_before(ONSET_NIGHTS, morning), dt.time(23)).items():
            add_garmin_day(s, night, sleep_min=(window.end - window.start) / dt.timedelta(minutes=1) - 30,
                           awake_min=30.0)
        add_activity(s, ended - dt.timedelta(minutes=90), sport=SportType.BIKE, minutes=90, key="change-ride")
        evening = evening_before(s, morning)
    assert evening.habitual_onset == dt.datetime.combine(evening_day, dt.time(23)) and evening.onset_clock() == "23:00"
    assert evening.finish is not None and evening.finish.clock(COPENHAGEN) == clock.strftime("%H:%M")
    assert evening.late is named


def test_the_nights_of_a_recorded_illness_leave_the_onset_and_it_reaches_back_for_28_outside_them():
    """The 14 newest nights, ill, started at 02:00; the 42 before them at 22:00. Every night counted, the 28 are
    half each and the median 00:00; with the ill nights left out (the wellness references' rule) it reaches back
    for 28 at 22:00. A role that reads no illness hands none, and counts every night, as its references do."""
    mornings = _before(56)
    ill = frozenset(mornings[:14])
    windows = {m: SleepWindow(start=_naive(m, 2) if m in ill else _naive(m - dt.timedelta(days=1), 22),
                              end=_naive(m, 6)) for m in mornings}
    assert habitual_onset(windows, MORNING, UTC, ill) == _naive(EVENING, 22)
    assert habitual_onset(windows, MORNING, UTC) == _naive(MORNING, 0)


@pytest.mark.parametrize(("nights", "named"), [(ONSET_MIN_NIGHTS - 1, False), (ONSET_MIN_NIGHTS, True)])
def test_with_fewer_than_14_nights_no_onset_stands_and_no_finish_is_named(athlete, nights, named):
    """The fallback: no habitual onset, so no clock time stands in for the athlete's own and nothing is late."""
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, _before(nights))
        add_activity(s, _at(EVENING, 20), sport=SportType.BIKE, minutes=90, key="late-ride")
        evening = evening_before(s, MORNING)
    assert (evening.habitual_onset is not None) is named and (evening.onset_clock() is not None) is named
    assert evening.finish is not None and evening.late is named


def test_no_session_that_evening_names_nothing(athlete):
    """A session the morning after, or two evenings before, is not that evening's."""
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, [*_before(ONSET_NIGHTS), MORNING])
        add_activity(s, _at(MORNING, 6), minutes=40, key="morning-run")
        add_activity(s, _at(EVENING - dt.timedelta(days=1), 21), minutes=40, key="two-evenings-before")
        evening = evening_before(s, MORNING)
    assert evening == Evening(finish=None, habitual_onset=_naive(EVENING, 22), late=False)


def test_a_session_after_midnight_before_the_nights_sleep_is_that_nights_evening(athlete):
    """The science post-review's should 3 and the code review's first finding: a swim from 00:10 to 00:50, before a
    night whose sleep starts at 01:30, is that night's evening (its end ``00:50+1`` past the evening's day), and a
    session from 00:10 to 01:00 before a 01:20 sleep likewise, never the next evening's, which starts at noon. A run
    after the night's sleep start is no evening's."""
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, _before(ONSET_NIGHTS))
        add_garmin_day(s, MORNING, sleep_min=210.0, awake_min=30.0)  # 01:30 to 05:30
        add_activity(s, _at(MORNING, 0, 10), sport=SportType.SWIM, minutes=40, key="midnight-swim")
        add_activity(s, _at(MORNING, 2), sport=SportType.RUN, minutes=30, key="after-sleep-start")
        evening = evening_before(s, MORNING)
        assert evening.finish is not None and evening.finish.activity_key == "midnight-swim"
        assert evening.finish.day == EVENING and evening.finish.clock() == "00:50+1" and evening.late
        next_morning = MORNING + dt.timedelta(days=1)
        add_garmin_day(s, next_morning, sleep_min=220.0, awake_min=30.0)  # 01:20 to 05:30
        add_activity(s, _at(next_morning, 0, 10), sport=SportType.RUN, minutes=50, key="midnight-run")
        assert evening_before(s, next_morning).finish.activity_key == "midnight-run"
        assert evening_before(s, next_morning + dt.timedelta(days=1)).finish is None


def test_a_night_with_no_window_runs_its_evening_to_the_mornings_noon(athlete):
    """No sleep start to bound it, the evening runs from noon to noon: a run at 07:00 is its last finish, one at
    12:00 the next evening's."""
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, _before(ONSET_NIGHTS))
        add_activity(s, _at(EVENING, 18), minutes=30, key="evening-run")
        add_activity(s, _at(MORNING, 7), minutes=30, key="morning-run")
        add_activity(s, _at(MORNING, 12), minutes=30, key="noon-run")
        evening = evening_before(s, MORNING)
    assert evening.finish is not None and evening.finish.activity_key == "morning-run"


def test_the_last_to_end_is_named_with_its_linked_sessions_workout_type(athlete):
    """The long ride that started first ends last; its stored link names its session's workout type."""
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        seed_week(week_yaml("2026-W50", [endurance_session(sport="bike", day="wed", minutes=150,
                                                           workout_type="endurance", sid="s_evening00a")]))
        _nights(s, _before(ONSET_NIGHTS))
        add_activity(s, _at(EVENING, 18, 30), sport=SportType.BIKE, minutes=150, key="long-ride",
                     planned_session_id="s_evening00a")
        add_activity(s, _at(EVENING, 19), sport=SportType.RUN, minutes=20, key="short-run")
        evening = evening_before(s, MORNING)
    finish = evening.finish
    assert finish is not None and evening.late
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
        evening = evening_before(s, MORNING)
        assert evening.finish is None and not evening.late
        add_activity(s, _at(EVENING, 19), sport=SportType.SWIM, minutes=45, key="timed", provider="manual",
                     raw_data={"sport": "swim", "start_time": "19:00"})
        finish = evening_before(s, MORNING).finish
    assert finish is not None and (finish.activity_key, finish.clock(UTC)) == ("timed", "19:45")


def test_a_finish_past_midnight_reads_on_the_next_day_and_is_late(athlete):
    with use_athlete(athlete), use_athlete_zone(UTC), open_session() as s:
        _nights(s, _before(ONSET_NIGHTS), in_bed=390)  # onset 23:00
        add_activity(s, _at(EVENING, 23, 10), sport=SportType.SWIM, minutes=70, key="night-swim")
        evening = evening_before(s, MORNING)
    assert evening.late and evening.finish is not None and evening.finish.clock(UTC) == "00:20+1"
