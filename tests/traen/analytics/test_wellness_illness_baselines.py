"""A recorded illness leaves the 28-day references (WORKLOG D221; the sport-science pre-review's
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

import time_machine

from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_items.test_illness_days import CLOCK, TODAY, _illness
from tests.traen.wellness_fixtures import add_garmin_day
from traen.analytics import plan_measures as pm
from traen.analytics.week import wellness_flags_for_days
from traen.analytics.wellness_view import (
    BAND_CFG,
    HRV_CONTEXT_DAYS,
    HRV_ILL_CONTEXT_DAYS,
    ILL_GAP,
    ILL_REACH_DAYS,
    BaselineStatus,
    DeviationLevel,
    HistoryPoint,
    WellnessReading,
    compute_hrv_trend_signal,
    compute_one_baseline,
    daily_baselines,
    get_wellness_view,
    reference_days,
    reference_reach,
)
from traen.db.models import WellnessMetric, WellnessStatus
from traen.db.session import open_session
from traen.schemas.plan_items import RestingHrMeasure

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


def test_with_no_ill_night_the_bands_are_the_last_28_and_the_28_before_the_seven_as_always():
    """The chronic band reads D-28..D-1 and the 7-day mean's reference D-34..D-7: a night older than
    that moves neither."""
    recent = _points(NORMAL + NORMAL[:6])  # D-34..D-1
    history = _points([LEVEL - 100.0] * 20) + recent  # 54 points, the older 20 far off
    assert compute_one_baseline(AFTER, history, CFG) == compute_one_baseline(AFTER, recent, CFG)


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


# ── a reach wholly inside an illness: no reference, never a failure ──────────
# An illness left open with its onset over 56 days back covers every day a reference may reach.


def test_a_reach_wholly_inside_an_illness_holds_no_reference_day():
    end = date(2026, 12, 1)
    assert reference_days(end, 28, {end - timedelta(days=n) for n in range(ILL_REACH_DAYS)}) == ([], ILL_REACH_DAYS)


def test_a_chronic_band_with_every_point_ill_is_unavailable():
    left = compute_one_baseline(AFTER, _points(NORMAL + NORMAL, ill=True), CFG)
    assert (left.chronic_n, left.chronic_median, left.z_chronic) == (0, None, None)
    assert left.status == BaselineStatus.UNAVAILABLE and left.gap_counts == {ILL_GAP: ILL_REACH_DAYS}


def test_an_hrv_reference_with_every_night_ill_is_insufficient():
    endpoint = date(2026, 12, 9)
    values = {endpoint - timedelta(days=n): 60.0 for n in range(HRV_ILL_CONTEXT_DAYS + 1)}
    signal = compute_hrv_trend_signal(values, window_start=endpoint, window_end=endpoint, ill_days=set(values))
    assert signal.state == "insufficient_data" and signal.reference_n == 0
    assert signal.trend_7d_n == 7  # the trend keeps its ill nights


def _open_illness_over_the_reach() -> dict[date, str]:
    """An illness still open, its onset 70 days back, with a synced night on each of its days."""
    first = TODAY - timedelta(days=70)
    with open_session() as s:
        seed_item(s, "i_illlong00001", _illness("active", first))
        day = first
        while day <= TODAY:
            add_garmin_day(s, day)
            day += timedelta(days=1)
    return {first + timedelta(days=n): "i_illlong00001" for n in range((TODAY - first).days + 1)}


def test_the_resting_hr_measure_with_no_reference_day_left_is_unavailable_and_says_why():
    _open_illness_over_the_reach()
    with time_machine.travel(CLOCK, tick=False), open_session() as s:
        value = pm.print_resting_hr(s, RestingHrMeasure(measure="resting_hr"), on=TODAY)
    assert not value.available
    assert value.missing == (f"no reference: each of the {ILL_REACH_DAYS} days to "
                             f"{(TODAY - timedelta(days=7)).isoformat()} lies inside a recorded illness")
    assert (value.reference_from, value.reference_to, value.n_28d, value.median_28d) == (None, None, 0, None)
    assert value.ill_left_out == ILL_REACH_DAYS
    assert value.day_value is not None and value.n_7d == 7  # the day and its week still printed


def test_the_wellness_view_and_the_week_flags_with_every_reference_day_ill_read_no_band():
    ill = _open_illness_over_the_reach()
    with open_session() as s:
        view = get_wellness_view(s, days=7, end_date=TODAY, today=TODAY, ill_days=ill)
        flags = wellness_flags_for_days(s, TODAY - timedelta(days=6), TODAY, today=TODAY, ill_days=ill)
    resting = view.days[-1].baselines["resting_hr"]
    assert resting.status == BaselineStatus.UNAVAILABLE and resting.gap_counts == {ILL_GAP: ILL_REACH_DAYS}
    assert view.hrv_trend.state == "insufficient_data" and view.hrv_trend.reference_n == 0
    assert flags == []  # no band, so no flag


def test_the_reach_is_the_oldest_reference_walk_of_the_window():
    """Without illness: the 7-day mean's reference of the first day reads the 28 days before its
    seven (D-34..D-7), and the HRV reference of the oldest endpoint its persistence may read, four
    days earlier, the 28 days ending 7 before that: the trend's whole context. Three ill days inside
    the walk push it back by three."""
    first = date(2026, 12, 3)
    assert reference_reach(first, ["resting_hr"], set()) == first - timedelta(days=34)
    assert reference_reach(first, ["resting_hr", "overnight_hrv"], set()) == first - timedelta(days=HRV_CONTEXT_DAYS)
    ill = {first - timedelta(days=n) for n in (20, 21, 22)}
    assert reference_reach(first, ["resting_hr"], ill) == first - timedelta(days=37)
