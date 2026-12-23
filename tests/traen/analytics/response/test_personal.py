"""The personal heart-rate model on made-up athletes (``traen.analytics.response.personal``): what each source fixes
(E-S219, E-S262 to E-S269), that no forecast reads a later day, and that its range holds what it says."""

import datetime as dt
import math
import random
from dataclasses import replace

import pytest

from traen.analytics.response import backtest, personal
from traen.analytics.response.personal import Anchors, Effort, Forecast, Observed, fit

RIDER = Anchors(lthr=165.0, output=250.0, resting=50.0)
DAY = dt.date(2030, 6, 1)


def _days(count: int, every: int = 2) -> list[dt.date]:
    return [DAY - dt.timedelta(days=every * k) for k in range(count, 0, -1)]


def _easy(output: float = 162.5, minutes: float = 30.0) -> Effort:
    return Effort(output=output, session_minutes=minutes, bout_minutes=20.0)


def _athlete(seed: int, days: list[dt.date], *, slope: float = 0.40, offset: float = 6.0, per_session: int = 2,
             between: float = 4.0, within: float = 2.0, front_loaded: bool = False) -> list[Observed]:
    """An athlete whose line is not the thresholds': a different slope and level, a day's own shift, and noise.
    ``front_loaded`` drifts as E-S265's sources do, not as the model draws it."""
    rng = random.Random(seed)
    out = []
    for day in days:
        shift = rng.gauss(0, between)
        for k in range(per_session):
            output, minutes = rng.uniform(130, 225), 12.0 + 25.0 * k + rng.uniform(0, 10)
            mid = output >= 0.75 * RIDER.output
            effort = Effort(output=output, session_minutes=minutes, bout_minutes=rng.uniform(5, 15), mid=mid)
            bpm, clock = (9.0, effort.bout_minutes / 20) if mid else (3.5, minutes / 30)
            drift = bpm * math.log(clock) if front_loaded else bpm / 3 * (clock - 1)
            hr = 165.0 + offset + slope * (output - 250.0) + drift + shift + rng.gauss(0, within)
            out.append(Observed(session=f"{day}", day=day, effort=effort, hr=hr))
    return out


def test_the_thresholds_line():
    """The pre-review's worked example: k 0.356 bpm per W, 133.8 bpm at 0.65 of FTP, LTHR at FTP."""
    assert RIDER.slope() == pytest.approx(0.356)
    assert RIDER.line(162.5) == pytest.approx(133.85)
    assert RIDER.line(250.0) == pytest.approx(165.0)


def test_drift_before_any_stretch_is_a_tenth_of_a_beat_a_minute():
    """The table's 2 % per 30 minutes; E-S225's 7.5 bpm from minute 20 to 120 lies within the prior's spread."""
    model = fit([], DAY, RIDER, _days(5), min_sessions=0)

    def rise(first: Effort, later: Effort) -> float:
        return model.forecast(later).mean - model.forecast(first).mean

    assert rise(_easy(minutes=20), _easy(minutes=120)) == pytest.approx(10.0)
    hard = Effort(output=215.0, session_minutes=30.0, bout_minutes=5.0, mid=True)
    assert rise(hard, replace(hard, bout_minutes=25.0)) == pytest.approx(2.0)  # on the bout's own clock
    assert rise(hard, replace(hard, session_minutes=90.0)) == 0
    assert model.forecast(_easy(minutes=120)).mean == model.forecast(_easy(minutes=400)).mean


def test_no_forecast_reads_its_own_day_or_a_later_one():
    history = _athlete(1, _days(30))
    active = [o.day for o in history]
    before = fit(history, DAY, RIDER, active)
    later = [Observed(session="later", day=DAY + dt.timedelta(days=k), effort=_easy(), hr=190.0) for k in range(3)]
    assert fit(history + later, DAY, RIDER, active + [o.day for o in later]) == before


def test_the_slope_moves_toward_the_athletes_own_only_as_far_as_the_evidence():
    fitted = personal.Settings(slope_spread=0.3)
    few, many = (fit(_athlete(3, _days(n)), DAY, RIDER, _days(n), fitted) for n in (4, 40))
    assert fit(_athlete(3, _days(40)), DAY, RIDER, _days(40)).coef[1] == RIDER.slope()  # not fitted unless asked
    assert few.cov[1][1] > 3 * many.cov[1][1]
    assert many.coef[1] == pytest.approx(0.40, abs=0.03)


def test_the_drift_moves_with_the_athlete_and_the_slope_does_not():
    level = [Observed(session=f"{d}", day=d, effort=replace(_easy(minutes=m), indoor=True), hr=140.0)
             for d in _days(30) for m in (15.0, 45.0, 75.0)]
    model = fit(level, DAY, RIDER, _days(30))
    assert model.coef[1] == RIDER.slope() and model.coef[2] + model.coef[4] < 1.0  # 3.0 before any stretch


def test_the_gap_that_ends_a_line_is_fourteen_days():
    history = _athlete(10, _days(20))
    last = history[-1].day
    assert fit(history, last + dt.timedelta(days=13), RIDER, _days(20)) is not None
    assert fit(history, last + dt.timedelta(days=14), RIDER, _days(20)) is None


def test_the_range_is_never_narrower_than_the_laboratorys():
    """E-S264: 80 % of a 3 bpm spread is 7.7 bpm."""
    same = [Observed(session=f"{d}", day=d, effort=_easy(), hr=140.0) for d in _days(45)]
    low, high = fit(same, DAY, RIDER, _days(45)).forecast(_easy()).range()
    assert high - low == pytest.approx(7.7, abs=0.3)


def test_a_break_silences_the_range_until_three_sessions_and_forgets_what_came_before():
    old = _athlete(4, [DAY - dt.timedelta(days=k) for k in range(60, 30, -2)])
    back = _athlete(5, [DAY - dt.timedelta(days=k) for k in (6, 4, 2)], offset=16.0)
    days = [o.day for o in old]
    assert fit(old, DAY, RIDER, days) is None  # the break has not ended
    assert fit(old + back[:4], DAY, RIDER, days + [o.day for o in back[:4]]) is None  # two sessions back
    model = fit(old + back, DAY, RIDER, days + [o.day for o in back])
    assert (model.sessions, model.stretches) == (3, 6)


def test_a_range_widens_with_days_since_the_last_session():
    history = _athlete(6, _days(30))
    active = [o.day for o in history]
    widths = []
    for wait in (0, 7):
        low, high = fit(history, DAY + dt.timedelta(days=wait), RIDER, active).forecast(_easy()).range()
        widths.append(high - low)
    assert widths[1] > widths[0]


def test_a_sessions_stretches_do_not_count_as_so_many_sessions():
    one = [Observed(session=f"{d}", day=d, effort=_easy(), hr=140.0) for d in _days(5)]
    many = [replace(o, effort=_easy(minutes=30 + k)) for o in one for k in range(6)]
    assert fit(many, DAY, RIDER, _days(5)).dof == pytest.approx(5 + 5 * 6 / (1 + 5 * 0.7))
    assert fit(one, DAY, RIDER, _days(5)).dof == pytest.approx(10)


def test_no_line_where_the_thresholds_imply_a_falling_one():
    assert fit(_athlete(7, _days(10)), DAY, Anchors(lthr=70.0, output=250.0, resting=50.0), _days(10)) is None


def test_the_forecast_is_a_students_t():
    """The published 90th percentile of t on 5 and 30 degrees of freedom: 1.476 and 1.310."""
    for dof, quantile in ((5, 1.476), (30, 1.310)):
        f = Forecast(mean=0.0, sd=1.0, dof=dof)
        assert f.range(0.80)[1] == pytest.approx(quantile, abs=0.01)
        assert f.below(quantile) == pytest.approx(0.90, abs=0.002)


def test_outputs_pooled_over_a_zone_are_wider_than_one_of_them():
    model = fit(_athlete(8, _days(30)), DAY, RIDER, _days(30))
    across = [model.forecast(_easy(output)) for output in (145, 160, 175)]
    low, high = personal.pooled(across)
    assert low < across[1].range()[0] and high > across[1].range()[1]
    assert personal.pooled([across[1]]) == pytest.approx(across[1].range(), abs=0.05)


@pytest.mark.parametrize("minutes", [(0, 1000), (30, 1000)])
def test_the_range_holds_four_in_five(minutes):
    """Forty made-up athletes, each forecast forward for forty days: the range says 80 % and holds 77 to 85, though
    neither their slopes nor their drift are the model's."""
    held = []
    for seed in range(40):
        rng = random.Random(seed)
        days = _days(65)
        history = _athlete(seed, days, slope=rng.gauss(0.356, 0.10), offset=rng.gauss(0, 8), front_loaded=True)
        for day in days[-20:]:
            model = fit(history, day, RIDER, days)
            for o in (o for o in history if o.day == day and minutes[0] <= o.effort.session_minutes < minutes[1]):
                low, high = model.forecast(o.effort).range()
                held.append(low <= o.hr <= high)
    assert 0.77 <= sum(held) / len(held) <= 0.85


# ── the backtest's own arithmetic ────────────────────────────────────────────


def _row(day: dt.date, hr: float, output: float = 165.0, anchors: Anchors | None = RIDER) -> backtest.Row:
    observed = Observed(session=f"{day}", day=day, effort=_easy(output), hr=hr)
    return backtest.Row(sport="bike", observed=observed, seconds=1200, anchors=anchors)


def test_the_interval_score():
    """E-S269: 140 to 150 with 153 observed at 80 % is 10 wide and 3 out at ten a bpm."""
    assert backtest.Judged(low=140, high=150, middle=145, hr=153).score == pytest.approx(40.0)
    assert backtest.Judged(low=140, high=150, middle=145, hr=147).score == 10
    assert backtest.Judged(low=None, high=150, middle=None, hr=147).score is None


def test_a_model_that_knows_the_athlete_beats_the_table_and_one_that_is_told_noise_does_not():
    days = _days(70)
    rng = random.Random(9)
    far = [_row(d, 155.0 + rng.gauss(0, 3)) for d in days]  # the table's Z2 ends at 139
    scored, silent = backtest.forward(far, days, personal.Settings(), days[30], days[-1])
    result = backtest.verdict(scored, "bike")
    assert result["passes"] and silent == 0
    centred = [_row(d, 126.0 + rng.uniform(-11, 11)) for d in days]  # spread over the table's own range
    scored, _ = backtest.forward(centred, days, personal.Settings(), days[30], days[-1])
    assert not backtest.verdict(scored, "bike")["passes"]


def test_a_stretch_from_before_the_thresholds_is_history_and_is_not_scored():
    days = _days(20)
    rows = [_row(d, 150.0, anchors=RIDER if d >= days[10] else None) for d in days]
    scored, silent = backtest.forward(rows, days, personal.Settings(), days[0], days[-1])
    assert [s.row.observed.day for s in scored] == days[10:] and silent == 0
    assert scored[0].by_output.middle > RIDER.line(165.0) + 5  # the ten before the thresholds moved the first one


def test_a_forecast_days_ahead_reads_nothing_of_the_days_between():
    days = _days(20)
    rows = [_row(d, 150.0) for d in days[:-5]] + [_row(d, 190.0) for d in days[-5:]]
    scored, _ = backtest.forward(rows, days, personal.Settings(), days[-1], days[-1], ahead=8)
    assert scored[0].by_output.middle == pytest.approx(150.0, abs=2.0)


def test_a_stretch_above_threshold_is_neither_history_nor_scored():
    days = _days(12)
    rows = [_row(d, 190.0, output=1.01 * RIDER.output) for d in days[:-1]] + [_row(days[-1], 150.0)]
    assert backtest.forward(rows, days, personal.Settings(), days[0], days[-1]) == ([], 1)


def test_the_sessions_are_drawn_whole():
    """Ten bouts of one session are one draw: the interval of two sessions spans both means."""
    assert backtest.interval([[0.0] * 10, [1.0] * 10]) == (0.0, 1.0)
