"""The power curve (D310): what moves the estimate and what never does. Every value here is invented."""

from __future__ import annotations

import datetime as dt
import math

import pytest

from traen.analytics.ability_curve import BIKE, RUN, AbilityCurve, Outing

START = dt.date(2030, 1, 1)
REFERENCE, share = BIKE.reference, BIKE.share


def _day(n: int) -> dt.date:
    return START + dt.timedelta(days=n)


def _ride(n: int, watts: float, *, seconds: int = REFERENCE, **said) -> Outing:
    return Outing(_day(n), {seconds: watts}, **said)


def _test(n: int, watts: float, *, seconds: int = REFERENCE, rested: bool = False) -> Outing:
    return Outing(_day(n), {seconds: watts}, all_out=True, rested=rested)


def _easy(*days: int, watts: float = 200.0) -> list[Outing]:
    return [_ride(n, watts) for n in days]


def _now(rides: list[Outing], n: int, seconds: int = REFERENCE) -> float:
    return AbilityCurve(rides).on(_day(n), [seconds])[0].value


#: Two tests a quarter apart, each 25 % above the training of the four weeks before it, and riding in between.
TESTED = [*_easy(0, 5, 12, 40, 60, 80, 90, 95), _test(20, 250), _test(100, 250)]


def test_no_curve_before_the_first_long_all_out_effort():
    assert AbilityCurve(_easy(0, 5, 12)).on(_day(13), [REFERENCE]) == []
    assert AbilityCurve([*_easy(0), _test(1, 600, seconds=60)]).on(_day(5), [REFERENCE]) == []


def test_weeks_off_the_bike_end_it_until_they_ride_again_for_as_long_or_go_all_out():
    """A year off and one spin must not bring the old curve back (E-S293)."""
    assert _now(TESTED, 128) and AbilityCurve(TESTED).on(_day(129), [REFERENCE]) == []
    back = [*TESTED, *_easy(400, 415)]
    assert AbilityCurve(back).on(_day(428), [REFERENCE]) == []
    assert _now(back, 429)
    assert _now([*back, _test(402, 210)], 403) == pytest.approx(230, abs=5)


def test_a_month_of_rides_without_power_ends_it_too():
    """They count as riding, so the old curve would otherwise come back with nothing said about today."""
    unread = [Outing(_day(n), {}) for n in range(400, 440, 10)]
    assert AbilityCurve([*TESTED, *unread]).on(_day(435), [REFERENCE]) == []
    assert _now([*TESTED, *unread, *_easy(431)], 435)
    for short in (_test(125, 300, seconds=300), _ride(125, 260, seconds=600)):
        assert _now([*TESTED, short], 129)  # any reading says they ride with power


def test_only_the_days_before_count():
    curve = AbilityCurve([*TESTED, _test(120, 400)])
    assert curve.on(_day(120), [REFERENCE]) == AbilityCurve(TESTED).on(_day(120), [REFERENCE])


def test_the_level_is_the_plain_mean_of_effort_own_average_and_training_with_the_own_margin():
    rides = [*TESTED, *_easy(120, 140, 170), _test(190, 270), *_easy(210, 215), _ride(230, 220)]
    margins = sorted(math.log(w / 200) for w in (250, 250, 270))
    parts = [math.log(270), math.log(250) * 2 / 3 + math.log(270) / 3, math.log(220) + margins[1]]
    assert math.log(_now(rides, 240)) == pytest.approx(sum(parts) / 3)


def test_a_ride_below_the_best_of_the_month_changes_nothing():
    """A target that was hit is no evidence of lower fitness."""
    trained = [*TESTED, *_easy(110)]
    assert _now([*trained, *[_ride(n, 120 + n % 7) for n in range(111, 130)]], 131) == pytest.approx(_now(trained, 131))


def test_two_months_of_easy_riding_take_a_third_of_its_fall():
    held = _now([*TESTED, *_easy(120, 135, 150)], 160)
    eased = _now([*TESTED, *_easy(120, 135, 150, watts=160)], 160)
    assert math.log(eased / held) == pytest.approx(math.log(160 / 200) / 3)


def test_no_ride_and_no_day_drops_a_best_at_once():
    """A ride that hit its target after weeks off is no news, and the best of the month before fades out."""
    assert _now([*TESTED, *_easy(126, watts=120)], 127) == pytest.approx(_now(TESTED, 126))
    rides = [*TESTED, *_easy(120, watts=260), *_easy(125, 130, watts=170)]
    assert _now([*rides, *_easy(149, watts=240)], 150) == _now(rides, 150)
    days = [_now([*rides, *_easy(145, watts=170)], n) for n in range(131, 172)]
    assert all(0 <= math.log(a / b) < 0.004 for a, b in zip(days, days[1:], strict=False))


def test_after_a_break_nothing_from_before_it_is_training():
    """Read as lately, a year-old best would bring the old curve back once they had ridden for a month (E-S293)."""
    back = [*TESTED, *_easy(400, 415, watts=150)]
    parts = [math.log(250), math.log(250), math.log(150) + math.log(1.25)]
    assert math.log(_now(back, 429)) == pytest.approx(sum(parts) / 3)
    curve = AbilityCurve([*TESTED, _test(402, 210)])
    assert [e.margin is None for e in curve._long] == [False, False, True]


def test_training_moves_the_run_curve_by_the_best_three_days_and_within_a_limit():
    """Read as the bike's, one tempo run after easy weeks moved the 5 km by 8 % overnight (E-S296)."""
    easy = [Outing(_day(n), {5000: 4.0}) for n in (0, 5, 12, 40, 50, 60)]
    runs = [*easy, Outing(_day(20), {5000: 5.0}, all_out=True)]
    tempo, limit = Outing(_day(65), {5000: 4.4}), RUN.training_within / 3
    for more, moved in (([], 0), ([tempo], math.log(1.1) / 9), ([tempo, tempo], math.log(1.1) / 9),
                        ([Outing(_day(n), {5000: 4.9}) for n in (62, 63, 64)], limit)):
        five = AbilityCurve([*runs, *more], RUN).on(_day(66), [5000])[0].value
        assert math.log(five / 5.0) == pytest.approx(moved)
    slower = [Outing(_day(n), {5000: 3.0}) for n in range(90, 120, 5)]
    assert math.log(AbilityCurve([*runs, *slower], RUN).on(_day(120), [5000])[0].value / 5.0) == pytest.approx(-limit)


def test_after_a_break_the_second_and_third_day_can_lower_a_runners_curve_and_the_next_cannot():
    runs = [*(Outing(_day(n), {5000: 4.0}) for n in (0, 5, 12)), Outing(_day(20), {5000: 5.0}, all_out=True),
            *(Outing(_day(n), {3000: 4.0}) for n in range(60, 100, 5)), Outing(_day(100), {5000: 4.2})]
    after = [Outing(_day(n), {5000: 4.0}) for n in (101, 102, 103)]
    now = [AbilityCurve([*runs, *after[:n]], RUN).on(_day(104), [5000])[0].value / 5.0 for n in range(4)]
    assert [3 * math.log(v) / math.log(4.2 / 4.0) for v in now] == pytest.approx([1, 1 / 2, 1 / 3, 1 / 3])


@pytest.mark.parametrize("said", ["all_out", "pushed"])
def test_a_pushed_ride_is_a_floor_for_four_weeks(said):
    rides = [*TESTED, *_easy(120), Outing(_day(125), {REFERENCE: 340}, **{said: True}), *_easy(140)]
    assert _now(rides, 126) == pytest.approx(340)
    assert _now(rides, 125 + 29) < 340


@pytest.mark.parametrize("watts", [180, 215, 235, 260])
def test_calling_a_ride_hard_never_lowers_the_curve(watts):
    plain, hard = (_now([*TESTED, *_easy(120), _ride(125, watts, pushed=pushed)], 126) for pushed in (False, True))
    assert hard >= plain


def test_a_floor_is_watts_held_for_twenty_minutes_never_an_hour_scaled_up():
    ride = Outing(_day(105), {REFERENCE: 252, 3600: 252}, pushed=True)
    held = Outing(_day(105), {REFERENCE: 252}, pushed=True)
    assert _now([*TESTED, ride], 106) == _now([*TESTED, held], 106)


def test_an_effort_started_rested_ends_the_floors_before_it():
    rides = [*TESTED, *_easy(120), _test(125, 280)]
    assert _now([*rides, _test(135, 245)], 136) == pytest.approx(280)
    assert _now([*rides, _test(135, 245, rested=True)], 136) < 265


def test_an_effort_below_the_curve_counts_half_unless_it_was_started_rested():
    base = [*TESTED, *_easy(120, 140, 155)]
    tired, rested = (_now([*base, _test(125, 220, rested=rested)], 160) for rested in (False, True))
    assert rested < tired < _now(base, 126)


def test_a_better_effort_never_lowers_the_curve_the_next_day():
    """The effort before was far above: averaging alone would have let a test over the estimate pull it down."""
    rides = [*_easy(0, 5, 90, 100, watts=200), _test(10, 300), _test(110, 290), *_easy(290, 300, 310, 318, watts=150)]
    before = _now(rides, 320)
    assert _now([*rides, _test(320, before + 3)], 321) >= before


@pytest.mark.parametrize("seconds", [600, 1800, 3000, 3600])
@pytest.mark.parametrize("over", [1, 0.1, -0.1])
def test_nor_does_one_as_good_as_expected_at_another_long_duration(seconds, over):
    rides = [*_easy(0, 5, 90, 100, watts=200), _test(10, 300), _test(110, 290), *_easy(290, 300, 310, 318, watts=150)]
    result = _test(320, _now(rides, 320, seconds) + over, seconds=seconds)
    assert _now([*rides, result], 321) >= _now(rides, 320) - (0 if over > 0 else 0.2)


def test_a_poor_test_with_a_sprint_in_the_warm_up_is_still_the_test():
    """Read as the ride's effort, the sprint would take the bad day out of the level and out of the record."""
    ride = Outing(_day(125), {5: 900, 60: 330, 300: 235, 600: 231, REFERENCE: 225}, all_out=True)
    curve = AbilityCurve([*TESTED, *_easy(120, 135), ride])
    assert (curve.judged[-1].day, curve.judged[-1].estimate.size) == (_day(125), REFERENCE)
    assert curve.on(_day(140), [REFERENCE])[0].value < _now([*TESTED, *_easy(120, 135)], 140)


def test_a_twenty_minute_test_with_five_hard_minutes_in_its_warm_up_is_the_test():
    """The usual protocol; read as five minutes, a first test would give no curve at all (E-S294)."""
    ride = Outing(_day(10), {300: 290, 600: 250, REFERENCE: 245}, all_out=True)
    curve = AbilityCurve([*_easy(0, 5), ride, *_easy(20), _test(30, 250)])
    assert curve.judged[-1].latest == pytest.approx(245)


def test_a_short_duration_not_ridden_near_for_weeks_is_estimated_lower():
    """Who has not been near an old five minutes for two months comes in under it; a best near it says nothing new."""
    known = [*TESTED, _test(102, 330, seconds=300)]

    def five(watts: float) -> float:
        return _now([*known, *(Outing(_day(n), {300: watts, REFERENCE: 200}) for n in (120, 135, 150, 165))], 175, 300)

    plain = _now([*known, *_easy(120, 135, 150, 165)], 103, 300)
    assert five(plain) == pytest.approx(plain, rel=0.02)
    assert math.log(five(plain * 0.8) / five(plain)) == pytest.approx(0.3 * math.log(0.8))


def test_the_curve_never_rises_with_duration():
    """A poor five minutes and easy riding since pulled the short end under what the level says of ten."""
    rides = [*TESTED, _test(102, 262, seconds=300, rested=True),
             *(Outing(_day(n), {300: 200, REFERENCE: 190}) for n in (104, 108, 112, 118, 124, 128, 131))]
    watts = [e.value for e in AbilityCurve(rides).on(_day(132), [60, 180, 300, 599, 720, REFERENCE, 3600])]
    assert watts == sorted(watts, reverse=True)


@pytest.mark.parametrize("bests", [
    {60: 480, 300: 290, 600: 245, REFERENCE: 220},  # a minute all out in an easy ride
    {60: 480, 300: 249, 600: 220, REFERENCE: 205, 3600: 199},  # the same in a steady hour
    {60: 370, 300: 330, 600: 285, REFERENCE: 230},  # a ramp test
])
def test_a_short_effort_or_a_ramp_starts_no_level(bests):
    assert AbilityCurve([*_easy(0, 5), Outing(_day(10), bests, all_out=True)]).on(_day(11), [REFERENCE]) == []


def test_a_short_effort_shapes_its_own_end_only():
    rides = [*TESTED, *_easy(120), _test(125, 250 * 1.7 * 1.2, seconds=60)]
    plain = [*TESTED, *_easy(120)]
    assert _now(rides, 126) == pytest.approx(_now(plain, 126))
    assert _now(rides, 126, 3600) == pytest.approx(_now(plain, 126, 3600))
    lift = {s: _now(rides, 126, s) / _now(plain, 126, s) for s in (60, 300)}
    assert 1.1 < lift[60] < 1.2
    assert 1 < lift[300] < lift[60]


def test_nothing_shorter_than_a_minute_is_estimated():
    """Scaled from an all-out minute, 5 and 30 seconds read far above any sprint ridden (production, 12-24)."""
    rides = [*TESTED, _test(125, 600, seconds=60), Outing(_day(126), {5: 700, 30: 500, REFERENCE: 180})]
    now = AbilityCurve(rides).on(_day(127), [5, 30, 60, REFERENCE, 3600, 7200])
    assert [e.size for e in now] == [60, REFERENCE, 3600]


def test_a_lower_short_effort_softens_the_one_before_and_never_replaces_it():
    strong = [*TESTED, *_easy(120, 140), _test(125, 360, seconds=300)]
    after, before = _now([*strong, _test(141, 300, seconds=300)], 142, 300), _now(strong, 142, 300)
    assert 300 < after < before


def test_an_effort_far_from_the_usual_shape_is_read_at_its_own_duration():
    climb = 250 * math.exp(share(3000))
    ride = Outing(_day(20), {600: climb * 1.02, REFERENCE: climb * 1.01, 3000: climb}, all_out=True)
    assert _now([*_easy(0, 5, 12), ride], 40) == pytest.approx(250, rel=0.001)


def test_the_same_ride_recorded_twice_is_not_training():
    """The second recording, unlabelled, would lift the curve by the margin of the test it is."""
    assert _now([*TESTED, _ride(100, 249)], 105) == pytest.approx(_now(TESTED, 105))


def test_two_efforts_on_a_day_count_in_the_order_ridden():
    rides = [*TESTED, *_easy(120), _test(130, 260), _test(130, 235), *_easy(145, 160)]
    curve = AbilityCurve([*rides, _test(165, 250)])
    assert curve.judged[-1].latest == pytest.approx(235)


def test_the_range_widens_with_time_and_away_from_what_was_tested_and_narrows_with_a_good_record():
    def width(rides, n, seconds=REFERENCE):
        e = AbilityCurve(rides).on(_day(n), [seconds])[0]
        assert e.low < e.value < e.high
        return math.log(e.high / e.low)

    kept = [*TESTED, *_easy(*range(120, 420, 20))]
    assert width(kept, 110) < width(kept, 400)
    assert width(kept, 110) < width(kept, 110, 3600) < width(kept, 110, 60)
    assert width([*kept, *[_test(n, 250) for n in (130, 170, 210, 250)]], 400) < width(kept, 400)
    climbed = [*kept, _test(130, 250 * math.exp(share(3000)), seconds=3000)]
    assert width(climbed, 135, 3000) < width(climbed, 135)


def test_the_record_judges_each_effort_on_its_morning_against_the_effort_before():
    curve = AbilityCurve([*TESTED, *_easy(120), _test(130, 252), *_easy(150), _test(155, 500, seconds=60),
                          _test(160, 400), _test(165, 480, seconds=60)])
    assert [(j.day, j.latest) for j in curve.judged] == [
        (_day(100), pytest.approx(250)), (_day(130), pytest.approx(250)), (_day(155), pytest.approx(252 * 1.7)),
        (_day(160), pytest.approx(252)), (_day(165), pytest.approx(500))]
    assert [j.inside for j in curve.judged][:4] == [True, True, True, False]
    assert curve.last_effort(_day(160)) == (_day(155), 60)


def test_the_shares_fall_with_duration_and_stay_near_a_trial_of_another_length():
    shares = [share(s) for s in (60, 240, 600, 1200, 2400, 3600)]
    assert shares == sorted(shares, reverse=True) and share(REFERENCE) == 0
    # Four minutes over twenty in MacInnis 2019, on the group's means.
    assert math.exp(share(240)) == pytest.approx(414.5 / 343, rel=0.02)


def test_a_run_goes_by_the_same_rule_at_its_own_sizes():
    """Twelve minutes all out reach no 5 km: the 3 km in them stands for one at the usual shape (E-S296)."""
    easy = [Outing(_day(n), {3000: 3.6, 5000: 3.5}) for n in (0, 5, 12, 40, 60, 80, 85, 90)]
    cooper = Outing(_day(20), {800: 4.4, 3000: 4.2}, all_out=True)
    curve = AbilityCurve([*easy, cooper], RUN)
    now = {e.size: e.value for e in curve.on(_day(95), [400, 800, 3000, 5000, 21097.5, 42195])}
    assert list(now) == [800, 3000, 5000, 21097.5]
    assert now[5000] == pytest.approx(4.2 / 1.03) and now[21097.5] == pytest.approx(4.2 / 1.03 * 0.93)
    assert curve.last_effort(_day(95)) == (_day(20), 3000)


def test_the_running_shares_are_near_the_usual_race_formula():
    """Riegel's exponent of 1.06; under a mile runners stand a little higher than it says (E-S296)."""
    for metres, near in ((800, 0.025), (1000, 0.015), (1500, 0.01), (3000, 0.01), (10000, 0.01), (21097.5, 0.015)):
        assert math.exp(RUN.share(metres)) == pytest.approx((metres / 5000) ** -0.06, rel=near)


def test_a_runs_range_widens_away_from_the_distance_last_run():
    runs = [*(Outing(_day(n), {5000: 4.0}) for n in (0, 5, 12)), Outing(_day(20), {5000: 5.0}, all_out=True)]
    mile, five, half = (math.log(e.high / e.low) for e in AbilityCurve(runs, RUN).on(_day(21), [1609, 5000, 21097.5]))
    assert mile > 1.2 * five and half > 1.1 * five


# ── looking back (D311) ──────────────────────────────────────────────────────


def test_a_past_day_is_read_halfway_between_its_morning_and_the_line_to_the_next_effort():
    rides = [_test(0, 240), *_easy(10, 30, 50, 70, 90), _test(100, 270)]
    curve = AbilityCurve(rides)
    line = 240 * (270 / 240) ** 0.5
    assert curve.settled(_day(50)) == pytest.approx(math.sqrt(line * _now(rides, 50)))
    # An effort a year on moves no day before the one of day 100; the estimate of today never looks ahead.
    later = AbilityCurve([*rides, _test(400, 200)])
    assert later.settled(_day(50)) == curve.settled(_day(50))
    assert later.on(_day(101), [REFERENCE]) == curve.on(_day(101), [REFERENCE])


def test_no_day_is_settled_before_an_effort_follows_it():
    curve = AbilityCurve([_test(0, 240), *_easy(10, 30), _test(40, 270), *_easy(50)])
    assert curve.settled(_day(39)) and curve.settled(_day(40)) is None and curve.settled(_day(50)) is None
    assert AbilityCurve([]).settled(_day(0)) is None


def test_the_first_effort_speaks_for_the_three_months_before_it():
    curve = AbilityCurve([*_easy(0, 60), _test(100, 250)])
    assert curve.settled(_day(10)) == pytest.approx(250)
    assert curve.settled(_day(9)) is None


def test_a_short_effort_settles_nothing():
    curve = AbilityCurve([_test(0, 240), *_easy(10, 30), _test(40, 500, seconds=60)])
    assert curve.settled(_day(20)) is None


def test_after_a_break_without_a_curve_the_line_alone_is_read():
    curve = AbilityCurve([_test(0, 240), _test(200, 270)])
    assert curve.on(_day(100), [REFERENCE]) == []
    assert curve.settled(_day(100)) == pytest.approx(240 * (270 / 240) ** 0.5)
