"""The HRV trend's 95 % noise range (``traen.analytics.hrv_noise``, E-S253, WORKLOG D281), checked through the
real ``compute_hrv_trend_signal`` on invented nights: independent and Gaussian in ln (mean 4.1, SD 0.17, so the
0.05 ln spread floor does not bind, except in the test that sets SD 0.03 to make it bind), seeded, never an
athlete's values. Each rate is pinned to its seed with a tolerance of about four standard errors or more. The band,
the streaks and the gates are pinned unchanged beside it (the sport-science pre review's tests, in
``git show fb8819742:research/investigations/2026-12-11-shown-numbers-noise/science-review.md``)."""

from __future__ import annotations

import math
import random
from datetime import date, timedelta

import pytest

from traen.analytics.hrv_noise import NOISE_95_MULTIPLIER, simulate_multiplier
from traen.analytics.wellness_view import (
    HRV_REFERENCE_DAYS,
    HRV_REFERENCE_PROVISIONAL_MIN_SAMPLES,
    HRV_TREND_DAYS,
    HRV_TREND_MIN_SAMPLES,
    SPREAD_FLOORS,
    UnobservedReport,
    WellnessResult,
    compute_hrv_trend_signal,
)
from traen.db.models import WellnessMetric

END = date(2026, 7, 10)
LN_MEAN, LN_SD = 4.1, 0.17
#: E-S253's 95 % noise intervals of the comparison, in robust sigmas, by (week nights, reference nights).
PUBLISHED = {(7, 28): 0.98, (5, 28): 1.12, (7, 21): 1.08, (5, 21): 1.21}


def _nights(
    rng: random.Random, week_n: int, reference_n: int, *, shift_ln: float = 0.0, sd: float = LN_SD
) -> dict[date, float]:
    """One endpoint's invented nights, SD ``sd`` in ln: the endpoint and ``week_n - 1`` other nights of its seven,
    moved by ``shift_ln``, and ``reference_n`` of the 28 before them, the missing nights picked at random."""
    week = [END - timedelta(days=back) for back in range(1, HRV_TREND_DAYS)]
    reference = [END - timedelta(days=HRV_TREND_DAYS + back) for back in range(HRV_REFERENCE_DAYS)]
    values = {night: math.exp(rng.gauss(LN_MEAN, sd) + shift_ln) for night in [END, *rng.sample(week, week_n - 1)]}
    values.update({night: math.exp(rng.gauss(LN_MEAN, sd)) for night in rng.sample(reference, reference_n)})
    return values


def _inside(signal) -> bool:
    """Whether the printed 7-day mean lies inside the printed ``noise_95_ms``."""
    assert signal.noise_95_ms is not None and signal.trend_7d_geomean_ms is not None
    low, high = signal.noise_95_ms
    return low <= signal.trend_7d_geomean_ms <= high


def test_the_table_holds_every_pair_of_night_counts_a_trend_is_scored_on():
    """Every week count the trend takes (5 to 7) against every reference count it is scored on (14 to 28), and
    no other; fewer week nights always need a wider range."""
    weeks = range(HRV_TREND_MIN_SAMPLES, HRV_TREND_DAYS + 1)
    references = range(HRV_REFERENCE_PROVISIONAL_MIN_SAMPLES, HRV_REFERENCE_DAYS + 1)
    assert set(NOISE_95_MULTIPLIER) == {(week_n, reference_n) for week_n in weeks for reference_n in references}
    for reference_n in references:
        assert NOISE_95_MULTIPLIER[(5, reference_n)] > NOISE_95_MULTIPLIER[(6, reference_n)]
        assert NOISE_95_MULTIPLIER[(6, reference_n)] > NOISE_95_MULTIPLIER[(7, reference_n)]


@pytest.mark.parametrize(("week_n", "reference_n"), sorted(PUBLISHED))
def test_the_published_cells_match_e_s253_and_are_wider_than_the_normal_formula(week_n, reference_n):
    """E-S253's four intervals to 0.02, each wider than 1.96 x sqrt(1/n7 + pi/(2 x n28)), the formula that
    treats the estimated spread as known and covers 0.91-0.92."""
    multiplier = NOISE_95_MULTIPLIER[(week_n, reference_n)]
    assert multiplier == pytest.approx(PUBLISHED[(week_n, reference_n)], abs=0.02)
    assert multiplier > 1.96 * math.sqrt(1 / week_n + math.pi / (2 * reference_n)) + 0.05


@pytest.mark.parametrize(("week_n", "reference_n"), [(7, 28), (5, 21)])
def test_a_cell_regenerates_from_its_seeded_simulation(week_n, reference_n):
    """The generator, on a tenth of its draws, lands within 0.02 of the committed cell (its Monte Carlo error at
    20,000 draws is about 0.007)."""
    regenerated = simulate_multiplier(week_n, reference_n, draws=20_000)
    assert regenerated == pytest.approx(NOISE_95_MULTIPLIER[(week_n, reference_n)], abs=0.02)


@pytest.mark.parametrize(("week_n", "reference_n"), sorted(PUBLISHED))
def test_an_unchanged_week_falls_inside_the_printed_range_on_95_percent_of_endpoints(week_n, reference_n):
    """6,000 noise-only endpoints at each count: the printed 7-day mean lies inside the printed ``noise_95_ms``
    on 0.95 +/- 0.012 of them (4.3 standard errors)."""
    rng = random.Random(1000 * week_n + reference_n + 279)
    endpoints = 6_000
    inside = 0
    for _ in range(endpoints):
        signal = compute_hrv_trend_signal(_nights(rng, week_n, reference_n), window_start=END, window_end=END)
        assert signal is not None and (signal.trend_7d_n, signal.reference_n) == (week_n, reference_n)
        inside += _inside(signal)
    assert inside / endpoints == pytest.approx(0.95, abs=0.012)


def test_where_the_spread_floor_binds_the_range_holds_more_than_95_percent():
    """Nights of SD 0.03 in ln, under HRV's 0.05 floor: the range is measured in the floor, so it is wider than
    the noise and holds the unchanged 7-day mean on more than 0.97 of 1,000 endpoints."""
    rng = random.Random(3)
    endpoints = 1_000
    inside = floored = 0
    for _ in range(endpoints):
        signal = compute_hrv_trend_signal(_nights(rng, 7, 28, sd=0.03), window_start=END, window_end=END)
        assert signal is not None
        floored += signal.reference_robust_sigma_ln == SPREAD_FLOORS[WellnessMetric.OVERNIGHT_HRV]
        inside += _inside(signal)
    assert floored / endpoints > 0.99
    assert inside / endpoints > 0.97


def _boundary_nights(delta_sigma: float) -> dict[date, float]:
    """28 reference nights whose ln median is 4.0 and MAD 0.1 (robust sigma 0.14826, above the floor), and seven
    week nights at the median + ``delta_sigma`` robust sigmas."""
    sigma = 1.4826 * 0.1
    offsets = [-0.1] * 9 + [0.0] * 10 + [0.1] * 9
    values = {
        END - timedelta(days=HRV_TREND_DAYS + back): math.exp(4.0 + offset) for back, offset in enumerate(offsets)
    }
    values.update({END - timedelta(days=back): math.exp(4.0 + delta_sigma * sigma) for back in range(HRV_TREND_DAYS)})
    return values


@pytest.mark.parametrize(
    ("delta_sigma", "band"),
    [(-0.51, "low_outside"), (-0.49, "typical"), (0.49, "typical"), (0.51, "high_outside")],
)
def test_the_band_stays_at_half_a_robust_sigma_and_the_range_is_its_back_transform(delta_sigma, band):
    """The trials' ±0.5 boundary is unchanged by the range beside it, and the range is exp(median -/+ the
    cell's multiplier x the robust sigma), in ms to 0.1."""
    signal = compute_hrv_trend_signal(_boundary_nights(delta_sigma), window_start=END, window_end=END)
    assert signal is not None and signal.band == band
    half = NOISE_95_MULTIPLIER[(7, 28)] * 1.4826 * 0.1
    assert signal.noise_95_ms == (round(math.exp(4.0 - half), 1), round(math.exp(4.0 + half), 1))


def test_the_range_is_absent_without_a_trend_and_present_on_a_provisional_reference():
    """Four of seven week nights is no trend: no range, and none in the summary. A reference of 14 nights is
    provisional, without a band, and carries the range of its counts."""
    rng = random.Random(14)
    short = compute_hrv_trend_signal(_nights(rng, 4, 28), window_start=END, window_end=END)
    assert short is not None and short.state == "insufficient_data" and short.noise_95_ms is None
    clean = UnobservedReport(days_unobserved=0, spans=[], statement="every day observed")
    view = WellnessResult(days=[], coverage="7/7 days", summary={}, unobserved=clean, hrv_trend=short).summary_view()
    assert "noise_95_ms" not in view["hrv_trend"]

    provisional = compute_hrv_trend_signal(_nights(rng, 7, 14), window_start=END, window_end=END)
    assert provisional is not None and provisional.state == "provisional" and provisional.band is None
    assert provisional.noise_95_ms is not None
    view = WellnessResult(
        days=[], coverage="7/7 days", summary={}, unobserved=clean, hrv_trend=provisional,
    ).summary_view()
    assert view["hrv_trend"]["noise_95_ms"] == list(provisional.noise_95_ms)


@pytest.mark.parametrize(
    ("shift_sd", "inside_share", "low_share", "seed"),
    [(-0.5, 0.83, 0.51, 82), (-1.0, 0.47, 0.87, 87)],
)
def test_a_whole_week_shift_lands_inside_the_range_and_reads_low_as_e_s253_says(
    shift_sd, inside_share, low_share, seed
):
    """E-S253's sensitivity rows at 7 / 28 nights: a true shift of -0.5 or -1.0 nightly SD over all seven nights
    lands inside the printed ``noise_95_ms`` on 0.83 and 0.47 of 5,000 endpoints (``hrv_method``'s 83 %; 0.828 and
    0.472 at 200,000) and reads ``low_outside`` on 0.51 and 0.87, each within four standard errors (0.019-0.028)."""
    rng = random.Random(seed)
    endpoints = 5_000
    inside = low = 0
    for _ in range(endpoints):
        nights = _nights(rng, 7, 28, shift_ln=shift_sd * LN_SD)
        signal = compute_hrv_trend_signal(nights, window_start=END, window_end=END)
        assert signal is not None
        inside += _inside(signal)
        low += signal.band == "low_outside"
    for observed, share in ((inside, inside_share), (low, low_share)):
        assert observed / endpoints == pytest.approx(share, abs=4 * math.sqrt(share * (1 - share) / endpoints))


def test_the_concern_streak_fires_on_about_one_noise_only_day_in_fifteen():
    """E-S183's 6.9 % (E-S253): on rolling independent nights with no change, the concern streak (three
    ``low_outside`` endpoints in a row) holds on 0.067 +/- 0.015 of 10,000 scored days (50 runs of 200 days, each
    day's references full; rolling days share nights, so the tolerance is wider than independent days would need)."""
    rng = random.Random(67)
    context = HRV_REFERENCE_DAYS + HRV_TREND_DAYS + 3  # the fifth endpoint back has its full reference
    days = hits = 0
    for _ in range(50):
        first = END - timedelta(days=context + 199)
        values = {first + timedelta(days=i): math.exp(rng.gauss(LN_MEAN, LN_SD)) for i in range(context + 200)}
        for i in range(context, context + 200):
            day = first + timedelta(days=i)
            signal = compute_hrv_trend_signal(values, window_start=day, window_end=day)
            assert signal is not None and signal.reference_n == HRV_REFERENCE_DAYS
            days += 1
            hits += signal.state in {"concern_candidate", "alarm_candidate"}
    assert days == 10_000
    assert hits / days == pytest.approx(0.067, abs=0.015)
