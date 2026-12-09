"""A recorded illness leaves the 28-day references (WORKLOG D220; the sport-science pre-review's
"must change" 2, E-S200).

The days inside a recorded illness leave each metric's chronic band and the HRV trend's reference,
which reach back (at most ``ILL_REACH_DAYS``) for 28 days outside it; the days left out are counted
as an ``ill`` gap. Each night's own reading and z, the 7-day mean, the acute band and the HRV
trend's seven nights keep them. Without illness days every reference is what it always was.

The science's case: 28 nights at the athlete's level (a normal sample, robust SD about 45 min of
sleep), then 7 ill nights at +2.5 SD. In the reference, the ill week shifts the median and widens
the spread, so the first night after, one robust SD out, read normal; left out, it reads mild.
Made-up numbers only.
"""

from __future__ import annotations

import math
import random
import statistics
from datetime import date, timedelta

from traen.analytics.wellness_view import (
    BAND_CFG,
    HRV_ILL_CONTEXT_DAYS,
    ILL_GAP,
    ILL_REACH_DAYS,
    DeviationLevel,
    HistoryPoint,
    WellnessReading,
    compute_hrv_trend_signal,
    compute_one_baseline,
    daily_baselines,
    reference_days,
)
from traen.db.models import WellnessMetric, WellnessStatus

LEVEL, SD = 450.0, 45.0
#: 28 nights at the athlete's level: the normal's quantiles, shuffled once.
NORMAL = [statistics.NormalDist(LEVEL, SD).inv_cdf((i + 0.5) / 28) for i in range(28)]
random.Random(7).shuffle(NORMAL)
ILL = [LEVEL + 2.5 * SD] * 7
#: The first night after: just over one robust SD above the level (the quantiles' MAD is 45.07).
AFTER = LEVEL + 1.05 * SD
CFG = BAND_CFG["sleep_duration"]  # its floor, 20 min, sits below this band's spread


def _points(values: list[float], *, ill: bool = False) -> list[HistoryPoint]:
    return [HistoryPoint(status=WellnessStatus.OBSERVED.value, value=v, ill=ill) for v in values]


def test_an_ill_week_kept_in_the_reference_reads_the_night_after_as_normal():
    kept = compute_one_baseline(AFTER, _points(NORMAL) + _points(ILL), CFG)
    assert kept.deviation_chronic == DeviationLevel.NORMAL
    assert kept.chronic_median > LEVEL + 15  # shifted up by the ill week
    assert kept.gap_counts == {}


def test_left_out_the_night_after_reads_at_least_mild_and_seven_nights_are_counted_out():
    left = compute_one_baseline(AFTER, _points(NORMAL) + _points(ILL, ill=True), CFG)
    assert left.deviation_chronic == DeviationLevel.HIGH_MILD
    assert left.chronic_median == LEVEL and left.chronic_n == 28
    assert left.gap_counts == {ILL_GAP: 7}


def test_the_ill_nights_stay_in_the_acute_band_and_the_seven_day_mean():
    kept = compute_one_baseline(AFTER, _points(NORMAL) + _points(ILL), CFG)
    left = compute_one_baseline(AFTER, _points(NORMAL) + _points(ILL, ill=True), CFG)
    assert (left.acute_median, left.acute_n, left.rolling_7d_mean, left.rolling_7d_n) == (
        kept.acute_median, kept.acute_n, kept.rolling_7d_mean, kept.rolling_7d_n)
    assert left.rolling_7d_mean > LEVEL + SD  # six ill nights and the night after


def test_an_ill_night_keeps_its_own_reading_and_z_against_the_reference_without_illness():
    left = compute_one_baseline(ILL[0], _points(NORMAL) + _points(ILL[:3], ill=True), CFG)
    assert left.observed_value == ILL[0]
    assert left.z_chronic is not None and left.z_chronic > 2.0  # its own z, against the clean band


def test_with_no_ill_night_the_band_is_the_last_28_days_as_always():
    history = _points([LEVEL - 100.0] * 20) + _points(NORMAL)  # 48 points, the older 20 far off
    assert compute_one_baseline(AFTER, history, CFG) == compute_one_baseline(AFTER, _points(NORMAL), CFG)


def test_the_reference_reaches_back_at_most_56_days():
    assert ILL_REACH_DAYS == 56
    # 40 ill days in the last 56: 16 days outside it are all the reach holds.
    days, skipped = reference_days(date(2026, 12, 1), 28, {date(2026, 12, 1) - timedelta(days=n) for n in range(40)})
    assert (len(days), skipped) == (16, 40)
    assert days[0] == date(2026, 12, 1) - timedelta(days=55)


def test_daily_baselines_take_the_ill_days_as_an_input():
    """The window builder marks each day, reaches back over the illness, and counts the gap."""
    day0 = date(2026, 11, 30)
    values = NORMAL + ILL
    first = day0 - timedelta(days=len(values))
    readings = {
        (first + timedelta(days=i), "sleep_duration"): WellnessReading(
            first + timedelta(days=i), WellnessMetric.SLEEP_DURATION, WellnessStatus.OBSERVED, v)
        for i, v in enumerate(values)
    }
    readings[(day0, "sleep_duration")] = WellnessReading(day0, WellnessMetric.SLEEP_DURATION, WellnessStatus.OBSERVED,
                                                         AFTER)
    ill = {day0 - timedelta(days=n) for n in range(1, 8)}
    (without,) = daily_baselines(readings, "sleep_duration", [day0], today=day0 + timedelta(days=1), cfg=CFG)
    (with_ill,) = daily_baselines(readings, "sleep_duration", [day0], today=day0 + timedelta(days=1), cfg=CFG,
                                  ill_days=ill)
    assert without.deviation_chronic == DeviationLevel.NORMAL and without.gap_counts == {}
    assert with_ill.deviation_chronic == DeviationLevel.HIGH_MILD and with_ill.gap_counts == {ILL_GAP: 7}


def test_the_hrv_reference_leaves_the_ill_nights_out_and_says_how_many():
    """The trend's 7 nights keep them; its 28-day reference reaches back past them."""
    endpoint = date(2026, 12, 9)
    nd = statistics.NormalDist(math.log(60.0), 0.15)
    level = [math.exp(nd.inv_cdf((i + 0.5) / 28)) for i in range(28)]
    random.Random(3).shuffle(level)
    values: dict[date, float] = {}
    ill_days: set[date] = set()
    day = endpoint - timedelta(days=HRV_ILL_CONTEXT_DAYS)
    for v in level + level:  # 56 nights at the level
        values[day] = v
        day += timedelta(days=1)
    while day <= endpoint - timedelta(days=7):  # the reference's last days: an illness, HRV low
        values[day] = 40.0
        ill_days.add(day)
        day += timedelta(days=1)
    while day <= endpoint:
        values[day] = 60.0
        day += timedelta(days=1)
    kept = compute_hrv_trend_signal(values, window_start=endpoint, window_end=endpoint)
    left = compute_hrv_trend_signal(values, window_start=endpoint, window_end=endpoint, ill_days=ill_days)
    assert kept.reference_ill_nights is None and left.reference_ill_nights == len(ill_days)
    assert left.reference_n == 28
    assert left.reference_median_ms is not None and kept.reference_median_ms is not None
    assert abs(left.reference_median_ms - 60.0) < 1.0 < abs(kept.reference_median_ms - 60.0)
    assert left.trend_7d_geomean_ms == kept.trend_7d_geomean_ms  # the trend's own nights are untouched
