"""Port of tests/services/test_wellness_baselines.py.

Tests compute_one_baseline pure function from traen.analytics.wellness_view.
All imports updated to traen.*; WellnessStatus used directly.
"""

from __future__ import annotations

import math
import random
import re
import statistics
from datetime import date, timedelta

import pytest

from traen.analytics.wellness_view import (
    BAND_CFG,
    HRV_REFERENCE_DAYS,
    HRV_TREND_DAYS,
    ILL_REACH_DAYS,
    MAD_TO_SIGMA,
    ROLLING_7D_REFERENCE_OFFSET,
    SPREAD_FLOORS,
    BaselineStatus,
    DeviationLevel,
    HistoryPoint,
    HrvTrendSignal,
    UnobservedReport,
    WellnessResult,
    compute_hrv_trend_signal,
    compute_one_baseline,
)
from traen.db.models import WellnessMetric, WellnessStatus


def _observed(values: list[float]) -> list[HistoryPoint]:
    return [HistoryPoint(status=WellnessStatus.OBSERVED, value=v) for v in values]


def _missing(n: int, status: str = WellnessStatus.MISSING_WORN_NO_SIGNAL) -> list[HistoryPoint]:
    return [HistoryPoint(status=status, value=None)] * n


# ---------------------------------------------------------------------------
# Happy-path tests
# ---------------------------------------------------------------------------


def test_non_hrv_happy_path_median_mad():
    # 28 days of RHR, median = 50, MAD = 2 (mad_scaled = 1.4826 * 2 ≈ 2.9652).
    # Pattern: 48, 50, 52 repeated -> median=50, deviations {2,0,2,…} median=2.
    history = _observed([48.0, 50.0, 52.0] * 9 + [50.0])  # 28 points
    cfg = BAND_CFG["resting_hr"]  # transform="none"; its floor is a one-beat MAD, below this band
    comp = compute_one_baseline(observed_value=56.0, history=history, cfg=cfg)

    assert comp.chronic_n == 28
    assert comp.chronic_median == pytest.approx(50.0)
    assert comp.chronic_mad_scaled == pytest.approx(1.4826 * 2.0, rel=1e-6)
    assert comp.chronic_spread == comp.chronic_mad_scaled  # a real spread is above the floor: untouched
    assert comp.z_chronic == pytest.approx((56.0 - 50.0) / (1.4826 * 2.0), rel=1e-6)
    assert comp.status == BaselineStatus.STRONG  # chronic_n=28 >= 26


def test_hrv_ln_transform_happy_path():
    # 28 days of HRV: values = [54.0, 66.0]*14.
    # ln(54)≈3.988, ln(66)≈4.190; median_ln = 4.089; exp(median_ln)≈59.71 ms.
    values = [54.0, 66.0] * 14  # 28 points
    history = _observed(values)
    cfg = BAND_CFG["overnight_hrv"]
    comp = compute_one_baseline(observed_value=48.0, history=history, cfg=cfg)

    assert comp.chronic_n == 28
    expected_median_ln = (math.log(54.0) + math.log(66.0)) / 2
    assert comp.chronic_median == pytest.approx(math.exp(expected_median_ln), rel=1e-6)
    # mad_scaled stays in ln-space (unitless-ish small number).
    assert comp.chronic_mad_scaled is not None
    assert comp.chronic_mad_scaled < 0.5
    # z computed in ln-space.
    expected_z = (math.log(48.0) - expected_median_ln) / comp.chronic_mad_scaled
    assert comp.z_chronic == pytest.approx(expected_z, rel=1e-6)
    assert comp.deviation_chronic in (
        DeviationLevel.LOW_MILD,
        DeviationLevel.LOW_STRONG,
        DeviationLevel.LOW_EXTREME,
    )


def test_robust_stats_resist_outlier():
    # 27 normal points at 50, one outlier at 200: the outlier moves neither the median nor
    # the MAD (0, 27 of 28 identical), and the band scores against the metric's floor.
    history = _observed([50.0] * 27 + [200.0])
    cfg = BAND_CFG["resting_hr"]
    comp = compute_one_baseline(observed_value=55.0, history=history, cfg=cfg)

    assert comp.chronic_median == pytest.approx(50.0)
    assert comp.chronic_mad_scaled == 0.0
    assert comp.chronic_spread == cfg.min_spread == pytest.approx(1.4826)
    assert comp.z_chronic == pytest.approx(5.0 / 1.4826)
    assert comp.deviation_chronic == DeviationLevel.HIGH_EXTREME
    assert comp.status == BaselineStatus.STRONG


def test_rolling_means_include_today_skip_missing():
    # History (chronological, D-28..D-1):
    #   ... padding ... D-6=50, D-5=missing, D-4=52, D-3=54, D-2=56, D-1=58
    # Today D observed_value = 60.
    padding = _observed([50.0] * 22)  # D-28..D-7
    tail = [
        HistoryPoint(WellnessStatus.OBSERVED, 50.0),           # D-6
        HistoryPoint(WellnessStatus.MISSING_WORN_NO_SIGNAL, None),  # D-5
        HistoryPoint(WellnessStatus.OBSERVED, 52.0),           # D-4
        HistoryPoint(WellnessStatus.OBSERVED, 54.0),           # D-3
        HistoryPoint(WellnessStatus.OBSERVED, 56.0),           # D-2
        HistoryPoint(WellnessStatus.OBSERVED, 58.0),           # D-1
    ]
    history = padding + tail
    cfg = BAND_CFG["resting_hr"]
    comp = compute_one_baseline(observed_value=60.0, history=history, cfg=cfg)

    # 7d: [50, _missing_, 52, 54, 56, 58, 60] -> observed: [50, 52, 54, 56, 58, 60] -> n=6, mean=55.0
    assert comp.rolling_7d_n == 6
    assert comp.rolling_7d_mean == pytest.approx(55.0)

    # 3d: [D-2, D-1, D] = [56, 58, 60] -> n=3, mean=58.0
    assert comp.rolling_3d_n == 3
    assert comp.rolling_3d_mean == pytest.approx(58.0)


def test_seven_day_mean_is_scored_on_the_nights_before_its_seven_and_needs_five_nights():
    # D-28..D-7: mostly 48, 50, 52 -> median 50; the last six history nights and today run 54,
    # so the 7-day mean is 54 and its z sits on that reference's own robust scale.
    history = _observed([48.0, 50.0, 52.0] * 7 + [50.0] + [54.0] * 6)
    comp = compute_one_baseline(observed_value=54.0, history=history, cfg=BAND_CFG["resting_hr"])
    assert comp.rolling_7d_mean == pytest.approx(54.0)
    assert (comp.rolling_7d_ref_median, comp.rolling_7d_ref_n) == (50.0, 22)
    assert comp.z_rolling_7d == pytest.approx((54.0 - comp.rolling_7d_ref_median) / comp.rolling_7d_ref_spread)
    assert comp.deviation_rolling_7d == DeviationLevel.HIGH_MILD
    # Four observed nights of seven are not a persistent reading.
    sparse = history[:-6] + _missing(3) + _observed([54.0] * 3)
    comp = compute_one_baseline(observed_value=54.0, history=sparse, cfg=BAND_CFG["resting_hr"])
    assert comp.rolling_7d_n == 4
    assert comp.z_rolling_7d is None and comp.deviation_rolling_7d is None


def test_seven_day_mean_of_an_ln_metric_is_scored_in_ln_space():
    history = _observed([54.0, 66.0] * 17)
    comp = compute_one_baseline(observed_value=48.0, history=history, cfg=BAND_CFG["overnight_hrv"])
    expected = (math.log(comp.rolling_7d_mean) - math.log(comp.rolling_7d_ref_median)) / comp.rolling_7d_ref_spread
    assert comp.z_rolling_7d == pytest.approx(expected, rel=1e-6)


# ---------------------------------------------------------------------------
# The 7-day mean's reference: the 28 nights before its seven (WORKLOG D234, E-S217)
# ---------------------------------------------------------------------------

#: 28 nights of resting HR at the athlete's level: the quantiles of a normal at 50 bpm with an SD of
#: 3, shuffled once, so the reference has a continuous spread, as real nights do (above the floor).
REFERENCE = [statistics.NormalDist(50.0, 3.0).inv_cdf((i + 0.5) / 28) for i in range(28)]
random.Random(7).shuffle(REFERENCE)
LEVEL = statistics.median(REFERENCE)
ROBUST_SD = MAD_TO_SIGMA * statistics.median(abs(v - LEVEL) for v in REFERENCE)
RHR = BAND_CFG["resting_hr"]


def test_a_one_sd_step_over_seven_nights_reads_mild_on_the_nights_before_them_not_on_the_overlap():
    """The science's case (pre-review, 1c): 28 nights at the athlete's level, then seven a flat
    step just over one robust SD up. Against D-34..D-7, which holds none of the seven, the 7-day
    mean reads MILD. Against D-28..D-1, which holds six of them, the median and the spread move
    toward the step and the same mean reads under 1.0: the pull the 7-day mean had on its own
    nights before WORKLOG D234."""
    stepped = LEVEL + 1.01 * ROBUST_SD
    comp = compute_one_baseline(observed_value=stepped, history=_observed(REFERENCE + [stepped] * 6), cfg=RHR)
    assert (comp.rolling_7d_mean, comp.rolling_7d_n) == (pytest.approx(stepped), 7)
    assert (comp.rolling_7d_ref_median, comp.rolling_7d_ref_n) == (pytest.approx(LEVEL), 28)
    assert comp.rolling_7d_ref_spread == pytest.approx(ROBUST_SD)
    assert comp.z_rolling_7d == pytest.approx(1.01)
    assert comp.deviation_rolling_7d == DeviationLevel.HIGH_MILD
    overlapping = (comp.rolling_7d_mean - comp.chronic_median) / comp.chronic_spread
    assert overlapping < 1.0 and comp.chronic_median > LEVEL


def test_the_reference_is_exactly_the_28_nights_d34_to_d7():
    """A night missing from D-34..D-7 leaves the reference 27 nights; one missing from the mean's
    own seven, or older than D-34, leaves it 28."""
    nights = [LEVEL, *REFERENCE, *[LEVEL] * 6]  # D-35..D-1
    for back, n in ((35, 28), (34, 27), (7, 27), (6, 28), (1, 28)):
        history = _observed(nights)
        history[35 - back] = HistoryPoint(status=WellnessStatus.MISSING_WORN_NO_SIGNAL, value=None)
        assert compute_one_baseline(LEVEL, history, RHR).rolling_7d_ref_n == n, back


def test_an_ill_stretch_leaves_the_reference_which_reaches_back_at_most_to_d62():
    """Seven ill nights inside D-34..D-7 leave the reference, which reaches back for 28 nights
    outside them, to D-41. With every night from D-61 to D-7 ill,
    the reach ends at D-62 (``ILL_REACH_DAYS`` before D-7): its one night, never D-63's."""
    nights = REFERENCE * 3  # 84 nights, D-84..D-1

    def history(ill_backs: range) -> list[HistoryPoint]:
        return [HistoryPoint(status=WellnessStatus.OBSERVED, value=v, ill=84 - i in ill_backs)
                for i, v in enumerate(nights)]

    comp = compute_one_baseline(LEVEL, history(range(14, 21)), RHR)
    picked = [nights[84 - back] for back in (*range(41, 20, -1), *range(13, 6, -1))]  # D-41..D-21, D-13..D-7
    assert (comp.rolling_7d_ref_n, comp.rolling_7d_ref_median) == (28, pytest.approx(statistics.median(picked)))
    assert ILL_REACH_DAYS + ROLLING_7D_REFERENCE_OFFSET + 1 == 63
    assert compute_one_baseline(LEVEL, history(range(7, 62)), RHR).rolling_7d_ref_n == 1
    assert compute_one_baseline(LEVEL, history(range(7, 63)), RHR).rolling_7d_ref_median is None


def test_rolling_means_hrv_use_log_space_and_back_transform():
    history = _observed([60.0, 62.0, 64.0, 66.0, 68.0, 70.0, 72.0] * 4)
    cfg = BAND_CFG["overnight_hrv"]
    comp = compute_one_baseline(observed_value=74.0, history=history, cfg=cfg)

    expected_geomean = math.exp(statistics.fmean(math.log(v) for v in [70.0, 72.0, 74.0]))
    assert comp.rolling_3d_mean == pytest.approx(expected_geomean)


@pytest.mark.parametrize(
    "chronic_n,expected",
    [
        (0, BaselineStatus.UNAVAILABLE),
        (13, BaselineStatus.UNAVAILABLE),
        (14, BaselineStatus.PROVISIONAL),
        (20, BaselineStatus.PROVISIONAL),
        (21, BaselineStatus.ESTABLISHED),
        (25, BaselineStatus.ESTABLISHED),
        (26, BaselineStatus.STRONG),
        (28, BaselineStatus.STRONG),
    ],
)
def test_ladder_boundaries(chronic_n: int, expected: str):
    observed = _observed([49.0 + (i % 3) for i in range(chronic_n)])
    missing = _missing(28 - chronic_n)
    history = missing + observed  # chronological: missing first, observed last
    cfg = BAND_CFG["resting_hr"]
    comp = compute_one_baseline(observed_value=51.0, history=history, cfg=cfg)
    assert comp.chronic_n == chronic_n
    assert comp.status == expected


def test_no_observation_wins_over_ladder():
    history = _observed([50.0] * 28)
    cfg = BAND_CFG["resting_hr"]
    comp = compute_one_baseline(observed_value=None, history=history, cfg=cfg)
    assert comp.status == BaselineStatus.NO_OBSERVATION
    assert comp.z_acute is None
    assert comp.z_chronic is None


def test_a_band_with_no_spread_is_scored_against_the_floor_neither_refused_nor_forced_normal():
    """A resting HR on the same whole beat for 28 nights has a MAD of zero. It was refused
    (``insufficient_variability``: no z, no band), which blinded every reader of the band.
    Against the floor, one beat of MAD, a beat off reads normal and five beats extreme, and
    the acute band, seven of those nights, reads the same."""
    history = _observed([50.0] * 28)
    cfg = BAND_CFG["resting_hr"]
    one_beat = compute_one_baseline(observed_value=51.0, history=history, cfg=cfg)
    five_beats = compute_one_baseline(observed_value=55.0, history=history, cfg=cfg)

    assert five_beats.chronic_mad_scaled == 0.0
    assert five_beats.chronic_spread == five_beats.acute_spread == cfg.min_spread
    assert one_beat.z_chronic == pytest.approx(1.0 / 1.4826)
    assert one_beat.deviation_chronic == one_beat.deviation_acute == DeviationLevel.NORMAL
    assert five_beats.z_chronic == five_beats.z_acute == pytest.approx(5.0 / 1.4826)
    assert five_beats.deviation_chronic == DeviationLevel.HIGH_EXTREME
    assert five_beats.status == BaselineStatus.STRONG


def test_a_band_at_the_cap_reads_an_ordinary_dip_as_plausible():
    """The toolkit evaluation's case: Body Battery high at the 100 cap, 100 and 99 in turn
    (median 99.5, MAD half a point, a spread of 0.74), read a morning of 82 at z -23.6.
    Against the floor it is a strong dip; the persistence z of a week at the cap is nil."""
    cfg = BAND_CFG["body_battery_high"]
    comp = compute_one_baseline(observed_value=82.0, history=_observed([100.0, 99.0] * 14), cfg=cfg)

    assert comp.chronic_mad_scaled == pytest.approx(1.4826 * 0.5)
    assert comp.chronic_spread == cfg.min_spread == 10.0
    assert comp.z_chronic == pytest.approx(-1.75)
    assert comp.deviation_chronic == DeviationLevel.LOW_STRONG
    assert comp.deviation_rolling_7d == DeviationLevel.NORMAL  # the week, the 82 with it, sits at the cap
    ordinary = compute_one_baseline(observed_value=93.0, history=_observed([100.0, 99.0] * 14), cfg=cfg)
    assert ordinary.deviation_chronic == DeviationLevel.NORMAL  # 6.5 points off a full charge

    efficiency = BAND_CFG["sleep_efficiency"]
    night = compute_one_baseline(
        observed_value=0.94, history=_observed([0.98, 0.99, 0.97, 0.98, 0.985, 0.975, 0.98] * 4), cfg=efficiency,
    )
    assert night.chronic_median == pytest.approx(0.98)
    assert night.z_chronic == pytest.approx(-0.04 / 0.03)  # it read -5.4 against its MAD of 0.005
    assert night.deviation_chronic == DeviationLevel.LOW_MILD


def test_hrv_back_transform_integrity_mad_in_ln_space():
    """Guard: chronic_mad_scaled for HRV must be ln-space scalar, not back-transformed ms."""
    history = _observed([50.0, 70.0] * 14)
    cfg = BAND_CFG["overnight_hrv"]
    comp = compute_one_baseline(observed_value=60.0, history=history, cfg=cfg)
    # If code incorrectly back-transformed MAD: exp(0.25) ≈ 1.28 (ms-adjacent scale).
    # Correct ln-space MAD ≈ 0.249, well below 0.5.
    assert comp.chronic_mad_scaled is not None
    assert 0.0 < comp.chronic_mad_scaled < 0.5


# ---------------------------------------------------------------------------
# Explicit HRV trend signal
# ---------------------------------------------------------------------------


def _hrv_series(end: date, *, low_days: int = 0, drop_ms: float = 12.0) -> dict[date, float]:
    values: dict[date, float] = {}
    for i in range(50):
        d = end - timedelta(days=49 - i)
        baseline = 62.0 + (i % 5) - 2
        values[d] = baseline - (drop_ms if (end - d).days < low_days else 0.0)
    return values


def test_hrv_signal_uses_rolling_trend_persistence_not_daily_points():
    end = date(2026, 7, 10)
    signal = compute_hrv_trend_signal(
        _hrv_series(end, low_days=4),
        window_start=end - timedelta(days=13),
        window_end=end,
    )

    assert signal is not None
    assert signal.state == "concern_candidate"
    assert signal.band == "low_outside"
    assert signal.trend_7d_n == 7
    assert signal.reference_n == 28
    assert signal.low_streak_days == 4
    assert signal.action == "corroboration_required"
    assert signal.trend_7d_geomean_ms == pytest.approx(55.3)


def test_hrv_signal_alarm_is_still_only_a_corroboration_candidate():
    # The reference nights span 60-64 ms, a robust spread of 2.4 %, below HRV's 5 % floor:
    # five endpoints at -2 floored sigma need a fall of about 30 % (an NFOR-sized one).
    end = date(2026, 7, 10)
    signal = compute_hrv_trend_signal(
        _hrv_series(end, low_days=7, drop_ms=18.0),
        window_start=end - timedelta(days=13),
        window_end=end,
    )

    assert signal is not None
    assert signal.state == "alarm_candidate"
    assert signal.severe_low_streak_days == 5
    assert signal.action == "corroboration_required"


def test_hrv_signal_unsynced_today_uses_latest_observed_endpoint():
    end = date(2026, 7, 10)
    values = _hrv_series(end, low_days=5)
    del values[end]
    signal = compute_hrv_trend_signal(
        values,
        window_start=end - timedelta(days=13),
        window_end=end,
    )

    assert signal is not None
    assert signal.as_of == end - timedelta(days=1)
    assert signal.low_streak_days >= 3


def test_hrv_signal_keeps_context_for_early_observed_endpoint():
    window_start = date(2026, 7, 1)
    values = _hrv_series(window_start)
    signal = compute_hrv_trend_signal(
        values,
        window_start=window_start,
        window_end=window_start + timedelta(days=13),
    )
    assert signal is not None
    assert signal.as_of == window_start
    assert signal.reference_n == 28


def test_hrv_signal_reference_sample_gates_are_explicit():
    end = date(2026, 7, 10)
    trend = {end - timedelta(days=i): 55.0 + (i % 2) for i in range(7)}
    reference_dates = [end - timedelta(days=7 + i) for i in range(28)]

    insufficient_values = dict(trend)
    insufficient_values.update({d: 60.0 + (i % 3) for i, d in enumerate(reference_dates[:13])})
    insufficient = compute_hrv_trend_signal(
        insufficient_values,
        window_start=end,
        window_end=end,
    )
    assert insufficient is not None
    assert insufficient.state == "insufficient_data"
    assert insufficient.action == "not_actionable"

    provisional_values = dict(trend)
    provisional_values.update({d: 60.0 + (i % 3) for i, d in enumerate(reference_dates[:18])})
    provisional = compute_hrv_trend_signal(
        provisional_values,
        window_start=end,
        window_end=end,
    )
    assert provisional is not None
    assert provisional.state == "provisional"
    assert provisional.action == "not_actionable"


def test_hrv_signal_with_a_flat_reference_is_scored_against_the_hrv_floor():
    """A reference of 28 identical nights has no spread. It was refused
    (``insufficient_variability``); it is now a band of the HRV floor's width (0.05 ln), so
    a week 17 % down reads well below it."""
    end = date(2026, 7, 10)
    values = {
        end - timedelta(days=i): (50.0 if i < 7 else 60.0)
        for i in range(35)
    }
    signal = compute_hrv_trend_signal(values, window_start=end, window_end=end)

    assert signal is not None
    assert signal.reference_robust_sigma_ln == SPREAD_FLOORS[WellnessMetric.OVERNIGHT_HRV] == 0.05
    assert signal.delta_robust_sigma == pytest.approx((math.log(50.0) - math.log(60.0)) / 0.05, abs=0.01)
    assert signal.band == "low_outside"
    assert signal.state == "concern_candidate"
    assert signal.action == "corroboration_required"
    assert signal.reason is None


def test_hrv_signal_schema_is_closed_and_described():
    schema = HrvTrendSignal.model_json_schema()
    assert schema["additionalProperties"] is False
    assert all("description" in field for field in schema["properties"].values())


def test_the_hrv_method_describes_the_method_and_states_no_rule():
    """The summary's ``hrv_method`` says how ``hrv_trend`` is computed and what its ``noise_95_ms`` is (D281:
    its centre, a field the summary carries, its coverage and the shift it still holds), and nothing more: a result
    states facts, never a rule (.claude/rules/athlete-claude.md). It once ended "HRV alone never changes
    training", a rule that E-S223 (the trials gate on HRV alone) and E-S183 (the headroom gate's one-channel
    veto) contradict."""
    end = date(2026, 7, 10)
    signal = compute_hrv_trend_signal(
        _hrv_series(end, low_days=4), window_start=end - timedelta(days=13), window_end=end,
    )
    clean = UnobservedReport(days_unobserved=0, spans=[], statement="every day observed")
    view = WellnessResult(
        days=[], coverage="14/14 days", summary={}, unobserved=clean, hrv_trend=signal,
    ).summary_view()

    method = view["hrv_method"]
    assert method == (
        "7d mean ln(HRV) vs non-overlapping prior 28d robust reference; streaks cap at 5d; "
        "noise_95_ms: range around reference_median_ms holding 95% of unchanged 7d means for independent nights "
        "(fewer if correlated); 83% of true 0.5-sigma week shifts land inside"
    )
    assert not re.search(r"\b(?:never|alone|training|should|must|needs?)\b", method, re.IGNORECASE)
    assert view["hrv_trend"]["band"] == "low_outside"
    assert {"reference_median_ms", "noise_95_ms"} <= set(view["hrv_trend"])


def test_noise_alone_puts_an_unchanged_week_outside_the_band_on_a_quarter_to_a_third_of_days():
    """E-S253: nightly ln HRV drawn independent and Gaussian, with no real change, puts the 7-day
    mean outside the ±0.5 band of the 28 nights before it on about 0.29 of days (a band whose centre
    and spread were known: 0.19). Seeded, 3,000 series of 35 invented nights, each scored at its
    last night by ``compute_hrv_trend_signal``; a nightly SD of 0.17 ln keeps the 0.05 ln floor from
    binding."""
    rng = random.Random(253)
    end = date(2026, 7, 10)
    nights = HRV_REFERENCE_DAYS + HRV_TREND_DAYS
    bands: list[str | None] = []
    for _ in range(3000):
        values = {end - timedelta(days=i): math.exp(rng.gauss(4.1, 0.17)) for i in range(nights)}
        signal = compute_hrv_trend_signal(values, window_start=end, window_end=end)
        assert signal is not None and signal.trend_7d_n == 7 and signal.reference_n == 28
        bands.append(signal.band)

    assert set(bands) == {"low_outside", "typical", "high_outside"}
    outside = sum(band != "typical" for band in bands) / len(bands)
    assert 0.25 <= outside <= 0.33


# ---------------------------------------------------------------------------
# Hand-verified number (test_non_hrv_happy_path_median_mad)
# ---------------------------------------------------------------------------
# Pattern: 28 history points = [48, 50, 52] * 9 + [50].
# Sorted: nine 48s, ten 50s, nine 52s.
# median([48]*9 + [50]*10 + [52]*9) = (50+50)/2 = 50.0 ✓
# Absolute deviations from 50: nine 2s, ten 0s, nine 2s → sorted: [0]*10 + [2]*18.
# median of 28 deviations: positions 14 and 15 (1-indexed) = 2 and 2 → MAD = 2.0.
# mad_scaled = 1.4826 * 2.0 = 2.9652.
# z_chronic for observed=56: (56-50) / 2.9652 ≈ 2.023 > 2.0 (threshold_extreme) → HIGH_EXTREME.

def test_hand_verified_z_value():
    """Verify exact z_chronic value for the happy-path fixture (hand-computed)."""
    history = _observed([48.0, 50.0, 52.0] * 9 + [50.0])
    cfg = BAND_CFG["resting_hr"]
    comp = compute_one_baseline(observed_value=56.0, history=history, cfg=cfg)
    # z = (56 - 50) / (1.4826 * 2) = 6 / 2.9652 ≈ 2.0236
    expected_z = 6.0 / (1.4826 * 2.0)
    assert comp.z_chronic == pytest.approx(expected_z, rel=1e-6)
    # 2.0236 > threshold_extreme=2.0 → HIGH_EXTREME
    assert comp.deviation_chronic == DeviationLevel.HIGH_EXTREME
