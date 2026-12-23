"""Where the athlete's own heart-rate range is given on a planned ride, and where it stays silent (WORKLOG D307)."""

from __future__ import annotations

import datetime as dt
import random

import pytest

from traen.analytics.response import expected as E
from traen.analytics.response import own_hr, personal
from traen.analytics.response.own_hr import OwnHr, band_of, fit_own_hr
from traen.analytics.response.personal import Anchors, Effort, Observed

RIDER = Anchors(lthr=165.0, output=250.0, resting=50.0)
DAY = dt.date(2030, 6, 1)
Z2 = band_of("bike", 162.5, 250.0)
HOUR = {"written": None, "start_s": 600.0, "hardest": 0.55, "day": DAY, "ftp": 250.0, "lthr": 165.0}


def _rides(count: int, *, indoor: bool = True, spread: float = 3.0, seed: int = 4) -> list[Observed]:
    """Every third day's hour in zone 2, 5 bpm under the thresholds' line."""
    rng = random.Random(seed)
    out = []
    for k in range(count, 0, -1):
        day, output = DAY - dt.timedelta(days=3 * k), rng.uniform(145, 185)
        effort = Effort(output=output, session_minutes=30.0, bout_minutes=30.0, indoor=indoor)
        out.append(Observed(session=str(day), day=day, effort=effort,
                            hr=RIDER.line(output) - 5.0 + rng.gauss(0, spread)))
    return out


def _own(rides: list[Observed]) -> OwnHr | None:
    return fit_own_hr(rides, DAY, RIDER, [o.day for o in rides], replay_from=DAY - dt.timedelta(days=180))


@pytest.fixture(scope="module")
def own() -> OwnHr:
    return _own(_rides(30))


def test_an_hour_in_zone_two_gets_the_range_the_backtest_scored(own):
    """The zone's outputs pooled at the bout's planned place, indoors: what ``backtest.score_day`` judges."""
    hr = own.expected(Z2, 3600.0, **HOUR)
    # 10 minutes in, the middle of what is judged (from minute 3) is 31.5 minutes into the bout.
    effort = Effort(output=0.0, session_minutes=41.5, bout_minutes=31.5, indoor=True)
    low, high = personal.pooled(personal.across_zone(own.line, effort, Z2.lower * 250.0, Z2.upper * 250.0))
    assert (hr.low_bpm, hr.high_bpm, hr.drift_high_bpm) == (round(low), round(high), round(high))
    assert (hr.basis, hr.zone, hr.lthr_bpm) == ("own_rides_indoors", "Z2", 165.0)
    assert hr.low_bpm < RIDER.line(162.5) - 5.0 < hr.high_bpm


@pytest.mark.parametrize("bout", [
    {"seconds": own_hr.LONGEST_BOUT_S + 60, "start_s": 0.0},
    {"seconds": 3600.0, "start_s": own_hr.LATEST_END_S - 3540.0},
    {"seconds": 3600.0, "day": DAY + dt.timedelta(days=own_hr.FURTHEST_AHEAD_DAYS + 1)},
    {"seconds": 3600.0, "band": band_of("bike", 215.0, 250.0)},
    {"seconds": 3600.0, "hardest": 0.9},
    {"seconds": 3600.0, "written": 0.57},
    {"seconds": 3600.0, "written": 0.74},
])
def test_no_range_beyond_what_was_tested(own, bout):
    bout = {"band": Z2, **HOUR, **bout}
    assert own.expected(bout.pop("band"), bout.pop("seconds"), **bout) is None


def test_the_last_minute_and_day_tested_still_get_one(own):
    last = DAY + dt.timedelta(days=own_hr.FURTHEST_AHEAD_DAYS)
    assert own.expected(Z2, own_hr.LONGEST_BOUT_S, **{**HOUR, "start_s": 0.0, "day": last})
    assert own.expected(Z2, 3600.0, **{**HOUR, "start_s": own_hr.LATEST_END_S - 3600.0})
    for share in own_hr.WRITTEN:
        assert own.expected(Z2, 3600.0, **{**HOUR, "written": share}) == own.expected(Z2, 3600.0, **HOUR)


def test_a_ride_further_ahead_gets_the_range_a_fit_for_that_day_would_give(own):
    """The level wanders on from the day the line is for, and no further back than it: a session that was due today
    reads the line as it is."""
    later = DAY + dt.timedelta(days=10)
    rides = _rides(30)
    then = fit_own_hr(rides, later, RIDER, [*(o.day for o in rides), DAY], replay_from=later)
    near, far = own.expected(Z2, 3600.0, **HOUR), own.expected(Z2, 3600.0, **{**HOUR, "day": later})
    refitted = then.expected(Z2, 3600.0, **{**HOUR, "day": later})
    assert far.high_bpm - far.low_bpm > near.high_bpm - near.low_bpm
    assert (far.low_bpm, far.high_bpm) == pytest.approx((refitted.low_bpm, refitted.high_bpm), abs=1)
    assert own.expected(Z2, 3600.0, **{**HOUR, "day": DAY - dt.timedelta(days=1)}) == near


def test_a_line_passes_only_on_the_athletes_own_indoor_rides():
    held = _own(_rides(30))
    assert held.passes and held.judged == held.judged_rides == 27  # the first three rides are what a line needs
    assert held.held / held.judged >= 0.7
    outdoors = _own(_rides(30, indoor=False))
    assert outdoors.judged == 0 and not outdoors.passes
    assert not _own(_rides(9)).passes  # six judged
    assert _own(_rides(2)) is None


def test_a_line_that_misses_the_athlete_does_not_pass():
    """Heart rate that climbs 8 bpm a ride, faster than any level wanders: the line lags behind every one."""
    line = _own([Observed(o.session, o.day, o.effort, o.hr + 8.0 * k) for k, o in enumerate(_rides(17, spread=0.5))])
    assert line.judged >= E.COVERAGE_MIN_BOUTS and line.held / line.judged < E.COVERAGE_BAR and not line.passes


def test_a_replayed_ride_is_forecast_from_the_days_before_it():
    """The last ride far off the line is a miss, and the rides before it are judged as if it had not been."""
    rides = _rides(30)
    last = rides[-1]
    judged = own_hr.replayed(rides, RIDER, [o.day for o in rides], first=rides[0].day, last=DAY)
    off = [*rides[:-1], Observed(last.session, last.day, last.effort, last.hr + 60.0)]
    again = own_hr.replayed(off, RIDER, [o.day for o in rides], first=rides[0].day, last=DAY)
    assert again[:-1] == judged[:-1] and again[-1] == (last.session, False)


# ── after the ride ───────────────────────────────────────────────────────────


def test_the_own_range_is_not_widened_again_after_the_ride(own):
    hr = own.expected(Z2, 3600.0, **HOUR)
    beats = [float(hr.high_bpm + 1)] * 720
    ridden = E.score_hr(hr, beats, 5, 0.0, 3600.0)
    assert (ridden.verdict, ridden.expected_low_bpm, ridden.expected_high_bpm) == ("above", hr.low_bpm, hr.high_bpm)
    assert ridden.basis == "own_rides_indoors"
    unlike = E.score_hr(hr, beats, 5, 0.0, 3600.0, unlike="the recording is flagged")
    assert (unlike.verdict, unlike.reason) == ("not_comparable", "the recording is flagged")


@pytest.mark.parametrize(("ride", "why"), [
    ({}, None),
    ({"indoor": False}, "the expected range is for riding indoors"),
    ({"wrist": True}, "heart rate from the wrist sensor"),
    ({"flagged": True}, "the recording is flagged"),
    ({"faults": [(3000.0, 3700.0)]}, "a heart-rate fault in the recording"),
    ({"faults": [(0.0, 600.0)]}, None),  # over before the bout began
    ({"end_s": 600.0 + own_hr.LONGEST_BOUT_S + 60}, "ridden longer than the expected range was tested on"),
    ({"start_s": own_hr.LATEST_END_S - 1800.0, "end_s": own_hr.LATEST_END_S + 60},
     "ridden longer than the expected range was tested on"),
])
def test_a_ride_the_line_was_not_fitted_to_or_tested_on_is_not_compared(ride, why):
    as_planned = {"start_s": 600.0, "end_s": 4200.0, "indoor": True, "wrist": False, "flagged": False, "faults": []}
    ride = {**as_planned, **ride}
    assert own_hr.why_not_compared(ride.pop("start_s"), ride.pop("end_s"), **ride) == why
