"""The range row (3m, 6m, 1y, 2y): which ranges a card offers, where each starts, what it says at each.

Read on Tue 2026-09-29 unless a test travels. A card opens on today's window; a longer range is offered
only where the card's data reaches its start (give or take a week), and a row of fewer than two is not
drawn. The plot is built once at the longest range offered; the number and sentence of each range are
built here.
"""
from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from sqlalchemy import event
from sqlalchemy.engine import Engine

from tests.traen.dashboard_plots import load_days
from tests.traen.pages.dashboard.stats_seed import (
    CLOCK,
    CPH,
    STEADY,
    STEADY_ONLY,
    TODAY,
    add_activity,
    add_wellness,
    option,
    run_session,
    snapshot,
    week,
)
from traen.analytics.duration_curve import get_duration_curves
from traen.db.models import PeakEffort, WellnessMetric
from traen.db.session import open_session
from traen.enums import SportType
from traen.memo import analytics_memo
from traen.pages.dashboard._range import DAYS, REACH_GRACE, WEEKS, day_starts, offered, week_starts
from traen.plan.dates import iso_week_of

MONDAY = dt.date(2026, 9, 28)


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(CLOCK, tick=False):
        yield


def _ranges(snap, view: str) -> list[str]:
    return [r.key for r in snap.views[view].ranges]


# ── which ranges ─────────────────────────────────────────────────────────────


def test_a_range_is_offered_from_the_day_the_data_reaches_its_start_give_or_take_a_week():
    starts = week_starts(MONDAY)
    year = starts["1y"]
    assert offered(starts, "6m", year) == ["3m", "6m", "1y"]
    assert offered(starts, "6m", year + REACH_GRACE) == ["3m", "6m", "1y"]
    assert offered(starts, "6m", year + REACH_GRACE + dt.timedelta(days=1)) == ["3m", "6m"]
    assert offered(starts, "6m", starts["2y"] - dt.timedelta(days=300)) == ["3m", "6m", "1y", "2y"]
    # Up to the default every range is there with any data; a card with none has no row.
    assert offered(starts, "6m", MONDAY) == ["3m", "6m"]
    assert offered(starts, "6m", None) == []
    # A row of fewer than two is not drawn: a card opening on its shortest needs a longer one reached.
    assert offered(starts, "3m", MONDAY) == []


def test_each_range_starts_on_its_own_span_through_this_week_or_today():
    assert week_starts(MONDAY) == {key: MONDAY - dt.timedelta(weeks=n - 1) for key, n in WEEKS.items()}
    assert week_starts(MONDAY)["6m"] == dt.date(2026, 4, 6)  # the 26 weeks the cards always had
    assert day_starts(TODAY) == {key: TODAY - dt.timedelta(days=n - 1) for key, n in DAYS.items()}
    assert day_starts(TODAY)["3m"] == TODAY - dt.timedelta(days=89)  # the 90 nights


def test_weekly_volume_offers_only_the_ranges_its_data_reaches(seed_coach_db):
    with open_session() as s:
        add_activity(s, TODAY - dt.timedelta(days=200))
        add_activity(s, MONDAY)
    snap = snapshot()
    assert _ranges(snap, "load.weekly") == ["3m", "6m"]
    assert snap.views["load.weekly"].default_range == "6m"
    card = option(snap, "load.weekly", "tss.all")
    assert len(card.plot.bars()) == 26  # its plot is built at the longest range offered
    with open_session() as s:
        add_activity(s, TODAY - dt.timedelta(days=500))
    snap = snapshot()
    assert _ranges(snap, "load.weekly") == ["3m", "6m", "1y"]
    assert len(option(snap, "load.weekly", "tss.all").plot.bars()) == 52


# ── ISO week 53 ──────────────────────────────────────────────────────────────


def test_a_53_week_year_keeps_its_week_53_on_every_weekly_range(seed_coach_db):
    """2026 has a W53 (28 December to 3 January): read in 2027-W01, it is a bar of its own, the longest
    run is named by it, and two years back it carries its year, since a W53 is not every year's."""
    tuesday = dt.date(2027, 1, 5)
    with time_machine.travel(dt.datetime(2027, 1, 5, 12, 0, tzinfo=CPH), tick=False):
        seed_coach_db(weeks={"2027-W01": week("2027-W01", run_session("s_wk53000001", "sun", "Run", 40.0))})
        with open_session() as s:
            add_activity(s, dt.date(2026, 12, 29), minutes=150, km=30.0)  # W53
            add_activity(s, dt.date(2027, 1, 4), minutes=40, km=8.0)  # this week
            add_activity(s, dt.date(2024, 11, 5), minutes=60, km=12.0)  # two years back
        snap = snapshot(as_of=tuesday)
    hours = {iso_week_of(w.start): w for w in option(snap, "load.weekly", "hours.run").plot.bars()}
    assert hours["2026-W53"].done == 2.5 and hours["2027-W01"].state == "current"
    assert hours["2026-W52"].done == 0.0
    assert _ranges(snap, "vol.longest") == ["3m", "6m", "1y", "2y"]
    longest = option(snap, "vol.longest", "time.run")
    assert longest.takeaway == "The longest in the last 6 months was 2:30 h, in W53."
    assert longest.by_range["2y"].takeaway == "The longest in the last 2 years was 2:30 h, in W53 2026."


# ── what each range says ─────────────────────────────────────────────────────


def test_a_sentence_that_names_its_window_names_the_chosen_range():
    with open_session() as s:
        # Last week, three months back and in the year's first week: EF 1.1, 1.2 and 1.4.
        for back, watts in ((8, 165.0), (100, 180.0), (355, 210.0)):
            add_activity(s, TODAY - dt.timedelta(days=back), sport=SportType.BIKE, minutes=60, avg_hr=150,
                         weighted_power=watts, **STEADY)
    snap = snapshot()
    assert _ranges(snap, "perf.efficiency") == ["3m", "6m", "1y"]
    bike = option(snap, "perf.efficiency", "bike")
    assert bike.takeaway == "The 6-month mean is 1.15 W per bpm, over 2 weeks" + STEADY_ONLY
    assert bike.by_range["3m"].takeaway == "The 3-month mean is 1.10 W per bpm, over 1 week" + STEADY_ONLY
    assert bike.by_range["1y"].takeaway == "The 12-month mean is 1.23 W per bpm, over 3 weeks" + STEADY_ONLY
    assert {words.value for words in bike.by_range.values()} == {bike.value} == {"1.10"}  # the newest week


def test_a_range_with_no_reading_says_so():
    with open_session() as s:
        add_activity(s, TODAY - dt.timedelta(days=150), sport=SportType.BIKE, minutes=60, avg_hr=150,
                     weighted_power=150.0, **STEADY)
    bike = option(snapshot(), "perf.efficiency", "bike")
    assert bike.by_range["3m"].takeaway == "No week with a reading in the last 3 months."


def test_efficiencys_running_week_follows_each_ranges_own_weeks():
    """The week still running is partial (chart rule 8): a range leaves it out where it holds a whole week
    with a reading, as the 26-week card did, and keeps it where it holds none. Rides 51 weeks ago, nothing
    for months, one ride this week: 6m leads with this week as the old card did, 1y with the year-old week."""
    with open_session() as s:
        add_activity(s, TODAY - dt.timedelta(weeks=51), sport=SportType.BIKE, minutes=60, avg_hr=150,
                     weighted_power=180.0, **STEADY)
        add_activity(s, TODAY - dt.timedelta(days=1), sport=SportType.BIKE, minutes=60, avg_hr=150,
                     weighted_power=165.0, **STEADY)
    snap = snapshot()
    assert _ranges(snap, "perf.efficiency") == ["3m", "6m", "1y"]
    bike = option(snap, "perf.efficiency", "bike")
    assert (bike.value, bike.caption) == ("1.10", "This week so far")  # the 26-week card's number and caption
    assert bike.takeaway == "The 6-month mean is 1.10 W per bpm, over 1 week" + STEADY_ONLY
    year = bike.by_range["1y"]
    a_year_ago = TODAY - dt.timedelta(weeks=51) - dt.timedelta(days=TODAY.weekday())
    assert (year.value, year.caption) == ("1.20", f"Week of {a_year_ago.day} {a_year_ago:%b}")
    assert year.takeaway == "The 12-month mean is 1.20 W per bpm, over 1 week" + STEADY_ONLY
    # The plot holds this week's reading, and names the newest whole week, so a range that holds that week
    # draws this one out (web/src/lib/stats/window.js).
    assert bike.plot.values[-1] == pytest.approx(1.1, abs=0.001) and bike.plot.newest_whole_week == a_year_ago


def test_weekly_volumes_words_are_the_same_at_every_range(seed_coach_db):
    """Its number is this week's and its sentence the last four whole weeks': no range changes them."""
    with open_session() as s:
        for back in range(1, 500, 3):
            add_activity(s, TODAY - dt.timedelta(days=back))
    card = option(snapshot(), "load.weekly", "tss.all")
    assert card.by_range == {}


# ── the trajectory ───────────────────────────────────────────────────────────


def test_the_trajectory_reaches_back_through_its_ranges_and_its_plan_is_the_same(seed_coach_db):
    seed_coach_db(weeks={"2026-W40": week("2026-W40", run_session("s_traj000001", "sun", "Long run", 90.0))})
    with open_session() as s:
        for back in range(1, 800, 2):
            add_activity(s, TODAY - dt.timedelta(days=back))
    snap = snapshot()
    view = snap.views["load.trajectory"]
    assert _ranges(snap, "load.trajectory") == ["3m", "6m", "1y", "2y"] and view.default_range == "3m"
    plot = view.options[0].plot
    history = load_days(plot.past)
    assert history[0].date == TODAY - dt.timedelta(weeks=104) + dt.timedelta(days=1) == plot.start
    assert history[-1].date == TODAY and len(history) == 104 * 7
    three = next(r for r in view.ranges if r.key == "3m")
    assert three.start == TODAY - dt.timedelta(days=83)  # the twelve weeks it always opened on
    assert load_days(plot.ahead)[0].date == TODAY and load_days(plot.ahead)[-1].date == dt.date(2026, 10, 4)
    assert view.options[0].by_range == {}  # its sentence is the last four weeks and the plan's, at every range


# ── the body ─────────────────────────────────────────────────────────────────


def test_a_body_card_draws_each_night_to_six_months_and_each_weeks_mean_beyond(seed_coach_db):
    with open_session() as s:
        for back in range(0, 400):
            add_wellness(s, TODAY - dt.timedelta(days=back), WellnessMetric.RESTING_HR, 48.0 + back % 7)
    snap = snapshot()
    assert _ranges(snap, "well.rhr") == ["3m", "6m", "1y"]
    plot = option(snap, "well.rhr").plot
    assert plot.start == TODAY - dt.timedelta(days=179) and len(plot.values) == 180  # each night, to 6m
    assert plot.weeks is not None and plot.weeks.start == dt.date(2025, 9, 29)  # the Monday a year back
    assert len(plot.weeks.values) == 53 and plot.weeks.values[-1] == pytest.approx(48.5, abs=0.01)
    assert option(snap, "well.rhr").by_range == {}  # with a baseline the sentence is the newest night's


def test_a_body_card_whose_nights_do_not_reach_six_months_has_no_row(seed_coach_db):
    with open_session() as s:
        for back in range(0, 100):
            add_wellness(s, TODAY - dt.timedelta(days=back), WellnessMetric.OVERNIGHT_HRV, 50.0)
    snap = snapshot()
    assert _ranges(snap, "well.hrv") == [] and snap.views["well.hrv"].default_range is None
    plot = option(snap, "well.hrv").plot
    assert plot.start == TODAY - dt.timedelta(days=89) and plot.weeks is None


def test_a_long_range_is_offered_by_the_first_reading_at_all_not_the_first_the_read_holds():
    """The body cards read their nights from two years' start, so their first night held says nothing of
    what lies before. A gap around that start, with older nights, still offers 2y; nothing before a
    year back offers no more than 1y. The same for the endurance score."""
    with open_session() as s:
        for back in [*range(0, 700), *range(745, 800)]:  # no night from 700 to 744 days back
            add_wellness(s, TODAY - dt.timedelta(days=back), WellnessMetric.OVERNIGHT_HRV, 50.0)
            add_wellness(s, TODAY - dt.timedelta(days=back), WellnessMetric.ENDURANCE_SCORE, 6500.0)
        for back in range(0, 300):
            add_wellness(s, TODAY - dt.timedelta(days=back), WellnessMetric.RESTING_HR, 48.0)
        for back in (0, 200, 760):  # weighed two years and a month back, then not for nearly 20 months
            add_wellness(s, TODAY - dt.timedelta(days=back), WellnessMetric.WEIGHT, 74.0)
    snap = snapshot()
    assert _ranges(snap, "well.hrv") == ["3m", "6m", "1y", "2y"]
    assert _ranges(snap, "perf.aerobic") == ["3m", "6m", "1y", "2y"]
    assert _ranges(snap, "well.weight") == ["3m", "6m", "1y", "2y"]
    assert _ranges(snap, "well.rhr") == ["3m", "6m"]  # nothing before a year back: neither 1y nor 2y


def test_weight_counts_its_readings_over_the_chosen_range():
    with open_session() as s:
        # The oldest a week inside two years' start: far enough back to reach it.
        for back, kg in ((0, 75.0), (50, 74.5), (150, 73.5), (300, 72.0), (725, 68.0)):
            add_wellness(s, TODAY - dt.timedelta(days=back), WellnessMetric.WEIGHT, kg)
    snap = snapshot()
    assert _ranges(snap, "well.weight") == ["3m", "6m", "1y", "2y"]
    card = option(snap, "well.weight")
    assert card.takeaway == "+1.5 kg over 3 readings in the last 6 months."
    assert card.by_range["3m"].takeaway == "+0.5 kg over 2 readings in the last 3 months."
    assert card.by_range["1y"].takeaway == "+3.0 kg over 4 readings in the last 12 months."
    assert card.by_range["2y"].takeaway == "+7.0 kg over 5 readings in the last 2 years."
    # The readings to six months, and each week's mean from two years back.
    assert card.plot.sparse and len(card.plot.values) == 3 and card.plot.weeks is not None


# ── best efforts ─────────────────────────────────────────────────────────────


def _peak(s, back: int, watts: float) -> None:
    ride = add_activity(s, TODAY - dt.timedelta(days=back), sport=SportType.BIKE, minutes=60, km=30.0)
    s.add(PeakEffort(activity_result_id=ride.id, sport_type=SportType.BIKE, effort_type="power",
                     duration_seconds=1200, value=watts, recorded_at=ride.started_at))


def test_best_efforts_draw_the_chosen_ranges_curve_against_all_time():
    with open_session() as s:
        _peak(s, 20, 280.0)
        _peak(s, 150, 300.0)
        _peak(s, 300, 310.0)
        _peak(s, 900, 330.0)
    snap = snapshot()
    assert _ranges(snap, "perf.best_efforts") == ["3m", "6m", "1y", "2y"]
    card = option(snap, "perf.best_efforts", "bike")
    best = {c.period: next(p.value for p in c.points if p.anchor == "20min") for c in card.plot.curves}
    assert best == {"3m": 280.0, "6m": 300.0, "1y": 310.0, "2y": 310.0, "all": 330.0}
    assert (card.value, card.caption) == ("280", "Best 20 min, last 12 weeks")
    assert (card.by_range["1y"].value, card.by_range["1y"].caption) == ("310", "Best 20 min, last 12 months")
    assert card.takeaway == card.by_range["2y"].takeaway == "All-time 330 W, Apr 2024."


def _statements(read) -> int:
    """The statements ``read`` sends, in a session of its own whose stamping statements are left out."""
    count = {"n": 0}

    def _count(conn, cursor, statement, parameters, context, executemany):
        if "peak_efforts" in statement:
            count["n"] += 1

    with open_session() as s, analytics_memo():
        event.listen(Engine, "before_cursor_execute", _count)
        try:
            read(s)
        finally:
            event.remove(Engine, "before_cursor_execute", _count)
    return count["n"]


def test_best_efforts_end_on_the_snapshots_day_not_the_clocks():
    """A snapshot built for an earlier day (a back-dated ``as_of``) leaves out an effort after it: every
    range ends on the snapshot's day, as the 12 weeks did, whatever the clock says."""
    with open_session() as s:
        _peak(s, 30, 280.0)
        _peak(s, 2, 320.0)  # after the snapshot's day
    as_of = TODAY - dt.timedelta(days=10)
    card = option(snapshot(as_of=as_of), "perf.best_efforts", "bike")
    for curve in card.plot.curves[:-1]:
        assert curve.end == as_of
        assert [p.value for p in curve.points if p.anchor == "20min"] == [280.0], curve.period
    assert card.value == "280"


def test_the_ranges_curves_are_one_read_a_sport_however_many_ranges():
    """Best efforts' extra ranges cost no statement of their own (WP24: at most two in all)."""
    with open_session() as s:
        _peak(s, 20, 280.0)
        _peak(s, 300, 310.0)
    starts = tuple(TODAY - dt.timedelta(weeks=n) for n in (12, 26, 52, 104))
    curves = {}

    def four(s) -> None:
        curves.update(get_duration_curves(s, sport="bike", starts=starts, end=TODAY))
        get_duration_curves(s, sport="bike", starts=starts, end=TODAY)  # memoised in the request

    assert _statements(four) == 1
    assert _statements(lambda s: get_duration_curves(s, sport="bike", starts=starts[:1], end=TODAY)) == 1
    assert [c[0]["best_power_w"] if c else None for c in (curves[start] for start in starts)] == [280, 280, 310, 310]
