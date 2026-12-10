"""The wellness reads serve the overnight readings and weight by default and any metric named,
never score a day that has not ended, and say what they could not observe (bug hunt WP6).

Through the handler ``/mcp`` runs, on Copenhagen-zoned clocks at midday: a UTC-aware
travel destination sets the process zone to UTC and hides every naive conversion
(fix-plan rule 3), and a New York case keys the day west of UTC. The rows are the sync's
own, eleven a day through ``extract_observations`` (``tests/traen/wellness_fixtures.py``).

- BH-34: the default call left weight out, though the description names weight. Since WORKLOG
  D234 the default is HRV, resting HR, sleep duration and weight; every other metric is served
  when named.
- BH-35: today's stress and Body Battery low are the day so far, and were scored and
  flagged against complete days: a spurious extreme every morning.
- BH-36: a legacy stress row stored as observed at Garmin's -1 sentinel was served as a
  reading and sat in the baseline.
- BH-91: a window whose rows observed nothing returned a bare note, and the recorded
  reasons with it were gone.
- BH-92: the default table and its flags carried no units.
- WORKLOG D234: the flags are multi-night readings alone; one night never flags (E-S218).
"""

from __future__ import annotations

import datetime as dt
from statistics import mean
from typing import get_args
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import func, select

from tests.traen.mcp_calls import mcp_call
from tests.traen.wellness_fixtures import add_garmin_day
from traen.db.context import use_athlete
from traen.db.identity import Athlete
from traen.db.models import WellnessMetric, WellnessObservation, WellnessStatus
from traen.db.session import open_session
from traen.db.tenancy import provision_user

SUBJECT = "wellness-reads@example.invalid"
COPENHAGEN = ZoneInfo("Europe/Copenhagen")
#: Wednesday of 2026-W42, midday on the athlete's clock.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=COPENHAGEN)
TODAY = dt.date(2026, 10, 14)
YESTERDAY = TODAY - dt.timedelta(days=1)
#: Garmin's whole-day aggregates of the calendar day (``wellness_view.DAY_AGGREGATE_METRICS``).
DAY_AGGREGATES = {"stress_score", "body_battery_low"}


def _mcp(name: str, clock: dt.datetime, **args) -> dict:
    return mcp_call(SUBJECT, name, args, clock=clock)


def _table(tsv: str) -> dict[str, dict[str, str]]:
    """The metrics TSV, one row per metric, keyed by the metric column."""
    header, *lines = tsv.splitlines()
    columns = header.split("\t")
    rows = [dict(zip(columns, line.split("\t"), strict=True)) for line in lines]
    return {row["metric"]: row for row in rows}


def _metric_row(table: dict[str, dict[str, str]], metric: str) -> dict[str, str]:
    """A metric's row, by its bare name or its unit-bearing one (``sleep_duration_min``)."""
    (row,) = [row for name, row in table.items() if name == metric or name.startswith(f"{metric}_")]
    return row


def _wobble(back: int) -> dict[str, float]:
    """An ordinary complete day, ``back`` days before today: values that vary as a real
    week does, so every band has a spread to score against."""
    return {
        "overnight_hrv": 60.0 + back % 5 - 2,
        "resting_hr": 48.0 + back % 3 - 1,
        "sleep_min": 450.0 + (back % 7) * 5 - 15,
        "sleep_score": 78.0 + back % 5,
        "stress": 28.0 + (back * 7) % 9,
        "bb_high": 88.0 + back % 5,
        "bb_low": 18.0 + (back * 5) % 11,
    }


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


# ── BH-34 and BH-92: every metric by default, each named with its unit ──────────────────


def test_the_default_read_serves_the_overnight_readings_and_weight_and_any_metric_named(athlete):
    from traen.app.tools.reads import WellnessMetricName

    with use_athlete(athlete), open_session() as s:
        for back in range(40):
            day = TODAY - dt.timedelta(days=back)
            # The scale is sparse: a weigh-in every third morning.
            add_garmin_day(s, day, weight_kg=72.5 if back % 3 == 0 else None, **_wobble(back))
    table = _table(_mcp("wellness", CLOCK)["metrics"])
    assert set(table) == {"overnight_hrv_ms", "resting_hr_bpm", "sleep_duration_min", "weight_kg"}

    named = _table(_mcp("wellness", CLOCK, metrics=list(get_args(WellnessMetricName)))["metrics"])
    assert len(named) == len(get_args(WellnessMetricName))
    for metric in get_args(WellnessMetricName):
        _metric_row(named, metric)  # one row each, the eleven the parameter takes, when named
    weight = _metric_row(table, "weight")
    assert (weight["latest"], weight["date"]) == ("72.5", TODAY.isoformat())
    assert weight["n"] == "10"  # the window's weigh-ins, no more
    assert weight["daily_z"] == ""  # ten weigh-ins are no 28-day band: unavailable, not a z
    (today,) = [day for day in _mcp("wellness", CLOCK, detail=True)["days"] if day["date"] == TODAY.isoformat()]
    assert today["baselines"]["weight"]["status"] == "unavailable"  # nine weigh-ins in the 28 days before
    efficiency = _metric_row(named, "sleep_efficiency")
    asleep = _wobble(0)["sleep_min"]  # last night, in a window half an hour longer
    assert float(efficiency["latest"]) == pytest.approx(asleep / (asleep + 30), abs=1e-3)


def test_a_daily_weigher_is_scored_against_the_band(athlete):
    """Weight takes the default band: 28 days, at least 14 weigh-ins (the sparse scale of the
    test above stays ``unavailable``). Every morning on the scale fills it, and a weigh-in
    1.4 kg under a month that moved by a few hundred grams is an extreme: a 2 % overnight
    loss, the size of a dehydration. It is the row's band; one morning raises no flag (WORKLOG
    D234), and weight is no persistent channel."""
    with use_athlete(athlete), open_session() as s:
        for back in range(1, 40):
            add_garmin_day(s, TODAY - dt.timedelta(days=back), weight_kg=72.0 + (back % 5) * 0.2 - 0.4,
                           **_wobble(back))
        add_garmin_day(s, TODAY, weight_kg=70.6, **_wobble(0))
    view = _mcp("wellness", CLOCK)
    weight = _metric_row(_table(view["metrics"]), "weight")

    assert (weight["latest"], weight["date"], weight["daily_band"]) == ("70.6", TODAY.isoformat(), "low_extreme")
    assert float(weight["daily_z"]) < -2
    assert view["flags"] == []
    (today,) = [day for day in _mcp("wellness", CLOCK, detail=True)["days"] if day["date"] == TODAY.isoformat()]
    assert today["baselines"]["weight"]["status"] == "strong"


def test_the_default_table_and_its_flags_name_each_metrics_unit(athlete):
    """A week of short nights: the 7-day mean flags, named with its unit, against the median of the 28
    nights before its seven, the reference its level is scored against."""
    with use_athlete(athlete), open_session() as s:
        for back in range(7, 40):
            add_garmin_day(s, TODAY - dt.timedelta(days=back), weight_kg=72.5 if back % 3 == 0 else None,
                           **_wobble(back))
        for back in range(7):
            add_garmin_day(s, TODAY - dt.timedelta(days=back), **{**_wobble(back), "sleep_min": 300.0})
    view = _mcp("wellness", CLOCK)
    table = _table(view["metrics"])

    assert set(table) == {"overnight_hrv_ms", "resting_hr_bpm", "sleep_duration_min", "weight_kg"}
    assert table["sleep_duration_min"]["latest"] == "300.0"
    (flag,) = view["flags"]
    assert flag.startswith(f"{TODAY} sleep_duration_min 7d mean 300.0 (7) low_extreme (z "), flag
    assert flag.endswith(" vs median 450.0 (28) of the 28 nights before the seven"), flag
    named = _table(_mcp("wellness", CLOCK, metrics=["hrv_7day_avg", "sleep_efficiency"])["metrics"])
    assert set(named) == {"hrv_7day_avg_ms", "sleep_efficiency_ratio"}


@pytest.mark.parametrize("ill", [False, True], ids=["no-illness", "ill-nights-in-the-reference"])
def test_the_7_day_mean_is_read_by_its_own_level_and_its_flag_says_when_ill_nights_left_its_reference(
        athlete, ill):
    """A week of short nights. The row reads ``roll7`` beside its own level, ``roll7_band``, scored
    against the 28 nights before its seven, never against ``chronic_med``, which holds six of its
    nights (E-S217): the table printed the two side by side with no 7-day word. With a recorded
    illness inside that reference, which leaves its nights out and reaches back for 28 outside it,
    the flag says so; it said "the 28 nights before the seven" of a reference reaching further back
    (PR 1's review)."""
    from tests.traen.plan_items.seed import seed_item
    from tests.traen.plan_items.test_illness_days import _illness

    with use_athlete(athlete), open_session() as s:
        for back in range(7, 70):
            add_garmin_day(s, TODAY - dt.timedelta(days=back), **_wobble(back))
        for back in range(7):
            add_garmin_day(s, TODAY - dt.timedelta(days=back), **{**_wobble(back), "sleep_min": 300.0})
        if ill:
            seed_item(s, "i_illwellness1", _illness("resolved", TODAY - dt.timedelta(days=20),
                                                    TODAY - dt.timedelta(days=14)))
    view = _mcp("wellness", CLOCK)
    table = _table(view["metrics"])

    assert table["sleep_duration_min"]["roll7_band"] == "low_extreme"
    assert table["resting_hr_bpm"]["roll7_band"] == table["overnight_hrv_ms"]["roll7_band"] == "normal"
    assert table["weight_kg"]["roll7_band"] == ""
    (flag,) = view["flags"]
    seven = " vs median 450.0 (28) of the 28 nights before the seven"
    assert flag.endswith(seven + ", ill nights left out" if ill else seven), flag
    newest = _mcp("wellness", CLOCK, detail=True)["days"][0]["baselines"]["sleep_duration"]
    assert newest.get("rolling_7d_ref_ill_nights") == (7 if ill else None)


def test_one_night_never_flags_whatever_its_band(athlete):
    """A single short night well below the band: the row's ``daily_band`` says it, and no flag does
    (WORKLOG D234, E-S218); nor does a 7-day mean within the band."""
    with use_athlete(athlete), open_session() as s:
        for back in range(1, 40):
            add_garmin_day(s, TODAY - dt.timedelta(days=back), **_wobble(back))
        add_garmin_day(s, TODAY, **{**_wobble(0), "sleep_min": 300.0, "resting_hr": 58.0})
    view = _mcp("wellness", CLOCK)
    table = _table(view["metrics"])
    assert table["sleep_duration_min"]["daily_band"] == "low_extreme"
    assert table["resting_hr_bpm"]["daily_band"] == "high_extreme"
    assert view["flags"] == []


# ── BH-35: the day so far is not scored ────────────────────────────────────────────────


def _complete_days_and_a_partial_today(s, *, stress_so_far: float, bb_low_so_far: float) -> None:
    for back in range(1, 40):
        add_garmin_day(s, TODAY - dt.timedelta(days=back), **_wobble(back))
    # Today, as the 09:30 daily reads it: the night is in; stress and Body Battery low are
    # the day so far (mostly sleep, and the lowest point yet).
    add_garmin_day(s, TODAY, overnight_hrv=58.0, stress=stress_so_far, bb_low=bb_low_so_far)


def test_todays_whole_day_aggregates_are_the_day_so_far_and_are_not_scored(athlete):
    with use_athlete(athlete), open_session() as s:
        _complete_days_and_a_partial_today(s, stress_so_far=16.0, bb_low_so_far=31.0)
    view = _mcp("wellness", CLOCK, metrics=[*DAY_AGGREGATES, "overnight_hrv", "resting_hr"])
    table = _table(view["metrics"])

    for metric in DAY_AGGREGATES:
        assert _metric_row(table, metric)["date"] == YESTERDAY.isoformat()  # the newest day that has ended
    hrv = _metric_row(table, "overnight_hrv")
    assert (hrv["date"], hrv["latest"]) == (TODAY.isoformat(), "58.0")  # last night is final: it stays
    assert _metric_row(table, "resting_hr")["date"] == TODAY.isoformat()
    assert not [flag for flag in view["flags"]
                if flag.startswith(str(TODAY)) and any(m in flag for m in DAY_AGGREGATES)], view["flags"]

    detail = _mcp("wellness", CLOCK, detail=True, metrics=[*DAY_AGGREGATES, "overnight_hrv"])
    (today,) = [day for day in detail["days"] if day["date"] == TODAY.isoformat()]
    for metric, so_far in (("stress_score", 16.0), ("body_battery_low", 31.0)):
        baseline = today["baselines"][metric]
        assert baseline["observed_value"] == so_far  # served, as what it is
        assert baseline["status"] == "partial_day"
        assert baseline["z_chronic"] is None and baseline["deviation_chronic"] is None
    assert today["baselines"]["overnight_hrv"]["status"] != "partial_day"

    week = _mcp("week_review", CLOCK)
    assert week["week"] == "2026-W42"
    assert not [flag for flag in week["wellness_flags"]
                if flag["date"] == TODAY.isoformat() and flag["metric"] in DAY_AGGREGATES], week["wellness_flags"]


def test_the_day_so_far_is_the_athletes_today_west_of_utc(athlete):
    """21:00 on Wednesday in New York is 03:00 on Thursday in Copenhagen, where the
    process clock runs, and 01:00 on Thursday in UTC. The day still running is the
    athlete's Wednesday; the process's and UTC's date would leave its partials scored."""
    clock = dt.datetime(2026, 10, 15, 3, 0, tzinfo=COPENHAGEN)
    with use_athlete(athlete), open_session() as s:
        s.get(Athlete, athlete).timezone = "America/New_York"
        _complete_days_and_a_partial_today(s, stress_so_far=16.0, bb_low_so_far=31.0)
    view = _mcp("wellness", clock, metrics=[*DAY_AGGREGATES, "overnight_hrv"])
    table = _table(view["metrics"])

    for metric in DAY_AGGREGATES:
        assert _metric_row(table, metric)["date"] == YESTERDAY.isoformat()
    assert _metric_row(table, "overnight_hrv")["date"] == TODAY.isoformat()
    assert not [flag for flag in view["flags"] if flag.startswith(str(TODAY))
                and any(m in flag for m in DAY_AGGREGATES)], view["flags"]
    week = _mcp("week_review", clock)
    assert week["week"] == "2026-W42"
    assert not [flag for flag in week["wellness_flags"]
                if flag["date"] == TODAY.isoformat() and flag["metric"] in DAY_AGGREGATES]


def test_the_partial_day_rule_takes_nothing_from_the_headroom_gate(athlete):
    """The headroom gate's wellness veto (``execution_flags.wellness_evidence``) reads 7-day
    means and the HRV trend. The same rows read during the week and once it has ended give the
    gate the same flags and the same persistent rows; no whole-day point is a flag (WORKLOG D234),
    so the day still running loses nothing."""
    from traen.analytics.execution_flags import persistent_channel, wellness_evidence
    from traen.analytics.week import get_week_summary

    with use_athlete(athlete), open_session() as s:
        for back in range(7, 40):
            add_garmin_day(s, TODAY - dt.timedelta(days=back), **_wobble(back))
        for back in range(1, 7):  # a hard week: resting HR up, nights short
            add_garmin_day(s, TODAY - dt.timedelta(days=back),
                           **{**_wobble(back), "resting_hr": 56.0 + back % 2, "sleep_min": 330.0 + back})
        # Today: the same week's night, and a day so far far off the band.
        add_garmin_day(s, TODAY, resting_hr=57.0, sleep_min=325.0, stress=12.0, bb_low=60.0)

    def week_flags(clock: dt.datetime):
        with time_machine.travel(clock, tick=False), use_athlete(athlete), open_session() as s:
            return get_week_summary(s, "2026-W42").wellness_flags

    during = week_flags(CLOCK)
    after = week_flags(dt.datetime(2026, 10, 21, 12, 0, tzinfo=COPENHAGEN))  # the next Wednesday

    def gate(flags):
        return sorted((f.date, f.metric, f.basis, f.level, f.z) for f in flags)

    assert gate(during) == gate(after)
    assert wellness_evidence(during) == wellness_evidence(after)
    assert {persistent_channel(f) for f in during if f.date == TODAY} == {"resting_hr", "sleep"}
    assert {f.basis for f in during} <= {"7d_mean", "hrv_7d_trend"}


# ── BH-36: the legacy stress sentinel is no reading ────────────────────────────────────


def test_a_legacy_stress_sentinel_is_no_reading_on_any_wellness_read(athlete):
    sentinel = TODAY - dt.timedelta(days=2)  # Monday of this week
    with use_athlete(athlete), open_session() as s:
        for back in range(1, 40):
            day = TODAY - dt.timedelta(days=back)
            add_garmin_day(s, day, legacy_stress=-1.0 if day == sentinel else None, **_wobble(back))
        add_garmin_day(s, TODAY)

    detail = _mcp("wellness", CLOCK, detail=True, metrics=["stress_score"])
    by_day = {day["date"]: day for day in detail["days"]}
    hole = by_day[sentinel.isoformat()]
    assert hole["observation_status"]["stress_score"] == "missing_worn_no_signal"  # what the extractor writes now
    assert hole["baselines"]["stress_score"]["observed_value"] is None
    # Yesterday's band is the 28 days before it, the sentinel among them: 27 readings.
    assert by_day[YESTERDAY.isoformat()]["baselines"]["stress_score"]["chronic_n"] == 27
    assert detail["summary"]["stress_score"]["min"] >= 0

    compact = _mcp("wellness", CLOCK, metrics=["stress_score"])
    assert _metric_row(_table(compact["metrics"]), "stress_score")["latest"] != "-1.0"
    assert not [flag for flag in compact["flags"] if " -1.0 " in flag], compact["flags"]
    week = _mcp("week_review", CLOCK)
    assert not [flag for flag in week["wellness_flags"] if flag["observed"] < 0], week["wellness_flags"]


#: Every metric the sync stores, with the range its value lives in. None reaches below zero,
#: which is what lets ``wellness_reading`` take any negative value for no reading. A metric
#: added to ``WellnessMetric`` must say here whether a negative value can be a reading (a
#: skin-temperature deviation can) and, if one can, narrow the rule.
NON_NEGATIVE_RANGES = {
    "overnight_hrv": "ms", "hrv_7day_avg": "ms", "resting_hr": "bpm", "sleep_duration": "minutes",
    "sleep_efficiency": "0-1", "sleep_score": "0-100", "stress_score": "0-100 (-1/-2: Garmin's 'not measured')",
    "body_battery_high": "0-100", "body_battery_low": "0-100", "weight": "kg", "endurance_score": "a positive score",
}


def test_no_metric_has_a_negative_reading_and_a_recorded_zero_stays_one():
    from traen.analytics.wellness_view import wellness_reading

    assert set(NON_NEGATIVE_RANGES) == {m.value for m in WellnessMetric}
    for metric in WellnessMetric:
        below = wellness_reading(TODAY, metric, WellnessStatus.OBSERVED, -1.0)
        assert (below.status, below.value) == (WellnessStatus.MISSING_WORN_NO_SIGNAL, None), metric
        zero = wellness_reading(TODAY, metric, WellnessStatus.OBSERVED, 0.0)
        assert (zero.status, zero.value) == (WellnessStatus.OBSERVED, 0.0), metric


# ── BH-35 and BH-36 on the overview ─────────────────────────────────────────────────────


def _rows_under(text: str, header: str) -> list[dict[str, str]]:
    """The tab-separated table whose header line starts with ``header``, row by row (a row's
    trailing empty cells may have been stripped with the text's end)."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(header))
    columns = lines[start].split("\t")
    rows = []
    for line in lines[start + 1:]:
        cells = line.split("\t")
        if "\t" not in line or len(cells) > len(columns):
            break
        rows.append(dict(zip(columns, cells + [""] * (len(columns) - len(cells)), strict=True)))
    return rows


@pytest.mark.parametrize(("zone", "clock"), [
    (None, CLOCK),
    # 21:00 on the Wednesday in New York is 03:00 on the Thursday where the process clock runs.
    ("America/New_York", dt.datetime(2026, 10, 15, 3, 0, tzinfo=COPENHAGEN)),
], ids=["copenhagen", "new-york"])
def test_the_overview_reads_wellness_as_every_wellness_read_does(athlete, zone, clock):
    """``athlete_overview`` (a published tool) reads wellness in a pass of its own
    (``overview.collect``). It served the legacy -1 stress row as a reading, and today's
    stress and Body Battery low as a day's figure, in the daily table and the monthly means.
    The daily table holds the overnight readings and the weigh-in alone, and the monthly means
    those and the endurance score (WORKLOG D234), so neither prints stress or Body Battery; the -1
    row is still read as a hole, and today's final night counts in its month."""
    from traen.analytics.overview.collect import collect

    sentinel = TODAY - dt.timedelta(days=2)
    with use_athlete(athlete), open_session() as s:
        if zone is not None:
            s.get(Athlete, athlete).timezone = zone
        for back in range(1, 40):
            day = TODAY - dt.timedelta(days=back)
            add_garmin_day(s, day, legacy_stress=-1.0 if day == sentinel else None, **_wobble(back))
        add_garmin_day(s, TODAY, overnight_hrv=58.0, stress=16.0, bb_low=31.0)  # the night, and the day so far
    hrv_this_month = [58.0, *(_wobble(back)["overnight_hrv"] for back in range(1, TODAY.day))]

    text = _mcp("athlete_overview", clock, sections=["daily", "wellness"])["text"]
    days = {row["date"]: row for row in _rows_under(text, "date\tdow\tsessions\t")}
    assert days[str(TODAY)]["hrv"] == "58"  # the night is final
    assert not {"stress", "bb_lo", "bb_hi", "hrv7", "sleep_sc"} & set(days[str(TODAY)])
    assert "so far" not in text
    (october,) = [row for row in _rows_under(text, "month\tdays\twi\t") if row["month"] == "2026-10"]
    assert not {"stress", "bb_lo", "bb_hi"} & set(october)
    assert october["hrv"] == str(round(mean(hrv_this_month)))  # today's night is final

    with time_machine.travel(clock, tick=False), use_athlete(athlete), open_session() as s:
        data = collect(s)
    assert ("stress_score", "missing_worn_no_signal", 1, sentinel) in data.wellness_unobserved


# ── BH-91: rows that observed nothing still say why ────────────────────────────────────


def test_a_window_whose_rows_observed_nothing_still_reports_why(athlete):
    with use_athlete(athlete), open_session() as s:
        for back in range(28):  # four weeks off the wrist: eleven rows a day, none observed
            add_garmin_day(s, TODAY - dt.timedelta(days=back), worn=False)
    from traen.analytics.wellness_view import DEFAULT_METRICS

    with use_athlete(athlete), open_session() as s:
        # The reasons recorded for the metrics read: the default four.
        recorded = dict(s.execute(
            select(WellnessObservation.status, func.count())
            .where(WellnessObservation.metric.in_(DEFAULT_METRICS))
            .group_by(WellnessObservation.status)
        ).all())

    view = _mcp("wellness", CLOCK)
    assert view["unobserved"].startswith("28 of 28 days have no observed metric"), view
    for status, count in recorded.items():
        assert f"{status.value} {count}" in view["unobserved"]
    assert set(_table(view["metrics"])) and view["coverage"].startswith("0/28 days")
    detail = _mcp("wellness", CLOCK, detail=True)
    assert detail["unobserved"]["days_unobserved"] == 28
    assert sum(detail["unobserved"]["spans"][0]["statuses"].values()) == sum(recorded.values())


def test_a_window_with_no_row_at_all_still_says_so(athlete):
    """The other side of BH-91's line: a window the sync never wrote has no recorded
    reason to report, and keeps its note."""
    assert _mcp("wellness", CLOCK) == {"days": 28, "note": "no wellness observations in the window", "illnesses": []}
