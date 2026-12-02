"""Today's Overnight panel on the week review's rule (``traen.pages.dashboard.readiness``).

The panel marks what ``execution_flags.adverse_wellness_days`` reads on one day, through the same
functions; one persistent channel or one night is a factual line, never a chip. Every series
here is synthetic. A flat series has no spread, so each band is scored against its metric's
floor (``wellness_view.SPREAD_FLOORS``): a shift of k floors is a z of exactly k, which the
boundary tests use.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import get_args

from traen.analytics.execution_flags import adverse_wellness_days, persistent_channel
from traen.analytics.week import WellnessFlag, wellness_flags_for_days
from traen.analytics.wellness_view import SPREAD_FLOORS, HrvTrendState
from traen.db.models import (
    METRIC_ATTRIBUTES,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.pages.dashboard import readiness as rd
from traen.pages.dashboard._text import day_label

HRV = WellnessMetric.OVERNIGHT_HRV
RHR = WellnessMetric.RESTING_HR
SLEEP = WellnessMetric.SLEEP_DURATION
SCORE = WellnessMetric.SLEEP_SCORE
#: Each channel metric's flat level.
LEVEL = {HRV: 60.0, RHR: 48.0, SLEEP: 450.0, SCORE: 80.0}
AS_OF = date(2026, 6, 18)
YESTERDAY = AS_OF - timedelta(days=1)
ALL_CLEAR = rd.ALL_CLEAR
SHORT_WEEK = "too few nights in the last 7 days"
#: An adverse day of an HRV concern and a resting HR rise: each channel's direction and length.
ADVERSE_HRV_AND_RHR = (
    "HRV: 7-day average below your usual range for 3 or more days. "
    "Resting HR: 7-day average above your usual range."
)


def _seed(session, day: date, values: dict[WellnessMetric, float]) -> None:
    for metric, value in values.items():
        unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[metric]
        session.add(WellnessObservation(
            date=day, metric=metric, status=WellnessStatus.OBSERVED, value=value,
            unit=unit, source_kind=source_kind, evidence_tier=evidence_tier,
            quality={}, source_endpoint="test",
        ))


def _seed_flat(*, nights: int = 60, end: date = AS_OF, shifts=None, metrics=tuple(LEVEL)) -> None:
    """``nights`` flat nights of ``metrics`` ending ``end``; ``shifts(metric, back)`` returns the
    night's value in place of the level (``back`` nights before ``end``), or None for the level."""
    with open_session() as s:
        for back in range(nights):
            values = {}
            for metric in metrics:
                shifted = shifts(metric, back) if shifts else None
                values[metric] = LEVEL[metric] if shifted is None else shifted
            _seed(s, end - timedelta(days=back), values)


def _read(as_of: date = AS_OF):
    with open_session() as s:
        return rd.build_readiness(s, as_of=as_of)


def _rows(view) -> dict:
    return {m.key: m for m in view.metrics}


def _chipped(view) -> set[str]:
    return {m.key for m in view.metrics if m.flag == "off_range"}


def _floors(metric: WellnessMetric, k: float) -> float:
    """The level shifted by ``k`` of the metric's spread floor: a z of ``k`` on a flat band."""
    return LEVEL[metric] + k * SPREAD_FLOORS[metric]


def _hrv_drop(nights: int):
    """HRV at 50 ms on the last ``nights`` nights: with five, the trend's endpoints are low five
    days running (concern; only two at -2 sigma, so not alarm)."""
    return lambda metric, back: 50.0 if metric is HRV and back < nights else None


def test_fmt_sleep():
    assert rd._fmt_sleep(430.0) == "7:10 h"
    assert rd._fmt_sleep(425.0) == "7:05 h"
    assert rd._fmt_sleep(60.0) == "1:00 h"


def test_every_hrv_trend_state_has_one_reading_in_the_summary():
    """Each state the trend can be in is said one way: a line when the 7-day average is outside the
    range, the reason when it is unscored, the all-clear when it is typical. A reference with no
    spread is scored against the HRV floor (toolkit evaluation item 8), so the line for an
    unscorable reference went with its state."""
    said = [set(rd.HRV_STATE_COPY), set(rd._HRV_UNSCORED), {"typical"}]
    assert set().union(*said) == set(get_args(HrvTrendState)) and sum(map(len, said)) == len(get_args(HrvTrendState))


def test_no_line_on_the_panel_advises_or_says_a_channel_stayed():
    """The panel states where a reading stands (E-S183): no advice, and no "stayed", since the
    HRV streak counts endpoints of overlapping 7-day windows, not independent nights. Every line is
    the summary's, so each kind of line is read: the HRV states, the reasons, the all-clear and the
    resting HR and sleep lines."""
    flag = WellnessFlag
    sleep_lines = [
        rd._seven_day_line([flag(date=AS_OF, metric=metric, level=level, basis="7d_mean", z=1.2, observed=0.0)])
        for metric in ("sleep_duration", "sleep_score") for level in ("low_mild", "high_mild")
    ]
    lines = [*rd.HRV_STATE_COPY.values(), rd._NO_HISTORY, rd._SHORT_WEEK, rd.ALL_CLEAR, *sleep_lines,
             *(f"one night {side} your usual range" for side in rd._SIDE.values())]
    for line in lines:
        assert not {"check", "stayed", "attention", "should", "rest", "consider"} & set(line.lower().split()), line
    assert rd.HRV_STATE_COPY["concern_candidate"] == "7-day average below your usual range for 3 or more days"
    assert rd.HRV_STATE_COPY["alarm_candidate"] == "7-day average well below your usual range for 5 or more days"


def test_build_readiness_picks_latest_wellness():
    """Twenty nights: resting HR and sleep are scored, the HRV trend has too short a reference, and
    the summary names it instead of the all-clear."""
    _seed_flat(nights=20, metrics=(HRV, RHR, SLEEP))
    out = _read()
    rows = _rows(out)
    assert rows["hrv"].value == "60 ms" and rows["hrv"].stale is False and rows["hrv"].as_of == AS_OF
    assert rows["hrv"].label == "HRV" and rows["resting_hr"].value == "48 bpm" and rows["sleep"].value == "7:30 h"
    assert "form" not in rows and _chipped(out) == set()
    assert out.as_of == out.read_day == AS_OF and out.summary == "HRV: too few nights in the last 4 weeks."


def test_build_readiness_stale_when_old():
    """The newest night is five days old: the row is greyed and dated, and the summary says when
    the last reading was, no all-clear."""
    _seed_flat(nights=16, end=AS_OF - timedelta(days=5), metrics=(HRV,))
    out = _read()
    hrv = _rows(out)["hrv"]
    assert hrv.stale is True and hrv.as_of == AS_OF - timedelta(days=5) and out.read_day is None
    assert out.summary == f"No reading since {day_label(AS_OF - timedelta(days=5))}."


def test_a_flat_series_is_the_usual_range_and_the_all_clear():
    """Sixty identical nights: every band has no spread and is scored against its floor (toolkit
    evaluation item 8), and all three channels scored within the range give the all-clear."""
    _seed_flat()
    out = _read()
    rows = _rows(out)
    assert {row.flag for row in rows.values()} == {None} and out.summary == ALL_CLEAR


def test_build_readiness_none_on_empty_db():
    assert _read() is None


def test_the_chips_are_the_adverse_days_channels_on_every_day_of_a_series():
    """Parity: on each of 40 days of a noisy series with a resting-HR rise, an HRV fall and later a
    short-sleep spell, the rows Today chips are exactly the channels ``adverse_wellness_days``
    returns for that day from the week summary's flags, and none on a day it does not return."""
    first = AS_OF - timedelta(days=79)
    cycle = (0, 1, -1, 0, 2, -2, 0)  # every 7 nights sum to zero: a 7-day mean sits on the level
    step = {HRV: 4.0, RHR: 1.0, SLEEP: 30.0, SCORE: 3.0}
    with open_session() as s:
        for i in range(80):
            values = {metric: LEVEL[metric] + cycle[i % 7] * step[metric] for metric in LEVEL}
            if 50 <= i <= 62:
                values[RHR] += 4.0
            if 52 <= i <= 64:
                values[HRV] = round(values[HRV] * 0.75)
            if 68 <= i <= 76:
                values[SLEEP] -= 70.0
            _seed(s, first + timedelta(days=i), values)
    adverse_days = one_channel_days = 0
    for i in range(40, 80):
        day = first + timedelta(days=i)
        with open_session() as s:
            flags = wellness_flags_for_days(s, day, day, today=day)
            out = rd.build_readiness(s, as_of=day)
        expected = {persistent_channel(f) for f in adverse_wellness_days(flags).get(day, [])}
        assert _chipped(out) == expected, day
        adverse_days += bool(expected)
        one_channel_days += not expected and len({persistent_channel(f) for f in flags} - {None}) == 1
    assert adverse_days >= 3 and one_channel_days >= 3  # the series holds both kinds of day


def test_an_hrv_concern_alone_is_a_line_and_with_a_resting_hr_rise_both_rows_chip():
    _seed_flat(shifts=_hrv_drop(5))
    out = _read()
    assert _chipped(out) == set()
    assert out.summary == "HRV: 7-day average below your usual range for 3 or more days."

    with open_session() as s:  # resting HR's last 7 nights 1.2 floors up: its 7-day mean HIGH_MILD
        for back in range(7):
            row = s.query(WellnessObservation).filter_by(date=AS_OF - timedelta(days=back), metric=RHR).one()
            row.value = _floors(RHR, 1.2)
    out = _read()
    assert _chipped(out) == {"hrv", "resting_hr"}
    # The rows carry figures alone, so the sentence says which way each channel is off and how long.
    assert out.summary == ADVERSE_HRV_AND_RHR


def test_a_resting_hr_7_day_mean_counts_from_one_floor_above_the_range():
    """The 7-day mean persists from MILD, |z| 1.00, as the week review reads it: 0.99 is in range.
    An exact 1.00 floor lands a hair under 1 in floating point, so the shift is 1.00 floors plus
    a nanobeat."""
    def rhr_up(k):
        return lambda metric, back: _floors(RHR, k) if metric is RHR and back < 7 else None

    _seed_flat(shifts=rhr_up(0.99))
    with open_session() as s:
        assert not [f for f in wellness_flags_for_days(s, AS_OF, AS_OF, today=AS_OF) if f.basis == "7d_mean"]
    out = _read()
    assert out.summary == ALL_CLEAR

    with open_session() as s:
        s.query(WellnessObservation).delete()
    _seed_flat(shifts=lambda metric, back: (
        _floors(RHR, 1.0) + 1e-9 if metric is RHR and back < 7 else None))
    with open_session() as s:
        (flag,) = [f for f in wellness_flags_for_days(s, AS_OF, AS_OF, today=AS_OF) if f.basis == "7d_mean"]
    assert (flag.metric, flag.level, flag.z) == ("resting_hr", "high_mild", 1.0)
    out = _read()
    assert _chipped(out) == set() and out.summary == "Resting HR: 7-day average above your usual range."


def test_one_extreme_night_is_a_line_and_no_chip():
    """Resting HR three floors up on the last night only: HIGH_EXTREME for the night, its 7-day mean
    in range (3/7 of a floor)."""
    _seed_flat(shifts=lambda metric, back: _floors(RHR, 3.0) if metric is RHR and back == 0 else None)
    out = _read()
    assert _rows(out)["resting_hr"].flag is None
    assert out.summary == f"Resting HR: one night above your usual range. {ALL_CLEAR}"


def test_a_low_7_day_sleep_score_makes_the_sleep_channel_and_the_line_names_the_score():
    _seed_flat(shifts=lambda metric, back: _floors(SCORE, -1.2) if metric is SCORE and back < 7 else None)
    with open_session() as s:
        flags = wellness_flags_for_days(s, AS_OF, AS_OF, today=AS_OF)
    assert [(f.metric, f.level) for f in flags if persistent_channel(f)] == [("sleep_score", "low_mild")]
    out = _read()
    sleep = _rows(out)["sleep"]
    assert sleep.value == "7:30 h"
    assert _chipped(out) == set()
    assert out.summary == "Sleep: 7-day sleep score below your usual range."


def test_a_night_not_synced_yet_reads_the_day_before_with_its_date():
    """Today's night is not in; yesterday was adverse (HRV concern, resting HR's 7-day mean up):
    yesterday is read and dated, never the all-clear."""
    yesterday = AS_OF - timedelta(days=1)

    def shifts(metric, back):
        if metric is RHR and back < 7:
            return _floors(RHR, 1.2)
        return _hrv_drop(5)(metric, back)

    _seed_flat(end=yesterday, shifts=shifts)
    out = _read()
    assert _chipped(out) == {"hrv", "resting_hr"}
    assert out.summary == f"Latest reading, {day_label(yesterday)}. {ADVERSE_HRV_AND_RHR}"


def test_a_channel_too_short_to_score_is_named_and_withholds_the_all_clear():
    """An HRV reference of 18 nights is provisional; a resting HR with 10 nights has no band. Each
    is named in the summary, which never says all clear."""
    _seed_flat(metrics=(RHR, SLEEP, SCORE))
    _seed_flat(nights=25, metrics=(HRV,))
    out = _read()
    assert out.summary == "HRV: too few nights in the last 4 weeks."

    with open_session() as s:
        s.query(WellnessObservation).delete()
    _seed_flat(metrics=(HRV, SLEEP, SCORE))
    _seed_flat(nights=10, metrics=(RHR,))
    out = _read()
    assert out.summary == "Resting HR: too few nights in the last 4 weeks."


def test_a_channel_with_no_reading_on_the_day_read_is_named():
    """No day in the window holds all three channels (HRV stops three days back): the newest day
    with any is read, and HRV is named as unread on it, never the all-clear."""
    _seed_flat(metrics=(RHR, SLEEP, SCORE))
    _seed_flat(metrics=(HRV,), end=AS_OF - timedelta(days=3))
    out = _read()
    assert out.read_day == AS_OF and _rows(out)["hrv"].stale is True
    assert out.summary == f"HRV: no reading on {day_label(AS_OF)}."


def test_one_low_hrv_night_holds_an_hrv_concern():
    """A known property, not a choice (E-S183): one night 3.6 robust sigma (ln) under a flat
    reference pulls each 7-day trend that holds it 0.51 sigma low, so three endpoints running read
    as a concern from a single night. HRV alone, so no chip."""
    low = math.exp(math.log(LEVEL[HRV]) - 3.6 * SPREAD_FLOORS[HRV])
    _seed_flat(shifts=lambda metric, back: low if metric is HRV and back == 2 else None)
    out = _read()
    assert _chipped(out) == set() and out.summary == f"HRV: {rd.HRV_STATE_COPY['concern_candidate']}."


def _clear() -> None:
    with open_session() as s:
        s.query(WellnessObservation).delete()


# --- the post-review's science: every 7-day reading the panel checks, and why one is unscored ---


def test_a_7_day_mean_on_the_side_that_is_not_adverse_is_a_line_and_withholds_the_all_clear():
    """Resting HR 1.2 floors low, or sleep 1.2 floors long, over the last 7 nights: the week summary
    flags the 7-day mean (``low_mild`` / ``high_mild``), which is no channel of an adverse day but is
    outside the range, so the row says so, with no chip, and the all-clear is not given."""
    for metric, k, key, name, level, line in (
        (RHR, -1.2, "resting_hr", "Resting HR", "low_mild", "7-day average below your usual range"),
        (SLEEP, 1.2, "sleep", "Sleep", "high_mild", "7-day average above your usual range"),
    ):
        _clear()
        _seed_flat(shifts=lambda m, back, metric=metric, k=k: _floors(metric, k) if m is metric and back < 7 else None)
        with open_session() as s:
            flags = wellness_flags_for_days(s, AS_OF, AS_OF, today=AS_OF)
        assert [(f.metric, f.level) for f in flags if f.basis == "7d_mean"] == [(metric.value, level)]
        out = _read()
        assert _chipped(out) == set()
        assert out.summary == f"{name}: {line}." and ALL_CLEAR not in out.summary


def test_a_week_with_three_nights_missing_is_a_short_week_not_a_short_history():
    """Sixty nights with 3 of the last 7 missing: each 7-day reading has 4 nights, under its 5, while
    every reference is long, so the reason given is the week."""
    with open_session() as s:
        for back in range(60):
            if back not in (1, 2, 3):
                _seed(s, AS_OF - timedelta(days=back), LEVEL)
    out = _read()
    assert out.summary == f"HRV: {SHORT_WEEK}. Resting HR: {SHORT_WEEK}. Sleep: {SHORT_WEEK}."


def test_one_night_is_a_line_from_1_50_floors():
    """STRONG starts at |z| 1.5: a night 1.49 floors up has no line; 1.50 floors (plus a nanobeat, as
    float rounding puts an exact 1.50 a hair under) has one."""
    _seed_flat(shifts=lambda metric, back: _floors(RHR, 1.49) if metric is RHR and back == 0 else None)
    out = _read()
    assert out.summary == ALL_CLEAR

    _clear()
    _seed_flat(shifts=lambda metric, back: _floors(RHR, 1.5) + 1e-9 if metric is RHR and back == 0 else None)
    out = _read()
    assert out.summary == f"Resting HR: one night above your usual range. {ALL_CLEAR}"


def test_five_endpoints_at_two_sigma_or_lower_give_the_alarm_line():
    """HRV at 53 ms for the last 11 nights of a flat 60 ms series: the 5 newest trends hold only low
    nights, each 2.5 robust sigma (ln) under their reference, so the trend is an alarm."""
    _seed_flat(shifts=lambda metric, back: 53.0 if metric is HRV and back < 11 else None)
    out = _read()
    assert _chipped(out) == set()
    assert out.summary == f"HRV: {rd.HRV_STATE_COPY['alarm_candidate']}."


# --- the code review's findings, one test each ---


def test_one_metric_synced_early_does_not_move_the_day_read():
    """Finding 1: only today's sleep score is in, and yesterday was adverse. The day read is the
    newest with all three channels, yesterday, so its chips show, not three channels unread."""
    def shifts(metric, back):
        if metric is RHR and back < 7:
            return _floors(RHR, 1.2)
        return _hrv_drop(5)(metric, back)

    _seed_flat(end=YESTERDAY, shifts=shifts)
    _seed_flat(nights=1, metrics=(SCORE,))
    out = _read()
    assert out.read_day == YESTERDAY and _chipped(out) == {"hrv", "resting_hr"}
    assert out.summary == f"Latest reading, {day_label(YESTERDAY)}. {ADVERSE_HRV_AND_RHR}"


def test_a_night_after_the_day_read_has_no_one_night_line():
    """Finding 2: today's resting HR alone is in, three floors up. The day read is yesterday, the
    rows are its nights, and today's lone night is no line of the panel's."""
    _seed_flat(end=YESTERDAY)
    _seed_flat(nights=1, metrics=(RHR,), shifts=lambda metric, back: _floors(RHR, 3.0))
    out = _read()
    rhr = _rows(out)["resting_hr"]
    assert out.read_day == YESTERDAY and rhr.as_of == YESTERDAY
    assert out.summary == f"Latest reading, {day_label(YESTERDAY)}. {ALL_CLEAR}"


def test_a_sleep_score_without_a_duration_is_the_sleep_row():
    """Finding 3: the watch gives a sleep score and no duration. The sleep row shows the score on
    its scale, and the channel is scored."""
    _seed_flat(metrics=(HRV, RHR, SCORE))
    out = _read()
    sleep = _rows(out)["sleep"]
    assert (sleep.label, sleep.value, sleep.as_of) == ("Sleep score", "80/100", AS_OF)
    assert out.summary == ALL_CLEAR


def test_a_row_whose_night_is_not_the_day_read_carries_its_own_date():
    """Finding 5: no day of the window holds all three (resting HR and sleep skip the two nights
    before today; HRV stops yesterday), so today is read, and the HRV row, from yesterday, keeps its
    own date for the screen to print though it is not stale."""
    with open_session() as s:
        for back in range(60):
            values = {m: LEVEL[m] for m in LEVEL if not (m is HRV and back == 0)}
            _seed(s, AS_OF - timedelta(days=back), {HRV: LEVEL[HRV]} if back in (1, 2) else values)
    out = _read()
    hrv = _rows(out)["hrv"]
    assert out.read_day == AS_OF and hrv.as_of == YESTERDAY and hrv.stale is False
    assert out.summary == f"HRV: no reading on {day_label(AS_OF)}."


def test_two_sleep_metrics_off_on_opposite_sides_are_each_said():
    """Finding 6: sleep duration's 7-day mean is low and the sleep score's high on the same day: the
    line takes each metric's side from its own flag and never assumes one metric or one side."""
    def shifts(metric, back):
        if back < 7 and metric is SLEEP:
            return _floors(SLEEP, -1.2)
        if back < 7 and metric is SCORE:
            return _floors(SCORE, 1.2)
        return None

    _seed_flat(shifts=shifts)
    out = _read()
    line = "7-day average below your usual range; 7-day sleep score above your usual range"
    assert _chipped(out) == set()
    assert out.summary == f"Sleep: {line}."


def test_an_hrv_watch_beside_an_adverse_day_is_still_said():
    """The sport-science review of 2026-12-02: resting HR up and sleep down make the day adverse;
    HRV's 7-day average below the range for two days is no persistent channel, so it has no mark,
    and the sentence still says it, with the counted channels' lines."""
    def shifts(metric, back):
        if back < 7 and metric is RHR:
            return _floors(RHR, 1.2)
        if back < 7 and metric is SLEEP:
            return _floors(SLEEP, -1.2)
        return _hrv_drop(2)(metric, back)

    _seed_flat(shifts=shifts)
    out = _read()
    assert _chipped(out) == {"resting_hr", "sleep"}
    assert out.summary == (
        f"HRV: {rd.HRV_STATE_COPY['watch_low']}. Resting HR: 7-day average above your usual range. "
        "Sleep: 7-day average below your usual range."
    )
