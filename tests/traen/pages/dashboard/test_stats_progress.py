"""Thresholds, best efforts, efficiency, endurance score and VO2max, personal bests.

Read on Tue 2026-09-29. Thresholds read only through the selection pipeline; best efforts and
personal bests read the duration curve with its plausibility filter.
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
import time_machine
from sqlalchemy import event, select
from sqlalchemy.engine import Engine

from tests.traen.candidate_fixtures import add_candidate
from tests.traen.dashboard_plots import trend_points
from tests.traen.pages.dashboard.stats_seed import (
    CLOCK,
    CPH,
    INTERVALS,
    STEADY,
    STEADY_ONLY,
    TODAY,
    add_activity,
    add_wellness,
    keys,
    option,
    ride_session,
    snapshot,
    week,
)
from traen.analytics.ability_curve import Estimate
from traen.clock_text import clock_text
from traen.db.models import ActivityResult, AnchorId, AnchorSport, PeakEffort, RawActivity, WellnessMetric
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.pages.dashboard import progress
from traen.pages.dashboard._text import no_data
from traen.pages.dashboard.bests import build_bests


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(CLOCK, tick=False):
        yield


# ── perf.threshold_history ───────────────────────────────────────────────────


def _seed_candidates(sport: AnchorSport, anchor: AnchorId, unit: str, *values_on: tuple[dt.date, float]) -> None:
    with open_session() as s:
        for day, value in values_on:
            add_candidate(s, sport, anchor, value, unit, day)


W41_TEST = week("2026-W41", ride_session("s_thr0000001", "sat", "FTP Test", 57.0, "test", protocol="ftp_20min"))


def test_thresholds_are_one_step_line_per_chip_read_from_the_pipeline(seed_coach_db):
    seed_coach_db(weeks={"2026-W41": W41_TEST})
    first, second = (dt.date(2026, 8, 1), 280.0), (dt.date(2026, 9, 10), 300.0)
    _seed_candidates(AnchorSport.CYCLING, AnchorId.FTP, "W", first, second)
    snap = snapshot()
    assert keys(snap, "perf.threshold_history") == ["ftp"]  # no threshold pace or CSS on file: left out
    card = option(snap, "perf.threshold_history", "ftp")
    assert not snap.views["perf.threshold_history"].rows  # one threshold: no chips to choose it by
    assert [r.key for r in snap.views["perf.threshold_history"].ranges] == ["3m", "6m", "1y"]
    plot = card.plot
    assert plot.kind == "threshold_steps" and plot.sport == "bike" and plot.unit == "W"
    assert plot.today == TODAY and plot.start == TODAY - dt.timedelta(weeks=52)
    assert [(step.date, step.value) for step in plot.steps] == [first, second]
    assert all(step.status == "authoritative" for step in plot.steps)
    assert (card.value, card.unit, card.caption) == ("300", "W", "In use today")
    assert card.takeaway == "From the Thu 10 Sep test, next test Sat 10 Oct."


def test_a_test_done_and_declared_today_is_not_the_next_one(seed_coach_db):
    test_today = ride_session("s_thr0000002", "tue", "FTP Test", 57.0, "test", protocol="ftp_20min")
    seed_coach_db(weeks={"2026-W40": week("2026-W40", test_today)})
    _seed_candidates(AnchorSport.CYCLING, AnchorId.FTP, "W", (TODAY, 300.0))
    assert option(snapshot(), "perf.threshold_history", "ftp").takeaway == "From the Tue 29 Sep test."


def test_the_window_is_52_weeks_now(seed_coach_db):
    seed_coach_db()
    _seed_candidates(AnchorSport.CYCLING, AnchorId.FTP, "W", (TODAY - dt.timedelta(weeks=40), 270.0),
                     (TODAY - dt.timedelta(days=10), 300.0))
    steps = option(snapshot(), "perf.threshold_history", "ftp").plot.steps
    assert steps[0].date == TODAY - dt.timedelta(weeks=40) and steps[0].value == 270.0


def test_a_pace_chip_prints_its_pace_and_a_swim_chip_per_100_m(seed_coach_db):
    seed_coach_db()
    _seed_candidates(AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, "m/s", (dt.date(2026, 9, 10), 4.0))
    _seed_candidates(AnchorSport.SWIMMING, AnchorId.CSS, "m/s", (dt.date(2026, 9, 12), 1.25))
    snap = snapshot()
    assert keys(snap, "perf.threshold_history") == ["threshold_pace", "css"]
    (row,) = snap.views["perf.threshold_history"].rows
    assert [(c.key, c.label) for c in row.chips] == [("threshold_pace", "Threshold pace"), ("css", "CSS")]
    pace = option(snap, "perf.threshold_history", "threshold_pace")
    assert (pace.value, pace.unit) == ("4:10", "/km")
    assert (pace.plot.sport, pace.plot.unit) == ("run", "m/s")
    css = option(snap, "perf.threshold_history", "css")
    assert (css.value, css.unit) == ("1:20", "/100 m")


def test_an_ageing_threshold_says_so(seed_coach_db):
    seed_coach_db()
    _seed_candidates(AnchorSport.CYCLING, AnchorId.FTP, "W", (TODAY - dt.timedelta(days=60), 290.0))
    assert ", ageing." in option(snapshot(), "perf.threshold_history", "ftp").takeaway


def test_a_threshold_gone_stale_ends_its_line_the_day_it_lapsed_and_has_no_number(seed_coach_db):
    """Past its 98 days the pipeline selects nothing: the line stops there, not today or at the next test."""
    seed_coach_db()
    day = TODAY - dt.timedelta(days=130)
    _seed_candidates(AnchorSport.CYCLING, AnchorId.FTP, "W", (day, 280.0))
    card = option(snapshot(), "perf.threshold_history", "ftp")
    assert [(step.date, step.value) for step in card.plot.steps] == [
        (day, 280.0), (day + dt.timedelta(days=99), None)]
    assert (card.value, card.unit, card.caption) == ("—", None, "None in use today")
    assert card.takeaway == "The last was 280 W."


def test_a_recorded_test_nobody_stored_is_drawn_for_the_days_the_pipeline_read_it(seed_coach_db):
    """It is read for 90 days from its own workout, so a test before the last 90 is found only by asking then."""
    from tests.traen.analytics.threshold_state.evidence_fixtures import protocol_activity

    seed_coach_db()
    day = TODAY - dt.timedelta(days=250)
    with open_session() as s:
        protocol_activity(s, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200, channel="power",
                          main_value=300.0, started_at=dt.datetime.combine(day, dt.time(9)))
    start = day - dt.timedelta(days=30)
    with open_session() as s:
        steps = progress.threshold_steps(progress.threshold_replays(s, TODAY, start), AnchorId.FTP, start)
    assert [(step.date, step.value) for step in steps] == [
        (start, None), (day, 285.0), (day + dt.timedelta(days=91), None)]


def test_no_threshold_on_file_is_one_option_with_no_plot():
    card = option(snapshot(), "perf.threshold_history")
    assert card.plot is None and card.takeaway == no_data("threshold")


# ── perf.best_efforts ────────────────────────────────────────────────────────


def _seed_peaks(sport: str, *, day: dt.date, peaks: list[tuple[float, float]], max_speed_ms=None) -> None:
    when = dt.datetime.combine(day, dt.time(9, 0), tzinfo=CPH)
    with open_session() as s:
        activity = add_activity(s, day, sport=SportType(sport), minutes=60, km=None, max_speed_ms=max_speed_ms,
                                key=f"peaks-{sport}-{day}")
        s.add_all([
            PeakEffort(
                activity_result_id=activity.id, sport_type=SportType(sport),
                effort_type="power" if sport == "bike" else "pace",
                duration_seconds=anchor if sport == "bike" else None,
                distance_meters=anchor if sport == "run" else None,
                value=value, recorded_at=when,
            )
            for anchor, value in peaks
        ])


@pytest.fixture
def efforts():
    _seed_peaks("bike", day=dt.date(2026, 9, 20), peaks=[(1200, 280.0), (5, 700.0)])
    _seed_peaks("bike", day=dt.date(2026, 5, 2), peaks=[(1200, 310.0)])  # older than 12 weeks
    _seed_peaks("run", day=dt.date(2026, 9, 21), peaks=[(5000, 1200.0)])
    _seed_peaks("run", day=dt.date(2026, 9, 22), peaks=[(5000, 700.0)], max_speed_ms=14.0)  # a GPS spike
    return snapshot()


def test_best_efforts_are_the_last_12_weeks_against_all_time(efforts):
    assert keys(efforts, "perf.best_efforts") == ["bike", "run"]
    plot = option(efforts, "perf.best_efforts", "bike").plot
    assert plot.kind == "best_curve" and plot.sport == "bike" and plot.unit == "W"
    assert [(c.period, c.label) for c in plot.curves] == [("3m", "Last 12 weeks"), ("all", "All time")]
    recent, ever = plot.curves
    assert {p.anchor: p.value for p in recent.points} == {"5s": 700.0, "20min": 280.0}
    assert {p.anchor: p.value for p in ever.points}["20min"] == 310.0
    assert recent.points[0].activity_key == "peaks-bike-2026-09-20"
    assert (recent.start, recent.end) == (TODAY - dt.timedelta(weeks=12), TODAY)


def test_the_plausibility_filter_stays(efforts):
    run = option(efforts, "perf.best_efforts", "run").plot
    assert [(p.anchor, round(p.value, 3)) for p in run.curves[0].points] == [("5km", round(5000 / 1200, 3))]


def test_the_best_effort_card_follows_the_chip(efforts):
    bike = option(efforts, "perf.best_efforts", "bike")
    assert (bike.value, bike.unit, bike.caption) == ("280", "W", "Best 20 min, last 12 weeks")
    assert bike.takeaway == "All-time 310 W, May 2026."
    run = option(efforts, "perf.best_efforts", "run")
    assert (run.value, run.unit, run.caption) == ("4:00", "/km", "Best 5 km, last 12 weeks")
    assert run.takeaway == "All-time 4:00 /km, Sep 2026."


def test_no_recent_effort_at_the_anchor_has_no_number():
    _seed_peaks("bike", day=dt.date(2026, 5, 2), peaks=[(1200, 310.0)])
    card = option(snapshot(), "perf.best_efforts", "bike")
    assert card.value is None and card.plot is not None
    assert card.takeaway == "No 20 min effort in the last 12 weeks, all-time 310 W, May 2026."


def _tested(day: dt.date, watts: float) -> None:
    """A ride the athlete called all out: 20 minutes at ``watts``."""
    _seed_peaks("bike", day=day, peaks=[(1200, watts), (5, watts * 3)])
    _call_all_out("bike", day)


def _call_all_out(sport: str, day: dt.date) -> None:
    with open_session() as s:
        raw = s.scalars(select(RawActivity.id).where(RawActivity.provider_activity_id == f"peaks-{sport}-{day}")).one()
        s.add(SessionReport(raw_activity_id=raw, source="dashboard", effort_label="all_out"))


def test_the_bike_card_draws_what_they_could_hold_now_with_its_range(efforts):
    """An estimate on trial (D310): none before an effort is called all out, and a ride says nothing of a run."""
    assert option(efforts, "perf.best_efforts", "bike").plot.estimate == []
    _tested(dt.date(2026, 9, 25), 290.0)
    snap = snapshot()
    card = option(snap, "perf.best_efforts", "bike")
    now = {p.anchor: p for p in card.plot.estimate}
    assert list(now) == ["3min", "5min", "12min", "20min", "60min"]  # shorter, the range says too little yet
    assert now["20min"].value == 290 and now["20min"].low < 290 < now["20min"].high
    assert card.takeaway == (
        f"All-time 310 W, May 2026. traen's estimate, on trial: 20 min all out about 290 W (80% range "
        f"{now['20min'].low:.0f} to {now['20min'].high:.0f}). Last all-out effort: 20 min, Fri 25 Sep.")
    run = option(snap, "perf.best_efforts", "run")
    assert run.plot.estimate == [] and "trial" not in run.takeaway


def test_the_run_card_draws_a_pace_and_says_the_time(efforts):
    """D312: 3 km in 11:15 stands for 5 km in 19:19 at the usual shape."""
    _seed_peaks("run", day=dt.date(2026, 9, 25), peaks=[(400, 80.0), (3000, 675.0)])
    _call_all_out("run", dt.date(2026, 9, 25))
    card = option(snapshot(), "perf.best_efforts", "run")
    now = {p.anchor: p for p in card.plot.estimate}
    assert list(now) == ["800m", "1km", "1mile", "3km", "5km", "10km", "21.1km"]
    assert now["5km"].value == pytest.approx(3000 / 675 / 1.03, abs=0.001)
    fast, slow = (clock_text(5000 / v) for v in (now["5km"].high, now["5km"].low))
    assert card.takeaway == (
        f"All-time 4:00 /km, Sep 2026. traen's estimate, on trial: 5 km all out about 19:19 "
        f"(80% range {fast} to {slow}). Last all-out effort: 3 km, Fri 25 Sep.")


def test_the_bike_card_says_how_the_trial_goes(monkeypatch):
    monkeypatch.setattr(progress, "TRIAL_FROM", dt.date(2026, 9, 10))
    for day, watts in ((dt.date(2026, 8, 20), 280.0), (dt.date(2026, 9, 10), 284.0), (dt.date(2026, 9, 25), 400.0)):
        _tested(day, watts)
    assert option(snapshot(), "perf.best_efforts", "bike").takeaway.endswith(
        "In range on 1 of 2 all-out efforts since Thu 10 Sep.")


def test_an_effort_is_named_as_the_rest_of_the_card_names_it():
    assert [progress.effort_words("run", m) for m in (800.0, 1609.0, 2400.0, 21097.5)] == [
        "800 m", "1 mile", "2.4 km", "half marathon"]


def test_the_estimate_ends_where_its_range_grows_too_wide(monkeypatch):
    """The chart joins its points: past a duration left out it would draw a line nobody worked out."""
    widths = {60: 1.2, 180: 1.6, 300: 1.4, 720: 1.2, 1200: 1.1, 3600: 1.2}
    curve = SimpleNamespace(
        on=lambda _day, sizes: [Estimate(s, 200.0, 200.0, 200.0 * widths[s]) for s in sizes if s in widths],
        last_effort=lambda _day: (dt.date(2026, 9, 25), 1200), judged=[])
    monkeypatch.setattr(progress, "ability_curve", lambda _session, _sport: curve)
    points, _text = progress._estimate(None, "bike", dt.date(2026, 9, 30))
    assert [p.anchor for p in points] == ["5min", "12min", "20min", "60min"]


def test_best_efforts_with_nothing_yet_is_one_option_with_no_plot():
    card = option(snapshot(), "perf.best_efforts")
    assert card.plot is None and card.takeaway == no_data("peak effort")


# ── perf.efficiency ──────────────────────────────────────────────────────────


def test_efficiency_is_weekly_ef_over_26_weeks_and_gaps_stay_gaps():
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), sport=SportType.BIKE, minutes=60, avg_hr=150, weighted_power=210.0,
                     **STEADY)
        add_activity(s, dt.date(2026, 9, 23), sport=SportType.BIKE, minutes=60, avg_hr=150, weighted_power=240.0,
                     **STEADY)
        add_activity(s, dt.date(2026, 9, 8), sport=SportType.BIKE, minutes=60, avg_hr=150, weighted_power=195.0,
                     **STEADY)
        add_activity(s, dt.date(2026, 9, 24), minutes=50, km=10.0, avg_hr=150, **STEADY)
        add_activity(s, dt.date(2026, 9, 25), sport=SportType.BIKE, minutes=60)  # no HR: no EF
    snap = snapshot()
    assert keys(snap, "perf.efficiency") == ["bike", "run"]
    bike = option(snap, "perf.efficiency", "bike")
    plot = bike.plot
    assert plot.kind == "trend" and plot.unit == "W per bpm" and not plot.sparse
    assert plot.averages is None and plot.baselines is None
    assert len(trend_points(plot)) == 26 and trend_points(plot)[-1].date == dt.date(2026, 9, 28)
    by_day = {p.date: p.value for p in trend_points(plot)}
    assert by_day[dt.date(2026, 9, 21)] == 1.5  # the mean of 1.4 and 1.6
    assert by_day[dt.date(2026, 9, 14)] is None  # a gap stays a gap
    assert by_day[dt.date(2026, 9, 7)] == 1.3
    # The last whole week leads: this week is still running.
    assert (bike.value, bike.unit, bike.caption) == ("1.50", "W per bpm", "Last week")
    assert bike.takeaway == "The 6-month mean is 1.40 W per bpm, over 2 weeks" + STEADY_ONLY

    # A run is metres a heartbeat: the same measure as m/s per bpm, times 60, in the number, the
    # sentence and the plot. 10 km in 50 minutes at 150 bpm is 3.33 m/s at 2.5 beats a second.
    run = option(snap, "perf.efficiency", "run")
    assert (run.value, run.unit, run.caption) == ("1.33", "m per beat", "Last week")
    assert run.plot.unit == "m per beat"
    assert {p.date: p.value for p in trend_points(run.plot)}[dt.date(2026, 9, 21)] == 1.333
    assert run.takeaway == "The 6-month mean is 1.33 m per beat, over 1 week" + STEADY_ONLY


def test_efficiency_counts_only_steady_aerobic_sessions():
    """F37, E-S36: efficiency compares like sessions only. An interval ride and a steady ride in one
    week: the week's value is the steady ride's EF, and the sentence says what was counted. A run
    with Garmin's grade-adjusted speed is read on it, as the tools' trend reads it."""
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), sport=SportType.BIKE, minutes=60, avg_hr=150, weighted_power=210.0,
                     **STEADY)
        add_activity(s, dt.date(2026, 9, 23), sport=SportType.BIKE, minutes=60, avg_hr=160, weighted_power=320.0,
                     **INTERVALS)
        add_activity(s, dt.date(2026, 9, 24), sport=SportType.BIKE, minutes=20, avg_hr=140, weighted_power=280.0,
                     **STEADY)  # under 30 minutes: left out
        # 10 km in 50 min is 3.33 m/s; on the grade-adjusted 3.6 m/s at 150 bpm it is 1.44 m a beat.
        add_activity(s, dt.date(2026, 9, 25), minutes=50, km=10.0, avg_hr=150, avg_grade_adjusted_speed_ms=3.6,
                     **STEADY)
    snap = snapshot()
    bike = option(snap, "perf.efficiency", "bike")
    assert {p.date: p.value for p in trend_points(bike.plot)}[dt.date(2026, 9, 21)] == 1.4
    assert bike.takeaway == "The 6-month mean is 1.40 W per bpm, over 1 week with a steady aerobic session."
    run = option(snap, "perf.efficiency", "run")
    assert {p.date: p.value for p in trend_points(run.plot)}[dt.date(2026, 9, 21)] == 1.44


@pytest.mark.parametrize(("ratio", "counted"), [(0.75, True), (0.90, False)])
def test_efficiency_counts_the_hr_windows_lower_bound_and_not_its_upper(ratio, counted):
    """The aerobic window on heart rate is 0.75 up to, not including, 0.90 of LTHR
    (``efficiency._AEROBIC_IR_WINDOW``): a steady ride at the floor is on the card, one at the
    tempo split is not."""
    steady = {**STEADY, "intensity_ratio": ratio}
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), sport=SportType.BIKE, minutes=60, avg_hr=150, weighted_power=210.0,
                     **steady)
    snap = snapshot()
    if counted:
        card = option(snap, "perf.efficiency", "bike")
        assert {p.date: p.value for p in trend_points(card.plot)}[dt.date(2026, 9, 21)] == 1.4
    else:  # no reading at all: the card's one empty option
        card = option(snap, "perf.efficiency")
        assert card.plot is None and card.takeaway == no_data("efficiency factor")


def test_efficiency_leads_with_the_running_week_only_when_no_whole_week_has_a_reading():
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 28), sport=SportType.BIKE, minutes=60, avg_hr=150, weighted_power=210.0,
                     **STEADY)
    card = option(snapshot(), "perf.efficiency", "bike")
    assert (card.value, card.caption) == ("1.40", "This week so far")
    assert card.takeaway == "The 6-month mean is 1.40 W per bpm, over 1 week" + STEADY_ONLY


def test_the_running_week_stays_out_of_efficiency_once_a_whole_week_has_a_reading():
    """Partial (chart rule 8): the number, the mean and the plot all read the whole weeks. The plot keeps
    this week's reading and names the newest whole week, which every range here holds, so the client
    draws this week out at each (``web/src/lib/stats/window.js``)."""
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), sport=SportType.BIKE, minutes=60, avg_hr=150, weighted_power=210.0,
                     **STEADY)
        add_activity(s, dt.date(2026, 9, 28), sport=SportType.BIKE, minutes=60, avg_hr=150, weighted_power=300.0,
                     **STEADY)
    card = option(snapshot(), "perf.efficiency", "bike")
    assert card.plot.step == "week" and card.plot.values[-1] == 2.0
    assert card.plot.newest_whole_week == dt.date(2026, 9, 21)
    assert (card.value, card.caption) == ("1.40", "Last week")
    assert card.takeaway == "The 6-month mean is 1.40 W per bpm, over 1 week" + STEADY_ONLY


def test_efficiency_older_than_last_week_is_named_by_its_week():
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 8), sport=SportType.BIKE, minutes=60, avg_hr=150, weighted_power=195.0,
                     **STEADY)
    assert option(snapshot(), "perf.efficiency", "bike").caption == "Week of 7 Sep"


def test_no_efficiency_reading_is_one_option_with_no_plot():
    card = option(snapshot(), "perf.efficiency")
    assert card.plot is None and card.takeaway == no_data("efficiency factor")


# ── perf.aerobic ─────────────────────────────────────────────────────────────


def test_endurance_score_is_daily_and_vo2max_is_each_activitys_reading():
    with open_session() as s:
        add_wellness(s, dt.date(2025, 10, 1), WellnessMetric.ENDURANCE_SCORE, 5780.0)
        add_wellness(s, dt.date(2026, 9, 27), WellnessMetric.ENDURANCE_SCORE, 6120.0)
        add_wellness(s, dt.date(2025, 9, 1), WellnessMetric.ENDURANCE_SCORE, 5000.0)  # past 12 months: out
        add_activity(s, dt.date(2025, 11, 12), vo2max=50.0)
        add_activity(s, dt.date(2026, 9, 26), vo2max=52.0)
        add_activity(s, dt.date(2026, 9, 27))  # no reading
        add_activity(s, dt.date(2025, 8, 1), vo2max=47.0)  # past 12 months: out
    snap = snapshot()
    assert keys(snap, "perf.aerobic") == ["endurance", "vo2_run"]  # no ride with a reading: left out
    (row,) = snap.views["perf.aerobic"].rows
    assert [(c.key, c.label) for c in row.chips] == [("endurance", "Endurance"), ("vo2_run", "VO2 run")]

    endurance = option(snap, "perf.aerobic", "endurance")
    plot = endurance.plot
    assert plot.kind == "trend" and not plot.sparse and plot.unit is None
    assert plot.start == TODAY - dt.timedelta(days=365) and plot.end == TODAY
    assert len(trend_points(plot)) == 366  # daily, gaps as None
    assert {p.date: p.value for p in trend_points(plot)}[dt.date(2026, 9, 27)] == 6120.0
    assert (endurance.value, endurance.unit) == ("6,120", None)
    assert endurance.caption == "Latest reading, Sun 27 Sep"
    assert endurance.takeaway == "Up from 5,780 on 1 Oct 2025."

    vo2 = option(snap, "perf.aerobic", "vo2_run")
    assert vo2.plot.sparse and vo2.plot.unit == "ml/kg/min"
    assert [(p.date, p.value) for p in trend_points(vo2.plot)] == [
        (dt.date(2025, 11, 12), 50.0), (dt.date(2026, 9, 26), 52.0)]
    assert (vo2.value, vo2.unit, vo2.caption) == ("52", "ml/kg/min", "Latest reading, Sat 26 Sep")
    assert vo2.takeaway == "Up from 50 on 12 Nov 2025."


@pytest.mark.parametrize(("first", "said"), [(6300.0, "Down from 6,300"), (6120.0, "Level with 6,120")])
def test_the_aerobic_sentence_says_which_way_it_moved(first, said):
    with open_session() as s:
        add_wellness(s, dt.date(2025, 10, 1), WellnessMetric.ENDURANCE_SCORE, first)
        add_wellness(s, dt.date(2026, 9, 27), WellnessMetric.ENDURANCE_SCORE, 6120.0)
    assert option(snapshot(), "perf.aerobic", "endurance").takeaway == f"{said} on 1 Oct 2025."


def test_a_single_reading_agrees_with_its_noun():
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 26), sport=SportType.BIKE, vo2max=55.0)
    card = option(snapshot(), "perf.aerobic", "vo2_bike")
    assert card.value == "55" and card.chips == {}  # one metric: no chips
    assert card.takeaway == "1 reading in the last 12 months."


def test_no_aerobic_reading_is_one_option_with_no_plot():
    card = option(snapshot(), "perf.aerobic")
    assert card.plot is None and card.takeaway == no_data("endurance score or VO2max")


def _select_count(run) -> int:
    n = {"v": 0}

    def _count(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            n["v"] += 1

    event.listen(Engine, "before_cursor_execute", _count)
    try:
        run()
    finally:
        event.remove(Engine, "before_cursor_execute", _count)
    return n["v"]


def test_vo2max_costs_no_read_per_activity():
    with open_session() as s:
        for back in range(1, 6):
            add_activity(s, TODAY - dt.timedelta(days=back), vo2max=50.0)
    few = _select_count(snapshot)
    with open_session() as s:
        for back in range(6, 46):
            add_activity(s, TODAY - dt.timedelta(days=back), vo2max=50.0)
    assert _select_count(snapshot) == few


# ── tbl.bests ────────────────────────────────────────────────────────────────


def _bests():
    with open_session() as s:
        acts = list(s.execute(select(ActivityResult).order_by(ActivityResult.started_at)).scalars())
        return build_bests(s, acts, as_of=TODAY)


def test_personal_bests_use_distance_time_all_history_and_link_their_source():
    with open_session() as s:
        older = add_activity(s, TODAY - dt.timedelta(days=500), minutes=75, km=15.0, key="older-farther-run")
        recent = add_activity(s, TODAY - dt.timedelta(days=5), minutes=90, km=10.0, key="recent-longer-time")
        s.add_all([
            PeakEffort(activity_result_id=older.id, sport_type=SportType.RUN, effort_type="pace",
                       distance_meters=5000.0, value=1200.0, recorded_at=older.started_at),
            PeakEffort(activity_result_id=recent.id, sport_type=SportType.RUN, effort_type="pace",
                       distance_meters=5000.0, value=1500.0, recorded_at=recent.started_at),
        ])
    view = _bests()
    assert [o.key for o in view.options] == ["run"]  # no bike record: left out
    card = view.options[0]
    assert card.plot.kind == "bests"
    five_k = next(row for row in card.plot.rows if row.metric == "5 km")
    assert (five_k.value, five_k.activity_key) == ("20:00 · 4:00 /km", "older-farther-run")
    assert five_k.date == TODAY - dt.timedelta(days=500)
    longest = next(row for row in card.plot.rows if row.metric == "Farthest run")
    assert (longest.value, longest.activity_key) == ("15.0 km · 1:15 h", "older-farther-run")
    # The newest record is the number; its time reads in minutes, and the caption has the pace and the day.
    assert (card.value, card.unit, card.caption) == ("20:00", "min", "5 km at 4:00 /km, Sat 17 May 2025")
    assert card.takeaway == "None set in the last 12 months."


def test_the_number_is_the_newest_record_and_the_sentence_counts_the_last_12_months():
    with open_session() as s:
        ride = add_activity(s, dt.date(2026, 8, 3), sport=SportType.BIKE, minutes=60, km=30.0, key="ride-1")
        s.add(PeakEffort(activity_result_id=ride.id, sport_type=SportType.BIKE, effort_type="power",
                         duration_seconds=1200, value=310.0, recorded_at=ride.started_at))
        older = add_activity(s, dt.date(2024, 8, 3), sport=SportType.BIKE, minutes=60, km=31.0, key="ride-2")
        s.add(PeakEffort(activity_result_id=older.id, sport_type=SportType.BIKE, effort_type="power",
                         duration_seconds=60, value=500.0, recorded_at=older.started_at))
    card = _bests().options[0]
    assert card.key == "bike" and card.chips == {}  # one sport: no chips
    assert [row.metric for row in card.plot.rows] == ["1 min power", "20 min power", "Farthest ride"]
    assert (card.value, card.unit, card.caption) == ("310", "W", "20 min power, Mon 3 Aug 2026")
    assert card.takeaway == "1 set in the last 12 months."


def test_the_farthest_session_reads_in_km_when_it_is_the_newest():
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 6), sport=SportType.BIKE, minutes=308, km=143.7, key="long-ride")
        ride = add_activity(s, dt.date(2026, 8, 3), sport=SportType.BIKE, minutes=60, km=30.0, key="ride-1")
        s.add(PeakEffort(activity_result_id=ride.id, sport_type=SportType.BIKE, effort_type="power",
                         duration_seconds=1200, value=310.0, recorded_at=ride.started_at))
    card = _bests().options[0]
    assert (card.value, card.unit, card.caption) == ("143.7", "km", "Farthest ride, Sun 6 Sep 2026")
    assert card.takeaway == "2 set in the last 12 months."


def test_the_list_is_five_rows_a_sport_and_counts_only_them():
    """The curve holds more anchors than the card lists: a record at one the list leaves out is on
    neither the list, the number nor the count."""
    with open_session() as s:
        ride = add_activity(s, dt.date(2026, 9, 1), sport=SportType.BIKE, minutes=120, km=60.0, key="ride-1")
        s.add_all([
            PeakEffort(activity_result_id=ride.id, sport_type=SportType.BIKE, effort_type="power",
                       duration_seconds=seconds, value=watts, recorded_at=ride.started_at)
            for seconds, watts in ((5, 900.0), (30, 600.0), (60, 450.0), (180, 380.0), (300, 350.0), (720, 320.0),
                                   (1200, 310.0), (3600, 280.0))
        ])
        run = add_activity(s, dt.date(2026, 9, 2), minutes=60, km=12.0, key="run-1")
        s.add_all([
            PeakEffort(activity_result_id=run.id, sport_type=SportType.RUN, effort_type="pace",
                       distance_meters=metres, value=seconds, recorded_at=run.started_at)
            for metres, seconds in ((400.0, 80.0), (800.0, 170.0), (1000.0, 215.0), (1609.0, 360.0), (3000.0, 700.0),
                                    (5000.0, 1200.0), (10000.0, 2500.0))
        ])
    bike, run_card = _bests().options
    assert [row.metric for row in bike.plot.rows] == [
        "1 min power", "5 min power", "20 min power", "60 min power", "Farthest ride",
    ]
    assert bike.takeaway == "5 set in the last 12 months."
    assert (bike.value, bike.unit) == ("450", "W")  # a tie on the day: the list's first
    assert [row.metric for row in run_card.plot.rows] == ["1 km", "1 mile", "5 km", "10 km", "Farthest run"]
    # A kilometre's time is its pace, said once.
    assert run_card.plot.rows[0].value == "3:35 /km" and run_card.plot.rows[1].value == "6:00 · 3:44 /km"


def test_personal_bests_with_nothing_yet_is_one_option_with_no_plot():
    card = option(snapshot(), "tbl.bests")
    assert card.plot is None and card.takeaway == "No personal best data yet."
