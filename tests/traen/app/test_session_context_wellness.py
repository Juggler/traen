"""``session_context``'s wellness and start times (bug hunt WP6).

Through the handler ``/mcp`` runs, on Copenhagen-zoned clocks at midday (fix-plan rule 3),
with a New York case for the day keying. The wellness rows are the sync's own, eleven a
day (``tests/traen/wellness_fixtures.py``).

- BH-54: ``morning_of`` and ``morning_after`` served the calendar day's stress and Body
  Battery low as morning values. Garmin computes both over the whole day, so a 07:00 run's
  "morning" carried the trough the run itself caused that evening.
- BH-38, this tool's sites: ``started_at`` went out as the naive UTC clock face, which an
  ISO reader takes for local time.
- BH-35: a session today sees today's aggregates so far; they are served as that,
  unscored.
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
#: Keyed to the night that ends on their date, or read on waking.
NIGHT_AND_MORNING = {"overnight_hrv", "hrv_7day_avg", "resting_hr", "sleep_duration", "sleep_efficiency",
                     "sleep_score", "body_battery_high", "weight"}
#: Computed over the whole calendar day: its sessions and its evening are in them.
DAY_AGGREGATES = {"stress_score", "body_battery_low"}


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


def test_the_morning_holds_the_night_and_the_days_aggregates_stand_apart(athlete):
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, RUN_UTC, 45, 50.0)
        _history(s, DAY)
        # The run's day: a good night, then the run, then a long day: by evening the day's
        # stress is up and Body Battery has bottomed out at 12.
        add_garmin_day(s, DAY, stress=41.0, bb_low=12.0)
        add_garmin_day(s, DAY + dt.timedelta(days=1), overnight_hrv=52.0, resting_hr=52.0, stress=27.0, bb_low=25.0)
    wellness = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]

    morning = {m["metric"]: m for m in wellness["morning_of"]["metrics"]}
    assert {"overnight_hrv", "resting_hr", "sleep_duration", "body_battery_high"} <= set(morning)
    assert set(morning) <= NIGHT_AND_MORNING  # nothing the session itself moved
    after = {m["metric"]: m for m in wellness["morning_after"]["metrics"]}
    assert after["overnight_hrv"]["observed_value"] == 52.0
    assert set(after) <= NIGHT_AND_MORNING
    aggregates = wellness["day_aggregates"]
    assert (aggregates["date"], aggregates["status"]) == (DAY.isoformat(), "observed")
    by_metric = {m["metric"]: m for m in aggregates["metrics"]}
    assert set(by_metric) == DAY_AGGREGATES
    assert by_metric["body_battery_low"]["observed_value"] == 12.0
    assert by_metric["body_battery_low"]["deviation_chronic"].startswith("low")  # the day has ended: scored
    assert by_metric["stress_score"]["observed_value"] == 41.0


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


def test_a_session_today_sees_the_day_so_far_unscored(athlete):
    run = dt.datetime(2026, 10, 14, 5, 0, tzinfo=dt.UTC)  # 07:00 today
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, run, 45, 50.0)
        _history(s, TODAY)
        add_garmin_day(s, TODAY, stress=16.0, bb_low=31.0)  # at midday, the day so far
    wellness = _mcp("session_context", CLOCK, activity_key=RUN_KEY)["wellness"]

    aggregates = wellness["day_aggregates"]
    assert aggregates["date"] == TODAY.isoformat()
    by_metric = {m["metric"]: m for m in aggregates["metrics"]}
    so_far = {name: m["observed_value"] for name, m in by_metric.items()}
    assert so_far == {"stress_score": 16.0, "body_battery_low": 31.0}
    for metric in by_metric.values():
        assert "z_chronic" not in metric and "deviation_chronic" not in metric  # not scored before the day ends
    assert "so far" in aggregates["note"]
    morning = {m["metric"]: m for m in wellness["morning_of"]["metrics"]}
    assert "z_chronic" in morning["resting_hr"]  # last night is final, and scored


def test_the_day_so_far_is_the_as_of_days_on_a_later_clock_too(athlete):
    """The read is pinned to its ``as_of`` ("clock-free for its arguments"): the day still
    running is the ``as_of`` day, never the clock's, so the same read two days later is the
    same result, its aggregates still the day so far."""
    from traen.analytics.session_analysis.toolkit_reads import session_context

    run = dt.datetime(2026, 10, 14, 5, 0, tzinfo=dt.UTC)  # 07:00 today
    with use_athlete(athlete), open_session() as s:
        _activity(s, RUN_KEY, SportType.RUN, run, 45, 50.0)
        _history(s, TODAY)
        add_garmin_day(s, TODAY, stress=16.0, bb_low=31.0)
    context = _mcp("session_context", CLOCK, activity_key=RUN_KEY)
    assert context["as_of"] == TODAY.isoformat() and "so far" in context["wellness"]["day_aggregates"]["note"]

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

    for block, day, metrics in (("morning_of", DAY, NIGHT_AND_MORNING),
                                ("morning_after", DAY + dt.timedelta(days=1), NIGHT_AND_MORNING),
                                ("day_aggregates", DAY, DAY_AGGREGATES)):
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


def test_the_split_is_one_named_set_each_side():
    """The seam the handoff's morning line takes (WP10's ``_WHOLE_DAY``): one importable
    set of the day's aggregates, and one of the night and the morning."""
    from traen.analytics.wellness_view import DAY_AGGREGATE_METRICS, NIGHT_AND_MORNING_METRICS

    assert {m.value for m in DAY_AGGREGATE_METRICS} == DAY_AGGREGATES
    assert {m.value for m in NIGHT_AND_MORNING_METRICS} == NIGHT_AND_MORNING
    # Garmin's endurance score is neither: a slow vendor fitness score, keyed to the day.
    assert set(WellnessMetric) - set(DAY_AGGREGATE_METRICS) - set(NIGHT_AND_MORNING_METRICS) == {
        WellnessMetric.ENDURANCE_SCORE
    }
