"""Today's Overnight panel (``traen.pages.dashboard.readiness``).

The panel reads the wellness view's bands on one day and says each reading outside the range as a
factual line: the HRV trend's state, a resting HR or sleep 7-day mean beyond MILD on either side,
one night strong or beyond on the adverse side when its channel has no 7-day line. No row carries
a mark and no count of channels is read (WORKLOG D234, E-S183). Every series here is synthetic. A
flat series has no spread, so each band is scored against its metric's floor
(``wellness_view.SPREAD_FLOORS``): a shift of k floors is a z of exactly k, which the boundary
tests use.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import get_args

from traen.analytics.execution_flags import persistent_channel
from traen.analytics.week import week_wellness
from traen.analytics.wellness_view import HRV_UNSCORED_STATES, SPREAD_FLOORS, HrvTrendState
from traen.db.models import (
    METRIC_ATTRIBUTES,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.pages.dashboard import readiness as rd
from traen.pages.dashboard._text import day_label
from traen.schemas.dashboard import ReadinessMetric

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
#: An HRV concern beside a resting HR rise: each channel's direction and length.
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


def _marked(view) -> set[str]:
    """The rows that carry anything beyond their figure, label, night and staleness: none since the
    "Off range" mark was retired (WORKLOG D234)."""
    plain = {"key", "label", "value", "as_of", "stale"}
    return {m.key for m in view.metrics if set(m.model_dump(exclude_defaults=True)) - plain}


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
    said = [set(rd.HRV_STATE_COPY), set(HRV_UNSCORED_STATES), {"typical"}]
    assert set().union(*said) == set(get_args(HrvTrendState)) and sum(map(len, said)) == len(get_args(HrvTrendState))


def test_no_line_on_the_panel_advises_or_says_a_channel_stayed():
    """The panel states where a reading stands (E-S183): no advice, and no "stayed", since the
    HRV streak counts endpoints of overlapping 7-day windows, not independent nights. Every line is
    the summary's, so each kind of line is read: the HRV states, the reasons, the all-clear and the
    resting HR and sleep lines."""
    sleep_lines = [rd._seven_day_line(level) for level in ("low_mild", "high_mild", "low_extreme")]
    lines = [*rd.HRV_STATE_COPY.values(), rd._NO_HISTORY, rd._SHORT_WEEK, rd.ALL_CLEAR, *sleep_lines,
             *(f"one night {side} your usual range" for side in rd._SIDE.values())]
    for line in lines:
        assert not {"check", "stayed", "attention", "should", "rest", "consider"} & set(line.lower().split()), line
    assert rd.HRV_STATE_COPY["concern_candidate"] == "7-day average below your usual range for 3 or more days"
    assert rd.HRV_STATE_COPY["alarm_candidate"] == "7-day average well below your usual range for 5 or more days"


def test_build_readiness_picks_latest_wellness():
    """Twenty-one nights: the 7-day means of resting HR and sleep have the 14 reference nights they
    need (the 28 nights before the seven), the HRV trend has too short a reference, and the summary
    names it instead of the all-clear."""
    _seed_flat(nights=21, metrics=(HRV, RHR, SLEEP))
    out = _read()
    rows = _rows(out)
    assert rows["hrv"].value == "60 ms" and rows["hrv"].stale is False and rows["hrv"].as_of == AS_OF
    assert rows["hrv"].label == "HRV" and rows["resting_hr"].value == "48 bpm" and rows["sleep"].value == "7:30 h"
    assert "form" not in rows and _marked(out) == set() and "flag" not in ReadinessMetric.model_fields
    assert out.as_of == out.read_day == AS_OF
    assert out.summary == "HRV: too few nights in the 4 weeks before the last 7 days."


def test_a_seven_day_mean_needs_fourteen_nights_before_its_seven():
    """Twenty nights hold 13 before the last seven: no 7-day mean is scored, and each channel says
    its reference is short, though the one-night band (the 28 nights before the night) has 19. The
    line names the reference's weeks, the 4 before the last 7 days: "the last 4 weeks", which hold
    all 20 nights, read as a falsehood on the athlete's screen (code review of PR 1)."""
    _seed_flat(nights=20, metrics=(HRV, RHR, SLEEP))
    out = _read()
    assert out.summary == (
        "HRV: too few nights in the 4 weeks before the last 7 days. "
        "Resting HR: too few nights in the 4 weeks before the last 7 days. "
        "Sleep: too few nights in the 4 weeks before the last 7 days."
    )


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
    assert set(rows) == {"hrv", "resting_hr", "sleep"} and _marked(out) == set() and out.summary == ALL_CLEAR


def test_build_readiness_none_on_empty_db():
    assert _read() is None


def test_the_7_day_lines_are_the_week_reviews_7_day_flags_on_every_day_of_a_series():
    """Parity: on each of 40 days of a noisy series with a resting-HR rise, an HRV fall and later a
    short-sleep spell, the resting HR and sleep 7-day lines Today says, read off its own bands, are
    exactly the week summary's ``7d_mean`` flags for that day, side for side, so the athlete and
    their Claude never read two answers; no row is ever marked, on a day two channels are
    persistently adverse as on any other (WORKLOG D234)."""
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
    names = {"resting_hr": "Resting HR", "sleep_duration": "Sleep"}
    two_channel_days = lined_days = 0
    for i in range(40, 80):
        day = first + timedelta(days=i)
        with open_session() as s:
            flags = week_wellness(s, day, day, today=day).flags
            out = rd.build_readiness(s, as_of=day)
        expected = {f"{names[f.metric]}: {rd._seven_day_line(f.level)}" for f in flags if f.basis == "7d_mean"}
        said = {line for line in out.summary.split(". ") if "7-day average" in line and not line.startswith("HRV")}
        assert {line.rstrip(".") for line in said} == expected, day
        assert _marked(out) == set(), day
        two_channel_days += len({persistent_channel(f) for f in flags} - {None}) >= 2
        lined_days += bool(expected)
    assert two_channel_days >= 3 and lined_days >= 6  # the series holds both kinds of day


def test_an_hrv_concern_with_a_resting_hr_rise_marks_no_row_and_says_both_lines():
    """The re-review's test (E-S183): an HRV concern alone is a line; beside a resting-HR 7-day high,
    no row carries a mark and the summary reads each channel's line exactly."""
    _seed_flat(shifts=_hrv_drop(5))
    out = _read()
    assert _marked(out) == set()
    assert out.summary == "HRV: 7-day average below your usual range for 3 or more days."

    with open_session() as s:  # resting HR's last 7 nights 1.2 floors up: its 7-day mean HIGH_MILD
        for back in range(7):
            row = s.query(WellnessObservation).filter_by(date=AS_OF - timedelta(days=back), metric=RHR).one()
            row.value = _floors(RHR, 1.2)
    out = _read()
    assert _marked(out) == set()
    # The rows carry figures alone, so the sentence says which way each channel is off and how long.
    assert out.summary == (
        "HRV: 7-day average below your usual range for 3 or more days. "
        "Resting HR: 7-day average above your usual range."
    )


def test_a_resting_hr_7_day_mean_counts_from_one_floor_above_the_range():
    """The 7-day mean persists from MILD, |z| 1.00, as the week review reads it: 0.99 is in range.
    An exact 1.00 floor lands a hair under 1 in floating point, so the shift is 1.00 floors plus
    a nanobeat."""
    def rhr_up(k):
        return lambda metric, back: _floors(RHR, k) if metric is RHR and back < 7 else None

    _seed_flat(shifts=rhr_up(0.99))
    with open_session() as s:
        assert not [f for f in week_wellness(s, AS_OF, AS_OF, today=AS_OF).flags if f.basis == "7d_mean"]
    out = _read()
    assert out.summary == ALL_CLEAR

    with open_session() as s:
        s.query(WellnessObservation).delete()
    _seed_flat(shifts=lambda metric, back: (
        _floors(RHR, 1.0) + 1e-9 if metric is RHR and back < 7 else None))
    with open_session() as s:
        (flag,) = [f for f in week_wellness(s, AS_OF, AS_OF, today=AS_OF).flags if f.basis == "7d_mean"]
    assert (flag.metric, flag.level, flag.z) == ("resting_hr", "high_mild", 1.0)
    out = _read()
    assert _marked(out) == set() and out.summary == "Resting HR: 7-day average above your usual range."


def test_one_extreme_night_is_a_line_and_no_mark():
    """Resting HR three floors up on the last night only: HIGH_EXTREME for the night, its 7-day mean
    in range (3/7 of a floor)."""
    _seed_flat(shifts=lambda metric, back: _floors(RHR, 3.0) if metric is RHR and back == 0 else None)
    out = _read()
    assert _marked(out) == set()
    assert out.summary == f"Resting HR: one night above your usual range. {ALL_CLEAR}"


def test_a_low_7_day_sleep_score_is_no_line_and_no_flag():
    """Garmin's sleep score folds in HRV-derived recovery and is unvalidated (E-S216): the panel and the
    week summary read sleep by its duration alone, so a week of low scores says nothing (WORKLOG D234)."""
    _seed_flat(shifts=lambda metric, back: _floors(SCORE, -1.2) if metric is SCORE and back < 7 else None)
    with open_session() as s:
        assert week_wellness(s, AS_OF, AS_OF, today=AS_OF).flags == []
    out = _read()
    assert _rows(out)["sleep"].value == "7:30 h"
    assert out.summary == ALL_CLEAR


def test_a_night_not_synced_yet_reads_the_day_before_with_its_date():
    """Today's night is not in; yesterday had an HRV concern and resting HR's 7-day mean up:
    yesterday is read and dated, never the all-clear."""
    yesterday = AS_OF - timedelta(days=1)

    def shifts(metric, back):
        if metric is RHR and back < 7:
            return _floors(RHR, 1.2)
        return _hrv_drop(5)(metric, back)

    _seed_flat(end=yesterday, shifts=shifts)
    out = _read()
    assert _marked(out) == set()
    assert out.summary == f"Latest reading, {day_label(yesterday)}. {ADVERSE_HRV_AND_RHR}"


def test_a_channel_too_short_to_score_is_named_and_withholds_the_all_clear():
    """An HRV reference of 18 nights is provisional; a resting HR with 10 nights has no band. Each
    is named in the summary, which never says all clear."""
    _seed_flat(metrics=(RHR, SLEEP, SCORE))
    _seed_flat(nights=25, metrics=(HRV,))
    out = _read()
    assert out.summary == "HRV: too few nights in the 4 weeks before the last 7 days."

    with open_session() as s:
        s.query(WellnessObservation).delete()
    _seed_flat(metrics=(HRV, SLEEP, SCORE))
    _seed_flat(nights=10, metrics=(RHR,))
    out = _read()
    assert out.summary == "Resting HR: too few nights in the 4 weeks before the last 7 days."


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
    as a concern from a single night."""
    low = math.exp(math.log(LEVEL[HRV]) - 3.6 * SPREAD_FLOORS[HRV])
    _seed_flat(shifts=lambda metric, back: low if metric is HRV and back == 2 else None)
    out = _read()
    assert _marked(out) == set() and out.summary == f"HRV: {rd.HRV_STATE_COPY['concern_candidate']}."


def _clear() -> None:
    with open_session() as s:
        s.query(WellnessObservation).delete()


# --- the post-review's science: every 7-day reading the panel checks, and why one is unscored ---


def test_a_7_day_mean_on_the_side_that_is_not_adverse_is_a_line_and_withholds_the_all_clear():
    """Resting HR 1.2 floors low, or sleep 1.2 floors long, over the last 7 nights: the week summary
    flags the 7-day mean (``low_mild`` / ``high_mild``), which is no persistent channel (the good
    direction) but is outside the range, so the line says so and the all-clear is not given."""
    for metric, k, key, name, level, line in (
        (RHR, -1.2, "resting_hr", "Resting HR", "low_mild", "7-day average below your usual range"),
        (SLEEP, 1.2, "sleep", "Sleep", "high_mild", "7-day average above your usual range"),
    ):
        _clear()
        _seed_flat(shifts=lambda m, back, metric=metric, k=k: _floors(metric, k) if m is metric and back < 7 else None)
        with open_session() as s:
            flags = week_wellness(s, AS_OF, AS_OF, today=AS_OF).flags
        assert [(f.metric, f.level) for f in flags if f.basis == "7d_mean"] == [(metric.value, level)]
        out = _read()
        assert _marked(out) == set()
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
    assert _marked(out) == set()
    assert out.summary == f"HRV: {rd.HRV_STATE_COPY['alarm_candidate']}."


# --- the code review's findings, one test each ---


def test_one_metric_synced_early_does_not_move_the_day_read():
    """Finding 1: only today's sleep duration is in, and yesterday had an HRV concern and a resting
    HR rise. The day read is the newest with all three channels, yesterday, so its lines show, not
    two channels unread."""
    def shifts(metric, back):
        if metric is RHR and back < 7:
            return _floors(RHR, 1.2)
        return _hrv_drop(5)(metric, back)

    _seed_flat(end=YESTERDAY, shifts=shifts)
    _seed_flat(nights=1, metrics=(SLEEP,))
    out = _read()
    assert out.read_day == YESTERDAY and _marked(out) == set()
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


def test_a_sleep_score_without_a_duration_is_no_sleep_reading():
    """Finding 3, since WORKLOG D234: the watch gives a sleep score and no duration. The score is no
    reading of the panel's (E-S216), so there is no sleep row and sleep is named as unread, never
    the all-clear."""
    _seed_flat(metrics=(HRV, RHR, SCORE))
    out = _read()
    assert set(_rows(out)) == {"hrv", "resting_hr"} and out.read_day == AS_OF
    assert out.summary == f"Sleep: no reading on {day_label(AS_OF)}."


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


def test_a_sleep_score_off_the_other_way_leaves_the_durations_line_alone():
    """Finding 6, since WORKLOG D234: sleep duration's 7-day mean is low and the sleep score's high on
    the same day: the line is the duration's alone."""
    def shifts(metric, back):
        if back < 7 and metric is SLEEP:
            return _floors(SLEEP, -1.2)
        if back < 7 and metric is SCORE:
            return _floors(SCORE, 1.2)
        return None

    _seed_flat(shifts=shifts)
    out = _read()
    assert _marked(out) == set()
    assert out.summary == "Sleep: 7-day average below your usual range."


def test_an_hrv_watch_beside_two_persistent_channels_is_still_said():
    """The sport-science review of 2026-12-02: resting HR up and sleep down are persistent; HRV's
    7-day average below the range for two days is not, and the sentence still says it, with the
    other channels' lines, no row marked."""
    def shifts(metric, back):
        if back < 7 and metric is RHR:
            return _floors(RHR, 1.2)
        if back < 7 and metric is SLEEP:
            return _floors(SLEEP, -1.2)
        return _hrv_drop(2)(metric, back)

    _seed_flat(shifts=shifts)
    out = _read()
    assert _marked(out) == set()
    assert out.summary == (
        f"HRV: {rd.HRV_STATE_COPY['watch_low']}. Resting HR: 7-day average above your usual range. "
        "Sleep: 7-day average below your usual range."
    )
