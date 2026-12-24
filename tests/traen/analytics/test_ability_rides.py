"""The rides the power curve reads from the store (D310). Every value here is invented."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.pages.dashboard.stats_seed import CPH, add_activity
from traen.analytics.ability_curve import AbilityCurve, Ride
from traen.analytics.ability_rides import best_means, read_rides, settled_ftp
from traen.db.models import ATHLETE_FLAGGED, ActivityStream, PeakEffort
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.schemas.streams import StreamPayload, encode_stream
from traen.tss import curve_load

DAY = dt.date(2030, 3, 4)


def _ride(s, day: dt.date, peaks: dict[int, float], *, said: dict | None = None, power=None, **fields):
    row = add_activity(s, day, sport=SportType.BIKE, minutes=60, km=None, key=f"ride-{day}", **fields)
    when = dt.datetime.combine(day, dt.time(9), tzinfo=CPH)
    s.add_all([PeakEffort(activity_result_id=row.id, sport_type=SportType.BIKE, effort_type="power",
                          duration_seconds=n, value=w, recorded_at=when) for n, w in peaks.items()])
    if said:
        s.add(SessionReport(raw_activity_id=row.raw_activity_id, source="dashboard", **said))
    if power:
        s.add(ActivityStream(activity_result_id=row.id, step_s=10, start_ts=when,
                             payload=encode_stream(StreamPayload(step_s=10, channels={"power": power}))))
    s.flush()


def _rides():
    with open_session() as s:
        return {r.day: r for r in read_rides(s)}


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


def test_an_hour_at_the_settled_ftp_is_a_hundred_on_the_twenty_minute_tests_scale():
    """Two equal efforts, so the day between them reads that power: 0.95 of it is the FTP (D311)."""
    curve = AbilityCurve([Ride(DAY + dt.timedelta(n), {1200: 280.0}, all_out=True) for n in (0, 200)])
    ftp = settled_ftp(curve, DAY + dt.timedelta(100))
    assert ftp == pytest.approx(266.0)
    assert curve_load(3600, 266, ftp) == 100.0
    assert settled_ftp(curve, DAY + dt.timedelta(200)) is None
