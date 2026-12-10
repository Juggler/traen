"""``session_context``'s wellness and start times (bug hunt WP6).

Through the handler ``/mcp`` runs, on Copenhagen-zoned clocks at midday (fix-plan rule 3),
with a New York case for the day keying. The wellness rows are the sync's own, eleven a
day (``tests/traen/wellness_fixtures.py``).

- WORKLOG D234: the mornings are the overnight readings alone, HRV, resting HR and sleep
  duration; Garmin's composites are the ``wellness`` tool's, when named. Before it the
  mornings held the sleep score, Body Battery and weight, and a ``day_aggregates`` block
  stress and Body Battery low.
- BH-54: ``morning_of`` and ``morning_after`` served the calendar day's stress and Body
  Battery low as morning values. Garmin computes both over the whole day, so a 07:00 run's
  "morning" carried the trough the run itself caused that evening.
- BH-38, this tool's sites: ``started_at`` went out as the naive UTC clock face, which an
  ISO reader takes for local time.
- BH-91: a day whose rows observed nothing read "no wellness row for the day", and a day
  with no row read "rows exist".
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity
from tests.traen.mcp_calls import mcp_call
from tests.traen.wellness_fixtures import add_garmin_day
from traen.db.context import use_athlete
from traen.db.identity import Athlete
from traen.db.models import WellnessMetric, WellnessObservation
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType

SUBJECT = "context-wellness@example.invalid"
COPENHAGEN = ZoneInfo("Europe/Copenhagen")
#: Wednesday of 2026-W42, midday on the athlete's clock.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=COPENHAGEN)
TODAY = dt.date(2026, 10, 14)
DAY = dt.date(2026, 10, 12)  # Monday: the session's day
RUN_KEY = "6150505001"
RIDE_KEY = "6150505002"
RUN_UTC = dt.datetime(2026, 10, 12, 5, 0, tzinfo=dt.UTC)  # 07:00 in Copenhagen
RIDE_UTC = dt.datetime(2026, 10, 12, 15, 30, tzinfo=dt.UTC)  # 17:30
#: The overnight readings each morning holds (``wellness_view.OVERNIGHT_METRICS``).
OVERNIGHT = {"overnight_hrv", "resting_hr", "sleep_duration"}


def _mcp(name: str, clock: dt.datetime, **args) -> dict:
    return mcp_call(SUBJECT, name, args, clock=clock)


def _activity(s, key: str, sport: SportType, started: dt.datetime, minutes: int, load: float) -> None:
    type_key = {SportType.RUN: "running", SportType.BIKE: "cycling"}[sport]
    add_activity(s, started, sport=sport, minutes=minutes, key=key, load_score=load,
                 raw_data={"activityId": key, "activityType": {"typeKey": type_key}})


def _ordinary(back: int) -> dict[str, float]:
    """An ordinary day ``back`` days before the session: values with a real week's spread."""
    return {
        "overnight_hrv": 60.0 + back % 5 - 2,
        "resting_hr": 48.0 + back % 3 - 1,
        "sleep_min": 450.0 + (back % 7) * 5 - 15,
        "sleep_score": 78.0 + back % 5,
        "stress": 28.0 + (back * 7) % 9,
        "bb_high": 88.0 + back % 5,
        "bb_low": 18.0 + (back * 5) % 11,
    }


def _history(s, day: dt.date, days: int = 35) -> None:
    for back in range(1, days + 1):
        add_garmin_day(s, day - dt.timedelta(days=back), **_ordinary(back))


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def test_the_mornings_hold_the_overnight_readings_alone(athlete):
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, RUN_UTC, 45, 50.0)
        _history(s, DAY)
        # The run's day: a good night, then the run, then a long day: by evening the day's
        # stress is up and Body Battery has bottomed out at 12. Neither is a morning's.
        add_garmin_day(s, DAY, stress=41.0, bb_low=12.0)
        add_garmin_day(s, DAY + dt.timedelta(days=1), overnight_hrv=52.0, resting_hr=52.0, stress=27.0, bb_low=25.0)
    wellness = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]

    morning = {m["metric"]: m for m in wellness["morning_of"]["metrics"]}
    assert set(morning) == OVERNIGHT  # nothing the session itself moved, and no Garmin composite
    assert all("z_chronic" in m and "chronic_median" in m for m in morning.values())
    after = {m["metric"]: m for m in wellness["morning_after"]["metrics"]}
    assert after["overnight_hrv"]["observed_value"] == 52.0
    assert set(after) == OVERNIGHT
    # No day_aggregates; the illnesses of the 28 days to the session's day are a list, here empty (D237).
    assert set(wellness) == {"morning_of", "morning_after", "illnesses", "provenance"}
    assert wellness["illnesses"] == []
    assert "stress" not in str(wellness) and "body_battery" not in str(wellness)


def test_the_start_times_carry_the_athletes_offset(athlete):
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, RUN_UTC, 45, 50.0)
        _activity(s, RIDE_KEY, SportType.BIKE, RIDE_UTC, 60, 40.0)
    context = _mcp("session_context", CLOCK, activity_key=RUN_KEY)

    started = dt.datetime.fromisoformat(context["activity"]["started_at"])
    assert started.tzinfo is not None and started == RUN_UTC
    assert started.utcoffset() == dt.timedelta(hours=2)  # 07:00 in Copenhagen, summer time
    assert context["activity"]["started_at"] == "2026-10-12T07:00:00+02:00"
    (ride,) = context["day"]["other_activities"]
    ride_started = dt.datetime.fromisoformat(ride["started_at"])
    assert ride_started.tzinfo is not None and ride_started == RIDE_UTC


def test_the_start_is_on_the_day_the_context_names_west_of_utc(athlete):
    """21:00 on a Sunday in New York is 01:00 on Monday in UTC: the naive UTC face put the
    start on the day after the ``date`` beside it."""
    evening = dt.datetime(2026, 10, 12, 1, 0, tzinfo=dt.UTC)
    with use_athlete(athlete), open_session() as s:
        s.get(Athlete, athlete).timezone = "America/New_York"
        _activity(s, RUN_KEY, SportType.RUN, evening, 40, 35.0)
    activity = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["activity"]

    started = dt.datetime.fromisoformat(activity["started_at"])
    assert started.tzinfo is not None and started == evening
    assert activity["date"] == "2026-10-11" == started.date().isoformat()
    assert started.utcoffset() == dt.timedelta(hours=-4)


def test_a_session_today_reads_last_nights_readings_scored(athlete):
    """The night keyed to today is final, so a session today reads it scored; today's stress and Body
    Battery low, the day so far, are no reading of the context's (BH-35)."""
    run = dt.datetime(2026, 10, 14, 5, 0, tzinfo=dt.UTC)  # 07:00 today
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, run, 45, 50.0)
        _history(s, TODAY)
        add_garmin_day(s, TODAY, stress=16.0, bb_low=31.0)  # at midday, the day so far
    wellness = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]

    morning = {m["metric"]: m for m in wellness["morning_of"]["metrics"]}
    assert set(morning) == OVERNIGHT and "z_chronic" in morning["resting_hr"]
    assert wellness["morning_of"].get("note") is None
    assert "so far" not in str(wellness)


def test_the_read_is_the_as_of_days_on_a_later_clock_too(athlete):
    """The read is pinned to its ``as_of`` ("clock-free for its arguments"): the same read two days
    later is the same result."""
    from traen.analytics.session_analysis.toolkit_reads import session_context

    run = dt.datetime(2026, 10, 14, 5, 0, tzinfo=dt.UTC)  # 07:00 today
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, run, 45, 50.0)
        _history(s, TODAY)
        add_garmin_day(s, TODAY, stress=16.0, bb_low=31.0)
    context = _mcp("session_context", CLOCK, activity_key=RUN_KEY)
    assert context["as_of"] == TODAY.isoformat()

    later = dt.datetime(2026, 10, 16, 12, 0, tzinfo=COPENHAGEN)
    with time_machine.travel(later, tick=False), use_athlete(athlete), open_session() as s:
        again = session_context(s, activity_key=RUN_KEY, as_of=context["as_of"])
    assert again["wellness"] == context["wellness"]
    assert again == context


def _recorded(athlete, day: dt.date, metrics: set[str]) -> dict[str, int]:
    with use_athlete(athlete), open_session() as s:
        statuses = s.execute(select(WellnessObservation.status).where(
            WellnessObservation.date == day,
            WellnessObservation.metric.in_([WellnessMetric(m) for m in metrics]),
        )).scalars().all()
    counted: dict[str, int] = {}
    for status in statuses:
        counted[status.value] = counted.get(status.value, 0) + 1
    return counted


def test_a_day_whose_rows_observed_nothing_says_rows_exist_and_why(athlete):
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, RUN_UTC, 45, 50.0)
        for back in range(-1, 3):  # the watch stayed in a drawer from the Saturday to the Tuesday
            add_garmin_day(s, DAY - dt.timedelta(days=back), worn=False)
    wellness = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]

    for block, day, metrics in (("morning_of", DAY, OVERNIGHT),
                                ("morning_after", DAY + dt.timedelta(days=1), OVERNIGHT)):
        served = wellness[block]
        assert served["status"] == "not_observed"
        assert served["statuses"] == _recorded(athlete, day, metrics) != {}, block
        assert served["note"] == "rows exist but no metric was observed (see statuses)", block


def test_a_day_with_no_row_says_so(athlete):
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, RUN_UTC, 45, 50.0)
        _history(s, DAY)
        add_garmin_day(s, DAY)  # the session's day synced; the day after never did
    after = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]["morning_after"]

    assert after["status"] == "not_observed"
    assert after["note"] == "no wellness row for the day"
    assert not after.get("statuses")


def test_the_mornings_are_the_overnight_readings():
    """One importable set serves the mornings, the week flags and Today: the overnight HRV, resting HR
    and sleep duration (WORKLOG D234). Garmin's whole-day aggregates stay a set of their own, the day
    so far on the athlete's today (``is_partial_day``), served by the ``wellness`` tool when named."""
    from traen.analytics.wellness_view import DAY_AGGREGATE_METRICS, METRIC_CFG, OVERNIGHT_METRICS

    assert {m.value for m in OVERNIGHT_METRICS} == OVERNIGHT == set(METRIC_CFG)
    assert {m.value for m in DAY_AGGREGATE_METRICS} == {"stress_score", "body_battery_low"}
    assert not set(OVERNIGHT_METRICS) & set(DAY_AGGREGATE_METRICS)


def test_each_morning_names_the_evening_befores_last_finish(athlete):
    """WORKLOG D237: the morning of the run names the evening before's last finish, the ride that ended at 21:30
    on the athlete's clock, with that night's habitual onset (the nights start 23:30 there); the morning after
    names the run's own day, whose last finish is the ride after it. Always, late or not: a fact beside the
    readings, no word on the night. The run itself, started after the night's sleep start, is no evening's, nor
    is the run of the morning before."""
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, RUN_UTC, 45, 50.0)
        _activity(s, RIDE_KEY, SportType.BIKE, RIDE_UTC, 60, 40.0)
        _activity(s, "6150505003", SportType.BIKE, dt.datetime(2026, 10, 11, 18, 0, tzinfo=dt.UTC), 90, 60.0)
        _activity(s, "6150505004", SportType.RUN, dt.datetime(2026, 10, 11, 6, 0, tzinfo=dt.UTC), 30, 20.0)
        for back in range(-1, 30):
            add_garmin_day(s, DAY - dt.timedelta(days=back))  # in bed from 23:30 to 07:30
    wellness = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]
    assert wellness["morning_of"]["evening_before"] == {
        "activity_key": "6150505003", "sport": "bike", "minutes": 90,
        "ended_at": "2026-10-11T21:30:00+02:00", "habitual_onset": "23:30"}
    assert wellness["morning_after"]["evening_before"]["activity_key"] == RIDE_KEY
    assert wellness["morning_after"]["evening_before"]["ended_at"] == "2026-10-12T18:30:00+02:00"


@pytest.mark.parametrize(("nights", "onset"), [(13, None), (14, "23:30")])
def test_the_habitual_onset_stands_from_14_nights(athlete, nights, onset):
    """The science post-review's should 1: ``evening_before.habitual_onset`` is absent with 13 nights before the
    morning and set with 14."""
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, RUN_UTC, 45, 50.0)
        _activity(s, "6150505003", SportType.BIKE, dt.datetime(2026, 10, 11, 18, 0, tzinfo=dt.UTC), 90, 60.0)
        for back in range(nights + 1):
            add_garmin_day(s, DAY - dt.timedelta(days=back))
    evening = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]["morning_of"]["evening_before"]
    assert evening["activity_key"] == "6150505003" and evening.get("habitual_onset") == onset


def test_the_onset_leaves_a_recorded_illnesss_nights_out_and_counts_them_where_illness_is_not_read(
        athlete, monkeypatch):
    """The code review's fourth finding: as every 28-night reference (WORKLOG D221), the onset leaves the nights of
    a recorded illness out and reaches back for 28 outside it. Ill the 14 nights before the session's morning, in
    bed from 02:00; the 42 before at 23:30: the onset is 23:30. On a role that cannot read the plan store every
    night counts, as in its references there: 14 at 02:00 and 14 at 23:30, the median 00:45."""
    from tests.traen.plan_items.seed import seed_item
    from tests.traen.plan_items.test_illness_days import _illness
    from traen.plan import items_read

    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, RUN_UTC, 45, 50.0)
        _activity(s, "6150505003", SportType.BIKE, dt.datetime(2026, 10, 11, 18, 0, tzinfo=dt.UTC), 90, 60.0)
        add_garmin_day(s, DAY)
        for back in range(1, 57):
            add_garmin_day(s, DAY - dt.timedelta(days=back), sleep_min=300.0 if back <= 14 else 450.0)
        seed_item(s, "i_ctxonset0001", _illness("resolved", DAY - dt.timedelta(days=14), DAY - dt.timedelta(days=1)))
    evening = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]["morning_of"]["evening_before"]
    assert evening["habitual_onset"] == "23:30"
    monkeypatch.setattr(items_read, "items_readable", lambda session: False)
    evening = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]["morning_of"]["evening_before"]
    assert evening["habitual_onset"] == "00:45"


def _illnesses(athlete) -> None:
    from tests.traen.plan_items.seed import seed_item
    from tests.traen.plan_items.test_illness_days import _illness

    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, RUN_UTC, 45, 50.0)
        _activity(s, RIDE_KEY, SportType.BIKE, RIDE_UTC, 60, 40.0)  # after the run: not before it
        _activity(s, "6150505005", SportType.RUN, dt.datetime(2026, 10, 8, 5, 0, tzinfo=dt.UTC), 40, 30.0)
        _activity(s, "6150505006", SportType.RUN, dt.datetime(2026, 10, 5, 5, 0, tzinfo=dt.UTC), 40, 30.0)
        seed_item(s, "i_ctxill000001", _illness("resolved", dt.date(2026, 9, 28), dt.date(2026, 10, 5)))
        seed_item(s, "i_ctxill000002", _illness("active", dt.date(2026, 10, 10)))
        seed_item(s, "i_ctxill000003", _illness("resolved", dt.date(2026, 9, 8), dt.date(2026, 9, 14)))
        seed_item(s, "i_ctxill000004", _illness("resolved", dt.date(2026, 9, 10), dt.date(2026, 9, 15)))


def test_the_illnesses_of_the_28_days_to_the_session_name_their_days_and_the_activities_since(athlete):
    """WORKLOG D237: the brief's window, the session's day and the 27 before it; a closed one with the days from
    its last day and the activities on the days between it and the session's day (the run on its last day is not
    after it, the ride on the session's day is not before it). An illness whose last day is the day before the
    window is not named; one ending on its first day is."""
    from traen.analytics.session_analysis.context import ILLNESS_WINDOW_DAYS
    from traen.coach.dose import STATE_DAYS

    assert ILLNESS_WINDOW_DAYS == STATE_DAYS == 28
    _illnesses(athlete)
    wellness = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]
    assert wellness["illnesses"] == [
        {"id": "i_ctxill000004", "first_day": "2026-09-10", "last_day": "2026-09-15", "days_before": 27,
         "activities_since": 2},
        {"id": "i_ctxill000001", "first_day": "2026-09-28", "last_day": "2026-10-05", "days_before": 7,
         "activities_since": 1},
        {"id": "i_ctxill000002", "first_day": "2026-10-10", "last_day": "open"},
    ]
    assert "illnesses_note" not in wellness


def test_on_a_role_that_cannot_read_the_plan_store_the_illnesses_are_not_read(athlete, monkeypatch):
    from traen.plan import items_read

    _illnesses(athlete)
    monkeypatch.setattr(items_read, "items_readable", lambda session: False)
    wellness = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]
    assert wellness["illnesses"] == []
    assert wellness["illnesses_note"] == items_read.ILLNESS_NOT_READ


def _self_report(s, key: str, started: dt.datetime, *, clock: str | None) -> None:
    """A self-report given a clock time (``clock``), or none and stored at the local-noon placeholder."""
    add_activity(s, started, sport=SportType.RUN, minutes=30, key=key, provider="manual", generated_by="manual",
                 raw_data={"sport": "run", **({"start_time": clock} if clock else {})})


def test_the_activities_since_count_whole_days_and_never_a_logs_placeholder(athlete):
    """The code review's second finding: the activities since an illness are counted by day, the days after its
    last day and before the session's, so no clock time is read. Of the evening ride's own day, the morning run,
    a log given 08:00 and one given no clock time (stored at the noon placeholder) are none of them counted; the
    placeholder once counted as before the ride."""
    _illnesses(athlete)
    with use_athlete(athlete), open_session() as s:
        _self_report(s, "man_ctxtimed01", dt.datetime(2026, 10, 12, 8, 0, tzinfo=COPENHAGEN), clock="08:00")
        _self_report(s, "man_ctxnoon001", dt.datetime(2026, 10, 12, 12, 0, tzinfo=COPENHAGEN), clock=None)
    wellness = _mcp("session_context", CLOCK, activity_key=RIDE_KEY)["wellness"]
    since = {i["id"]: i.get("activities_since") for i in wellness["illnesses"]}
    assert since == {"i_ctxill000004": 2, "i_ctxill000001": 1, "i_ctxill000002": None}


def test_a_log_given_no_clock_time_has_no_start(athlete):
    """The code review's third finding: an untimed self-report's 12:00 is a placeholder (``activity_clock``), so
    neither the activity nor another of the day's prints it as ``started_at``, as ``evening_before`` leaves it
    out; a log given a clock time prints it."""
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, RUN_UTC, 45, 50.0)
        _self_report(s, "man_ctxtimed01", dt.datetime(2026, 10, 12, 8, 0, tzinfo=COPENHAGEN), clock="08:00")
        _self_report(s, "man_ctxnoon001", dt.datetime(2026, 10, 12, 12, 0, tzinfo=COPENHAGEN), clock=None)
    context = _mcp("session_context", CLOCK, activity_key=RUN_KEY)
    others = {o["activity_key"]: o for o in context["day"]["other_activities"]}
    assert others["man_ctxtimed01"]["started_at"] == "2026-10-12T08:00:00+02:00"
    assert "started_at" not in others["man_ctxnoon001"]
    activity = _mcp("session_context", CLOCK, activity_key="man_ctxnoon001")["activity"]
    assert "started_at" not in activity and activity["date"] == DAY.isoformat()
    assert _mcp("session_context", CLOCK, activity_key="man_ctxtimed01")["activity"]["started_at"] == (
        "2026-10-12T08:00:00+02:00")
