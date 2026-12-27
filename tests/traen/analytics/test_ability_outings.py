"""The rides the power curve reads from the store (D310). Every value here is invented."""

from __future__ import annotations

import datetime as dt
import math

import pytest

from tests.traen.pages.dashboard.stats_seed import CPH, add_activity
from traen.analytics.ability_curve import BIKE, RUN, AbilityCurve, Outing
from traen.analytics.ability_outings import all_out_efforts, best_means, best_speeds, read_outings, settled_ftp
from traen.db.models import ATHLETE_FLAGGED, ActivityStream, PeakEffort, RawActivity
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.schemas.streams import StreamPayload, encode_stream
from traen.tss import curve_load

DAY = dt.date(2030, 3, 4)


def _outing(s, sport: SportType, day: dt.date, peaks: list[dict], said: dict | None, channels: dict, **fields):
    row = add_activity(s, day, sport=sport, minutes=60, km=None, key=f"{sport.value}-{day}", **fields)
    when = dt.datetime.combine(day, dt.time(9), tzinfo=CPH)
    s.add_all([PeakEffort(activity_result_id=row.id, sport_type=sport, recorded_at=when, **peak) for peak in peaks])
    if said:
        s.add(SessionReport(raw_activity_id=row.raw_activity_id, source="dashboard", **said))
    if channels:
        s.add(ActivityStream(activity_result_id=row.id, step_s=10, start_ts=when,
                             payload=encode_stream(StreamPayload(step_s=10, channels=channels))))
    s.flush()
    return row


def _ride(s, day: dt.date, peaks: dict[int, float], *, said: dict | None = None, power=None, **fields):
    _outing(s, SportType.BIKE, day, [dict(effort_type="power", duration_seconds=n, value=w) for n, w in peaks.items()],
            said, {"power": power} if power else {}, **fields)


def _run(s, day: dt.date, times: dict[float, float], *, said: dict | None = None, speed=None, kind="running", **fields):
    row = _outing(s, SportType.RUN, day, [dict(effort_type="pace", distance_meters=m, value=t)
                                          for m, t in times.items()], said, {"speed": speed} if speed else {}, **fields)
    s.get(RawActivity, row.raw_activity_id).raw_data = {"activityType": {"typeKey": kind}}


def _rides(sport: SportType = SportType.BIKE):
    with open_session() as s:
        return {r.day: r for r in read_outings(s, sport)}


def test_an_all_out_ride_is_read_at_the_durations_between_twenty_minutes_and_an_hour():
    """A 50-minute climb would otherwise count as its best 20 minutes."""
    climb = [100.0] * 30 + [250.0] * 300 + [100.0] * 30
    with open_session() as s:
        _ride(s, DAY, {1200: 250.0, 3600: 225.0}, said={"effort_label": "all_out", "fresh": True}, power=climb)
        _ride(s, DAY + dt.timedelta(1), {1200: 250.0}, said={"session_rpe": 9}, power=climb)
    rides = _rides()
    assert rides[DAY].all_out and rides[DAY].rested
    assert rides[DAY].bests == {600: 250.0, 900: 250.0, 1200: 250.0, 1800: 250.0, 2400: 250.0, 3000: 250.0, 3600: 225.0}
    other = rides[DAY + dt.timedelta(1)]
    assert (other.all_out, other.bests) == (False, {1200: 250.0})


def test_a_race_with_nothing_left_was_all_out_and_a_hard_ride_with_minutes_left_was_not():
    with open_session() as s:
        _ride(s, DAY, {1200: 250.0}, said={"effort_label": "race", "minutes_in_reserve": 0})
        _ride(s, DAY + dt.timedelta(1), {1200: 250.0}, said={"effort_label": "hard", "minutes_in_reserve": 5})
    assert [(r.all_out, r.pushed) for r in _rides().values()] == [(True, True), (False, True)]


def test_a_recording_with_an_artefact_or_flagged_brings_its_day_and_no_power():
    with open_session() as s:
        _ride(s, DAY, {1200: 200.0}, anomalies=["power_spikes"])
        _ride(s, DAY + dt.timedelta(1), {1200: 200.0}, anomalies=[ATHLETE_FLAGGED])
        _ride(s, DAY + dt.timedelta(2), {1200: 200.0}, anomalies=["hr_dropouts"])
        _ride(s, DAY + dt.timedelta(3), {})
    assert [r.bests for r in _rides().values()] == [{}, {}, {1200: 200.0}, {}]


def test_a_stop_counts_as_time_with_no_power():
    assert best_means([300.0] * 60 + [None] * 30 + [300.0] * 60, 10, (600, 900, 1800)) == {600: 300.0, 900: 200.0}


def test_a_run_is_read_in_speed_by_distance_and_an_all_out_one_between_the_stored_ones():
    steady = [4.0] * 20 + [5.0] * 100 + [None] * 3 + [4.0] * 20  # 5 km of 5 m/s in the middle, then a stop
    race = [4.0] * 249  # a 10 km race, summed as 9.96
    with open_session() as s:
        _run(s, DAY, {3000: 600.0, 5000: 1000.0}, said={"effort_label": "all_out"}, speed=steady)
        _run(s, DAY + dt.timedelta(1), {5000: 1250.0}, speed=steady)
        _ride(s, DAY + dt.timedelta(2), {1200: 200.0})
        _run(s, DAY + dt.timedelta(3), {5000: 1250.0}, said={"effort_label": "all_out"}, speed=race)
    runs = _rides(SportType.RUN)
    assert max(runs.pop(DAY + dt.timedelta(3)).bests) == 8000
    assert runs[DAY].bests == dict.fromkeys((2000, 2400, 2700, 3000, 4000, 5000), 5.0)
    assert [r.bests for r in runs.values()][1:] == [{5000: 4.0}]


def test_a_run_whose_speed_is_no_measurement_brings_its_day_alone():
    with open_session() as s:
        _run(s, DAY, {5000: 1250.0}, kind="treadmill_running")
        _run(s, DAY + dt.timedelta(1), {5000: 1250.0}, max_speed_ms=14.0)
        _run(s, DAY + dt.timedelta(2), {5000: 700.0, 3000: 700.0})  # faster than the world record over 5 km
        _run(s, DAY + dt.timedelta(3), {5000: 1250.0}, anomalies=[ATHLETE_FLAGGED])
        _run(s, DAY + dt.timedelta(4), {5000: 1250.0}, kind="trail_running")
        _run(s, DAY + dt.timedelta(5), {5000: 666.0}, said={"effort_label": "all_out"}, speed=[7.5] * 80)  # a ride
    assert [r.bests for r in _rides(SportType.RUN).values()] == [{}, {}, {3000: pytest.approx(3000 / 700)}, {}, {}, {}]


def test_a_twelve_minute_test_short_of_three_kilometres_is_read_without_its_jogging():
    """2.5 km in the twelve minutes: the best 3 km of the recording has the jog around the test in it (E-S296)."""
    test = 2500 / 720
    with open_session() as s:
        _run(s, DAY, {3000: 1000.0}, said={"effort_label": "all_out"}, speed=[2.2] * 60 + [test] * 72 + [2.2] * 60)
    [run] = _rides(SportType.RUN).values()
    five = AbilityCurve([run], RUN).on(DAY + dt.timedelta(1), [5000])[0].value
    assert five == pytest.approx(test * (5000 / 2500) ** -0.06, rel=0.01)


def _efforts(sport: SportType) -> list[tuple[float, float]]:
    with open_session() as s:
        return [(size, value) for _, size, value in all_out_efforts(s, sport)]


@pytest.mark.parametrize("minutes", [2, 4, 8, 20, 50, 90, 120, 300])
def test_an_all_out_ride_has_the_length_it_was_all_out_for(minutes):
    """E-S307: a 2-hour race read as its best hour stood 6 % under what the rider holds for one. One longer than any
    size read is left out, since where it ended nobody knows."""
    watts = 260 * math.exp(BIKE.share(minutes * 60))
    ride = [150.0] * 120 + [watts] * (minutes * 6) + [110.0] * 60
    stored = {s: w for s, w in best_means(ride, 10, (60, 180, 300, 720, 1200, 3600)).items()}
    with open_session() as s:
        _ride(s, DAY, stored, said={"effort_label": "all_out"}, power=ride)
    assert _efforts(SportType.BIKE) == ([] if minutes == 300 else [(minutes * 60, pytest.approx(watts))])


def test_a_test_after_five_hard_minutes_is_read_as_the_test():
    ride = [150.0] * 120 + [300.0] * 30 + [130.0] * 60 + [260.0] * 120 + [110.0] * 60
    with open_session() as s:
        _ride(s, DAY, {300: 300.0, 1200: 260.0}, said={"effort_label": "all_out"}, power=ride)
    assert _efforts(SportType.BIKE) == [(1200, 260.0)]


@pytest.mark.parametrize(("sport", "stored", "size"), [
    (SportType.BIKE, {30: 560.0, 60: 370.0}, None),  # half a minute, then easy
    (SportType.BIKE, {30: 480.0, 60: 440.0}, 60),
    (SportType.RUN, {400: 64.0, 800: 190.0}, None),  # 400 m, then a jog
    (SportType.RUN, {400: 72.0, 800: 148.0}, 800),
])
def test_an_effort_over_before_the_shortest_size_is_not_read_as_it(sport, stored, size):
    """E-S307: half a minute all out stood 18 % under what the rider holds for a minute."""
    with open_session() as s:
        (_ride if sport == SportType.BIKE else _run)(s, DAY, stored, said={"effort_label": "all_out"})
    assert [found for found, _ in _efforts(sport)] == ([size] if size else [])


def test_an_even_marathon_is_a_marathon():
    speed = 4.5 * math.exp(RUN.share(42195))
    with open_session() as s:
        _run(s, DAY, {5000: 5000 / speed, 10000: 10000 / speed}, said={"effort_label": "race", "minutes_in_reserve": 0},
             speed=[speed] * math.ceil(42400 / speed / 10))
    assert _efforts(SportType.RUN) == [(42195, pytest.approx(speed))]


def test_a_best_speed_is_read_inside_a_step_and_across_a_stop():
    assert best_speeds([5.0] * 30, 10, (1000, 1010, 1600)) == {1000: pytest.approx(5.0), 1010: pytest.approx(5.0)}
    stopped = best_speeds([5.0] * 10 + [None] * 5 + [5.0] * 10, 10, (400, 1000))
    assert stopped == {400: pytest.approx(5.0), 1000: pytest.approx(1000 / 250)}


def test_an_hour_at_the_settled_ftp_is_a_hundred_on_the_twenty_minute_tests_scale():
    """Two equal efforts, so the day between them reads that power: 0.95 of it is the FTP (D311)."""
    curve = AbilityCurve([Outing(DAY + dt.timedelta(n), {1200: 280.0}, all_out=True) for n in (0, 200)])
    ftp = settled_ftp(curve, DAY + dt.timedelta(100))
    assert ftp == pytest.approx(266.0)
    assert curve_load(3600, 266, ftp) == 100.0
    assert settled_ftp(curve, DAY + dt.timedelta(200)) is None
