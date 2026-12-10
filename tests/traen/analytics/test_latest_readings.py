"""The dose's latest readings as values (WORKLOG D232): the ``wellness`` tool's own numbers, read on the same ill
days; the view's words where too few nights stand (the science pre-review's tests for C4); Garmin's 7-day HRV
average never read; the three newest ratings with what they rated; the illnesses open or in the 28 days, or none
read on a role that cannot read the plan store. Made-up data only; the clock is pinned.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.mcp_calls import mcp_call
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_items.test_illness_days import _illness
from tests.traen.plan_seed import seed_week
from tests.traen.wellness_fixtures import add_garmin_day
from traen.analytics.latest_readings import INSUFFICIENT, PROVISIONAL, RATED_SHOWN, Since, _illnesses, read_latest
from traen.analytics.wellness_view import get_wellness_view
from traen.db.context import use_athlete
from traen.db.models import (
    WellnessEvidenceTier,
    WellnessMetric,
    WellnessObservation,
    WellnessSourceKind,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.plan import items_read

pytestmark = pytest.mark.fail_closed

SUBJECT = "latest-readings@example.invalid"
TODAY = dt.date(2026, 12, 9)
CLOCK = dt.datetime(2026, 12, 9, 12, 0, tzinfo=dt.UTC)
FIRST = TODAY - dt.timedelta(days=27)


def _day(n: int) -> dt.date:
    return TODAY - dt.timedelta(days=n)


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _read(athlete):
    with use_athlete(athlete), open_session() as s:
        return read_latest(s, first=FIRST, today=TODAY)


def _nights(athlete, days, **values) -> None:
    """A worn day on each of ``days`` (days before today), ``values`` a callable of the day or a number."""
    with use_athlete(athlete), open_session() as s:
        for n in days:
            add_garmin_day(s, _day(n), **{k: v(n) if callable(v) else v for k, v in values.items()})


def _tsv(table: str) -> dict[str, dict[str, str]]:
    head, *rows = table.split("\n")
    columns = head.split("\t")
    return {cells[0]: dict(zip(columns, cells, strict=True)) for cells in (row.split("\t") for row in rows)}


def test_the_readings_are_the_wellness_tools_numbers_on_the_same_ill_days(athlete):
    """Ninety varied nights and an illness inside the references: every figure is the one the ``wellness`` tool
    serves, the references leaving the ill nights out as its do."""
    _nights(athlete, range(90, -1, -1), overnight_hrv=lambda n: 50 + (n * 7) % 13, resting_hr=lambda n: 45 + n % 4,
            sleep_min=lambda n: 400 + (n * 11) % 90)
    with use_athlete(athlete), open_session() as s:
        seed_item(s, "i_illlatest001", _illness("resolved", _day(20), _day(14)))
    latest = _read(athlete)
    tool = mcp_call(SUBJECT, "wellness", {}, clock=CLOCK)
    hrv, rows = tool["hrv_trend"], _tsv(tool["metrics"])
    newest = mcp_call(SUBJECT, "wellness", {"detail": True}, clock=CLOCK)["days"][0]
    assert newest["date"] == TODAY.isoformat()
    assert hrv["reference_ill_nights"] == 7  # the references did leave the ill nights out
    got = latest.readings["overnight_hrv"]
    assert (got.night.isoformat(), got.mean_7d, got.nights_7d, got.median_28d, got.nights_28d) == (
        hrv["as_of"], hrv["trend_7d_geomean_ms"], hrv["trend_7d_n"], hrv["reference_median_ms"], hrv["reference_n"])
    assert got.word == hrv["band"] and got.ill_28d == 7
    for metric, column in (("overnight_hrv", None), ("resting_hr", "resting_hr_bpm"),
                           ("sleep_duration", "sleep_duration_min")):
        got, band = latest.readings[metric], newest["baselines"][metric]
        assert (round(got.mean_3n, 1), got.nights_3n) == (band["rolling_3d_mean"], band["rolling_3d_n"]) == (
            band["rolling_3d_mean"], 3)
        if column is None:
            continue
        row = rows[column]
        assert got.night.isoformat() == row["date"] == TODAY.isoformat()
        assert round(got.mean_7d, 1) == float(row["roll7"])
        # The median the word is scored against: the 7-day mean's reference, not the night's chronic band.
        assert (round(got.median_28d, 2), got.nights_28d) == (band["rolling_7d_ref_median"], band["rolling_7d_ref_n"])
        assert got.word == band["deviation_rolling_7d"] == row["roll7_band"]
        # The ill nights that reference left out, as the detail counts them (absent when none).
        assert got.ill_28d == band["rolling_7d_ref_ill_nights"] == 7
    assert [span.id for span in latest.illnesses] == ["i_illlatest001"]


def test_four_of_seven_nights_read_insufficient(athlete):
    # Four nights in the last seven: no 7-day mean is scored, for HRV or on a band.
    _nights(athlete, [*range(40, 7, -1), 6, 4, 2, 0])
    latest = _read(athlete)
    assert {m: (r.nights_7d, r.word) for m, r in latest.readings.items()} == {
        "overnight_hrv": (4, "insufficient_data"), "resting_hr": (4, INSUFFICIENT), "sleep_duration": (4, INSUFFICIENT)}
    assert latest.readings["overnight_hrv"].mean_7d is None


def test_twenty_reference_nights_read_provisional(athlete):
    _nights(athlete, range(26, -1, -1))  # 7 trend nights and the 20 before them
    hrv = _read(athlete).readings["overnight_hrv"]
    assert (hrv.nights_7d, hrv.nights_28d, hrv.word) == (7, 20, "provisional")


@pytest.mark.parametrize(("nights", "word"), [(13, INSUFFICIENT), (14, f"normal {PROVISIONAL}"),
                                              (20, f"normal {PROVISIONAL}"), (21, "normal")])
def test_a_band_of_fewer_nights_than_a_full_reference_says_provisional_after_its_word(athlete, nights, word):
    """Resting HR and sleep on the view's ladder: a band from 14 nights, provisional to 20, as the HRV's
    reference reads; at 13 the view scores no word. The band is the 7-day mean's reference, the nights
    before its seven (WORKLOG D234), so the night's own chronic band, six nights longer, never decides."""
    _nights(athlete, range(nights + 6, -1, -1))
    latest = _read(athlete)
    for metric in ("resting_hr", "sleep_duration"):
        reading = latest.readings[metric]
        assert (reading.nights_7d, reading.nights_28d, reading.word) == (7, nights, word)


def test_the_last_three_nights_are_their_mean_and_hrvs_is_back_transformed_from_its_ln_values(athlete):
    """HRV 40, 50 and 60 ms on the last three nights read 49.3, their geometric mean (the view's
    ``rolling_3d_mean``), not 50 and not last night's 60; resting HR is their arithmetic mean (WORKLOG D234,
    E-S218)."""
    hrv = {2: 40.0, 1: 50.0, 0: 60.0}
    rhr = {2: 44.0, 1: 45.0, 0: 49.0}
    _nights(athlete, range(40, -1, -1), overnight_hrv=lambda n: hrv.get(n, 55.0), resting_hr=lambda n: rhr.get(n, 46.0))
    readings = _read(athlete).readings
    assert (round(readings["overnight_hrv"].mean_3n, 1), readings["overnight_hrv"].nights_3n) == (49.3, 3)
    assert (readings["resting_hr"].mean_3n, readings["resting_hr"].nights_3n) == (46.0, 3)


def test_a_night_missing_from_the_three_leaves_the_mean_of_the_two_and_their_count(athlete):
    """Last night and the one two before it worn, the night between not: the figure is the two nights' mean and
    says 2, so the dose never prints it as a 3-night mean."""
    _nights(athlete, [*range(40, 1, -1), 0], resting_hr=lambda n: 50.0 if n == 0 else 46.0)
    reading = _read(athlete).readings["resting_hr"]
    assert (reading.night, reading.mean_3n, reading.nights_3n) == (TODAY, 48.0, 2)


def test_garmins_seven_day_hrv_average_is_never_read(athlete):
    """Only Garmin's weekly average on file, no night: HRV reads none."""
    with use_athlete(athlete), open_session() as s:
        for n in range(30):
            s.add(WellnessObservation(
                date=_day(n), metric=WellnessMetric.HRV_7DAY_AVG, value=58.0, unit="ms", status=WellnessStatus.OBSERVED,
                source_kind=WellnessSourceKind.DIRECT_SENSOR_ESTIMATE,
                evidence_tier=WellnessEvidenceTier.PRIMARY_OBSERVED, quality={}, source_endpoint="test"))
    assert _read(athlete).readings == {"overnight_hrv": None, "resting_hr": None, "sleep_duration": None}


def test_the_newest_three_ratings_name_their_sport_the_linked_sessions_type_and_minutes(athlete):
    with use_athlete(athlete), open_session() as s:
        seed_week(week_yaml("2026-W50", [
            endurance_session(sport="run", day="mon", minutes=50, workout_type="tempo", sid="s_latestrun1"),
            strength_session(day="tue", minutes=20, workout_type="rehab", sid="s_latestreh1")]))
        for n, sport, minutes, link in ((9, SportType.RUN, 40, None), (6, SportType.SWIM, 45, None),
                                        (5, SportType.BIKE, 90, None), (4, SportType.RUN, 30, None),
                                        (2, SportType.RUN, 52, "s_latestrun1"),
                                        (1, SportType.STRENGTH, 22, "s_latestreh1")):
            add_activity(s, dt.datetime.combine(_day(n), dt.time(7), tzinfo=dt.UTC), sport=sport, minutes=minutes,
                         key=f"rated-{n}", workout_rpe=30 + n * 5, planned_session_id=link)
        add_activity(s, dt.datetime.combine(_day(0), dt.time(7), tzinfo=dt.UTC), minutes=20, key="unrated")
    rated = _read(athlete).rated
    assert len(rated) == RATED_SHOWN == 3
    assert [(r.day, r.sport, r.workout_type, r.minutes, r.rpe) for r in rated] == [
        (_day(1), "strength", "rehab", 22, 3.5), (_day(2), "run", "tempo", 52, 4.0), (_day(4), "run", None, 30, 5.0)]


def test_each_rating_carries_its_feel_resolved_as_everywhere(athlete):
    """The feel beside the RPE (WORKLOG D235): the record's over the watch's column, the column back on 1-5, none
    where neither holds one."""
    from traen.db.session_report_models import SessionReport

    with use_athlete(athlete), open_session() as s:
        recorded = add_activity(s, dt.datetime.combine(_day(3), dt.time(7), tzinfo=dt.UTC), minutes=40, key="feel-3",
                                workout_rpe=40, feel=100)
        s.add(SessionReport(raw_activity_id=recorded.raw_activity_id, session_rpe=6, feel=2, source="dashboard"))
        add_activity(s, dt.datetime.combine(_day(2), dt.time(7), tzinfo=dt.UTC), minutes=40, key="feel-2",
                     workout_rpe=30, feel=75)
        add_activity(s, dt.datetime.combine(_day(1), dt.time(7), tzinfo=dt.UTC), minutes=40, key="feel-1",
                     workout_rpe=20)
    assert [(r.day, r.rpe, r.feel) for r in _read(athlete).rated] == [
        (_day(1), 2.0, None), (_day(2), 3.0, 4), (_day(3), 6.0, 2)]


def test_the_illnesses_open_or_in_the_28_days_and_none_before(athlete):
    with use_athlete(athlete), open_session() as s:
        seed_item(s, "i_illopen00001", _illness("active", _day(3)))
        seed_item(s, "i_illclosed001", _illness("resolved", _day(30), _day(26)))
        seed_item(s, "i_illbefore001", _illness("resolved", _day(40), _day(29)))
    latest = _read(athlete)
    assert [(span.id, span.is_open) for span in latest.illnesses] == [
        ("i_illclosed001", False), ("i_illopen00001", True)]


def test_the_listing_is_the_28_days_to_today_while_the_references_leave_out_the_nights_of_the_reach(athlete):
    """The window's first day is in, the day before it out; an illness there lies only in the references'
    reach, so its nights are left out of them, but it is not listed."""
    with use_athlete(athlete), open_session() as s:
        seed_item(s, "i_illedge00001", _illness("resolved", _day(30), FIRST))
        seed_item(s, "i_illreach0001", _illness("resolved", _day(34), FIRST - dt.timedelta(days=1)))
        seed_item(s, "i_illwords0001", _illness("resolved", "about a month ago", "not stated"))
        reach = FIRST - dt.timedelta(days=60)
        listed, ill = _illnesses(s, FIRST, reach, TODAY)
    assert [span.id for span in listed] == ["i_illedge00001"]
    assert sorted(ill) == [_day(n) for n in range(34, 26, -1)]
    assert _read(athlete).illnesses == listed


def test_a_role_that_cannot_read_the_plan_store_reads_no_illness_and_the_bands_count_every_night(athlete, monkeypatch):
    """The last ten nights ill and high: read, the band reaches past them; not read, it counts them, as the
    ``wellness`` view does when no ill days are handed in."""
    _nights(athlete, range(60, -1, -1), resting_hr=lambda n: 60 if n <= 10 else 45 + n % 4)
    with use_athlete(athlete), open_session() as s:
        seed_item(s, "i_illopen00002", _illness("active", _day(10)))
        unread = get_wellness_view(s, metrics=["resting_hr"], today=TODAY).days[-1].baselines["resting_hr"]
    read = _read(athlete).readings["resting_hr"]
    monkeypatch.setattr(items_read, "items_readable", lambda session: False)
    latest = _read(athlete)
    assert latest.illnesses is None
    assert latest.readings["resting_hr"].median_28d == unread.rolling_7d_ref_median
    assert read.median_28d == 46.5 != unread.rolling_7d_ref_median


def test_a_closed_illness_carries_the_days_from_its_last_day_and_the_activities_recorded_after_it(athlete):
    """WORKLOG D237: an activity on the last ill day is not after it; today's is. An open illness carries none."""
    with use_athlete(athlete), open_session() as s:
        seed_item(s, "i_illsince0001", _illness("resolved", _day(9), _day(4)))
        seed_item(s, "i_illopen00003", _illness("active", _day(1)))
        for n in (5, 4, 3, 1, 0):
            add_activity(s, dt.datetime.combine(_day(n), dt.time(7), tzinfo=dt.UTC), minutes=30, key=f"since-{n}")
    latest = _read(athlete)
    assert [span.id for span in latest.illnesses] == ["i_illsince0001", "i_illopen00003"]
    assert latest.since == {"i_illsince0001": Since(days=4, activities=3)}


def test_the_evening_before_the_newest_night_is_named_when_it_ended_late(athlete):
    """The readings' newest night is today's; the evening before it a ride ending 21:30, within 4 h of the 22:00
    the nights start at (``evening_finish``); one ending 17:00 is not named. On a UTC calendar."""
    from traen.timezone import use_athlete_zone

    _nights(athlete, range(30, -1, -1), sleep_min=420.0, awake_min=30.0)
    with use_athlete(athlete), use_athlete_zone(dt.UTC), open_session() as s:
        add_activity(s, dt.datetime.combine(_day(1), dt.time(15), tzinfo=dt.UTC), sport=SportType.BIKE,
                     minutes=120, key="early-ride")
        assert read_latest(s, first=FIRST, today=TODAY).evening is None
        add_activity(s, dt.datetime.combine(_day(1), dt.time(20), tzinfo=dt.UTC), sport=SportType.BIKE,
                     minutes=90, key="late-ride")
        latest = read_latest(s, first=FIRST, today=TODAY)
    evening = latest.evening
    assert evening is not None and evening.late and evening.onset_clock() == "22:00"
    assert evening.finish is not None and (evening.finish.activity_key, evening.finish.day) == ("late-ride", _day(1))
