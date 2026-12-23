"""The power curve (D309): what moves the estimate and what never does. Every value here is invented."""

from __future__ import annotations

import datetime as dt
import math

import pytest

from traen.analytics.ability_curve import REFERENCE, AbilityCurve, Ride, share

START = dt.date(2030, 1, 1)


def _day(n: int) -> dt.date:
    return START + dt.timedelta(days=n)


def _ride(n: int, watts: float, effort: str | None = None, *, seconds: int = REFERENCE, **said) -> Ride:
    return Ride(_day(n), {seconds: watts}, effort, **said)


def _easy(*days: int, watts: float = 200.0) -> list[Ride]:
    return [_ride(n, watts) for n in days]


def _now(rides: list[Ride], n: int, seconds: int = REFERENCE) -> float:
    return AbilityCurve(rides).on(_day(n), [seconds])[0].watts


#: Two tests a quarter apart, each 25 % above the training of the four weeks before it.
TESTED = [*_easy(0, 5, 12, 80, 90, 95), _ride(20, 250, "all_out"), _ride(100, 250, "all_out")]


def test_no_curve_before_the_first_all_out_effort_or_long_after_the_last_ride():
    assert AbilityCurve(_easy(0, 5, 12)).on(_day(13), [REFERENCE]) == []
    assert AbilityCurve([*_easy(0), _ride(1, 600, "all_out", seconds=60)]).on(_day(5), [REFERENCE]) == []
    assert AbilityCurve(TESTED).on(_day(100 + 91), [REFERENCE]) == []


def test_only_the_days_before_count():
    curve = AbilityCurve([*TESTED, _ride(130, 400, "all_out")])
    assert curve.on(_day(130), [REFERENCE]) == AbilityCurve(TESTED).on(_day(130), [REFERENCE])


def test_the_level_is_the_plain_mean_of_effort_own_average_and_training_with_the_own_margin():
    rides = [*TESTED, _ride(190, 270, "all_out"), *_easy(170, watts=200), *_easy(230, watts=220)]
    margins = sorted(math.log(w / 200) for w in (250, 250, 270))
    parts = [math.log(270), math.log(250) * 2 / 3 + math.log(270) / 3, math.log(220) + margins[1]]
    assert math.log(_now(rides, 240)) == pytest.approx(sum(parts) / 3)


def test_easy_rides_and_targets_that_were_hit_never_lower_it():
    """Low zones must not feed themselves: only the best of four weeks is read."""
    trained = [*TESTED, *_easy(110)]
    more = [*trained, *[_ride(n, 120 + n % 7) for n in range(111, 130)]]
    assert _now(more, 131) == pytest.approx(_now(trained, 131))


def test_a_month_of_easy_riding_takes_a_third_of_its_fall():
    held = _now([*TESTED, *_easy(120)], 135)
    eased = _now([*TESTED, *_easy(120, watts=160)], 135)
    assert math.log(eased / held) == pytest.approx(math.log(160 / 200) / 3)


@pytest.mark.parametrize("effort", ["race", "hard", "all_out"])
def test_a_pushed_session_is_a_floor_for_four_weeks(effort):
    rides = [*TESTED, *_easy(120), _ride(125, 280, effort)]
    assert _now(rides, 126) == pytest.approx(280)
    assert _now(rides, 125 + 29) < 280


def test_the_same_ride_unlabelled_is_training_not_a_floor():
    assert _now([*TESTED, *_easy(120), _ride(125, 215)], 126) < _now([*TESTED, _ride(125, 280, "hard")], 126)


def test_an_effort_below_the_curve_counts_half_unless_it_was_started_rested():
    base = [*TESTED, *_easy(120)]
    tired, rested = (_now([*base, _ride(125, 220, "all_out", fresh=fresh)], 160) for fresh in (None, True))
    assert rested < tired < _now(base, 126)


def test_a_better_effort_never_lowers_the_curve_the_next_day():
    """The effort before was far above: averaging alone would have let a test over the estimate pull it down."""
    rides = [*_easy(0, 5, 90, 100, watts=200), _ride(10, 300, "all_out"), _ride(110, 290, "all_out"),
             *_easy(300, 310, watts=150)]
    before = _now(rides, 320)
    assert _now([*rides, _ride(320, before + 3, "all_out")], 321) >= before


def test_a_short_effort_shapes_its_own_end_only():
    rides = [*TESTED, *_easy(120), _ride(125, 250 * 1.7 * 1.2, "all_out", seconds=60)]
    plain = [*TESTED, *_easy(120)]
    assert _now(rides, 126) == pytest.approx(_now(plain, 126))
    assert _now(rides, 126, 3600) == pytest.approx(_now(plain, 126, 3600))
    lift = {s: _now(rides, 126, s) / _now(plain, 126, s) for s in (30, 60, 300)}
    assert 1.1 < lift[60] < 1.2
    assert 1 < lift[300] < lift[60]


def test_an_effort_far_from_the_usual_shape_is_read_at_its_own_duration():
    climb = 250 * math.exp(share(3000))
    ride = Ride(_day(20), {600: climb * 1.02, REFERENCE: climb * 1.01, 3000: climb}, "all_out")
    assert _now([*_easy(0, 5, 12), ride], 50) == pytest.approx(250, rel=0.001)


def test_the_range_widens_with_time_and_away_from_what_was_tested_and_narrows_with_a_good_record():
    def width(rides, n, seconds=REFERENCE):
        e = AbilityCurve(rides).on(_day(n), [seconds])[0]
        assert e.low < e.watts < e.high
        return math.log(e.high / e.low)

    kept = [*TESTED, *_easy(*range(120, 420, 20))]
    assert width(kept, 110) < width(kept, 400)
    assert width(kept, 110) < width(kept, 110, 3600) < width(kept, 110, 5)
    assert width([*kept, *[_ride(n, 250, "all_out") for n in (130, 170, 210, 250)]], 400) < width(kept, 400)


def test_the_record_judges_each_effort_on_its_morning_against_the_effort_before():
    curve = AbilityCurve([*TESTED, *_easy(120), _ride(130, 252, "all_out"), *_easy(150), _ride(160, 400, "all_out")])
    assert [(j.day, j.latest) for j in curve.judged] == [
        (_day(100), pytest.approx(250)), (_day(130), pytest.approx(250)), (_day(160), pytest.approx(252))]
    assert [j.inside for j in curve.judged] == [True, True, False]
    assert not any(j.closer for j in curve.judged[:1])


def test_the_shares_fall_with_duration():
    shares = [share(s) for s in (5, 20, 60, 240, 600, 1200, 2400, 3600)]
    assert shares == sorted(shares, reverse=True) and share(REFERENCE) == 0
