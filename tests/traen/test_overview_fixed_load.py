"""The overview's fixed yardstick: one hour at today's threshold is 100 in every sport,
whatever the session's stored scoring was — and a session it cannot re-score keeps its
stored load rather than being invented."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from traen.analytics.overview.fixed_load import FixedYardstick, fixed_load, rescore
from traen.db.models import ActivityResult
from traen.enums import LoadBasis, SportType
from traen.swim_load import swim_load

YARD = FixedYardstick(ftp_w=290.0, threshold_speed=1000.0 / 255.0)
START = dt.datetime(2026, 9, 1, 8, 0, tzinfo=dt.timezone.utc)


def _session(sport: SportType, **fields) -> ActivityResult:
    return ActivityResult(sport_type=sport, started_at=START, generated_by="test", **fields)


def test_an_hour_at_ftp_is_100_and_the_ride_scales_with_np_squared():
    assert rescore(_session(SportType.BIKE, duration_minutes=60, weighted_power=290), YARD) == pytest.approx(100.0)
    half_hour_easy = _session(SportType.BIKE, duration_minutes=30, weighted_power=145, avg_power=140)
    assert rescore(half_hour_easy, YARD) == pytest.approx(0.5 * 0.25 * 100.0)


def test_a_ride_without_power_is_not_re_scored():
    assert rescore(_session(SportType.BIKE, duration_minutes=60, avg_hr=140), YARD) is None


def test_a_run_reads_its_speed_histogram_and_leaves_standing_out():
    # An hour in the 3.9 m/s bin (its middle, 3.95 m/s, against a 3.92 m/s threshold)
    # and ten minutes standing, which count for nothing.
    histogram = {"metric": "speed", "unit": "m/s", "bin_width": 0.1, "bins": {"3.9": 3600, "<1.0": 600}}
    run = _session(SportType.RUN, duration_minutes=70, distance_km=14.1, intensity_histogram=histogram)
    assert rescore(run, YARD) == pytest.approx(100.0 * (3.95 / (1000.0 / 255.0)) ** 2)


def test_a_run_without_a_histogram_falls_back_to_its_average_speed():
    speed = 0.8 * 1000.0 / 255.0
    run = _session(SportType.RUN, duration_minutes=60, moving_duration_s=3600.0, distance_km=speed * 3.6)
    assert rescore(run, YARD) == pytest.approx(64.0)


def test_a_swim_keeps_its_stored_load_whatever_its_pace():
    for km in (4.2, 1.2):
        swim = _session(SportType.SWIM, duration_minutes=60, distance_km=km, load_score=swim_load(3600.0))
        assert rescore(swim, YARD) is None


def test_a_flat_swim_counts_as_on_the_yardstick():
    """Minutes times one constant is the same scale in every year, so the coverage share counts it;
    a ride without power, or a swim still stored on the retired pace rule, stays outside it."""
    flat = _session(SportType.SWIM, id=1, duration_minutes=60, load_score=swim_load(3600.0),
                    load_basis=LoadBasis.DURATION)
    retired = _session(SportType.SWIM, id=2, duration_minutes=60, load_score=70.0, load_basis=LoadBasis.CSS)
    ride = _session(SportType.BIKE, id=3, duration_minutes=60, load_score=42.0, load_basis=LoadBasis.DURATION)
    powered = _session(SportType.BIKE, id=4, duration_minutes=60, weighted_power=290, load_score=90.0)
    anchors = {"ftp": SimpleNamespace(value=290.0), "css": SimpleNamespace(value=1.2)}
    data = SimpleNamespace(activities=[flat, retired, ride, powered], load_anchors=anchors, today=START.date())
    fixed = fixed_load(data, None)
    assert fixed.load_of[1] == swim_load(3600.0) and fixed.load_of[2] == 70.0
    assert fixed.on_yardstick == {1, 4}


def test_strength_and_other_sports_keep_their_stored_load():
    assert rescore(_session(SportType.STRENGTH, duration_minutes=40, load_score=17.0), YARD) is None
    assert rescore(_session(SportType.OTHER, duration_minutes=60, load_score=20.0), YARD) is None


def test_no_anchor_means_no_re_score():
    bare = FixedYardstick()
    assert rescore(_session(SportType.BIKE, duration_minutes=60, weighted_power=290), bare) is None
    assert rescore(_session(SportType.RUN, duration_minutes=60, distance_km=12.0), bare) is None
