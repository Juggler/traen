"""The Calendar's wide-screen grid (``traen.pages.dashboard.grid``), read on Tue 2026-09-29 (2026-W40).

Four weeks, the one before the focus week first, each Today's summary of the week beside its
figures. The figures are Stats' own (one source per question): this week's planned and trained
numbers are what Weekly volume shows for it, the load is the trajectory's history at a week's end
and its projection for a drafted week, and nothing is estimated where Stats estimates nothing.
"""
from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.dashboard_plots import load_days
from tests.traen.pages.dashboard.stats_seed import (
    CLOCK,
    COMMUTE,
    MONDAY,
    TODAY,
    add_activity,
    option,
    ride_session,
    run_session,
    snapshot,
    week,
)
from traen.analytics.estimate_labels import TSB_BANDS, tsb_band
from traen.coach.commitments import put_commitment
from traen.db.session import open_session
from traen.enums import SportType
from traen.memo import analytics_memo
from traen.pages.dashboard.grid import build_calendar_grid, grid_weeks
from traen.pages.dashboard.load import TRAJECTORY_NOTE
from traen.pages.dashboard.plan_view import build_week_summaries
from traen.plan.commitments import StandingCommitment
from traen.plan.dates import iso_week_of
from traen.schemas.dashboard import CalendarGridPayload

LAST_WEEK = dt.date(2026, 9, 21)
#: Two commute legs of 31 minutes (19 TSS each) every weekday (``stats_seed.COMMUTE``).
COMMUTE_WEEK_MINUTES = 10 * 31.0

W39 = week(
    "2026-W39", run_session("s_grid000001", "tue", "Easy run", 45.0),
    run_session("s_grid000002", "thu", "Tempo run", 60.0, "tempo"),
)
W40 = week(
    "2026-W40", run_session("s_grid000003", "mon", "Easy run", 45.0),
    run_session("s_grid000004", "tue", "Tempo run", 60.0, "tempo"),
    run_session("s_grid000005", "sun", "Long run", 80.0, "long"),
)
W41 = week(
    "2026-W41", run_session("s_grid000006", "tue", "Easy run", 45.0),
    ride_session("s_grid000007", "sat", "Long ride", 120.0),
)
#: 2026-W42 holds no stored week, only its role.
W42_ROLE = {"kind": "week", "status": "set", "week": "2026-W42", "role": "unload", "hours": {"min": 5, "max": 6},
            "intent": "A lighter week."}


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(CLOCK, tick=False):
        yield


def _grid(focus: str | None = None, *, as_of: dt.date = TODAY) -> CalendarGridPayload:
    """The grid as the route builds it: inside one request memo."""
    with open_session() as s, analytics_memo():
        return build_calendar_grid(s, as_of=as_of, focus_week=focus)


def _history(first_back: int = 9, last_back: int = 200) -> None:
    """A run every other day up to the Sunday before last week, so last week holds only what a test
    adds and the load model is warm."""
    with open_session() as s:
        for back in range(first_back, last_back, 2):
            add_activity(s, TODAY - dt.timedelta(days=back), load=60.0)


def _role(content: dict) -> None:
    from tests.traen.plan_items.seed import seed_item

    with open_session() as s:
        seed_item(s, "i_week00000042", content)


@pytest.fixture
def season(seed_coach_db) -> CalendarGridPayload:
    seed_coach_db(weeks={"2026-W39": W39, "2026-W40": W40, "2026-W41": W41})
    _role(W42_ROLE)
    _history()
    with open_session() as s:
        put_commitment(s, StandingCommitment.model_validate(COMMUTE))
        add_activity(s, LAST_WEEK + dt.timedelta(days=1), minutes=50, load=60.0, key="done-tue")  # s_grid000001's
        add_activity(s, LAST_WEEK + dt.timedelta(days=5), sport=SportType.BIKE, minutes=90, load=80.0, km=40.0,
                     key="unplanned-sat")
        add_activity(s, MONDAY, minutes=40, load=45.0, key="done-mon")  # s_grid000003's
    return _grid()


def _weeks(grid: CalendarGridPayload) -> dict:
    return {w.iso_week: w for w in grid.weeks}


# ── the rows ─────────────────────────────────────────────────────────────────


def test_the_rows_are_the_week_before_the_focus_and_the_two_after_it_in_order(season):
    assert [w.iso_week for w in season.weeks] == ["2026-W39", "2026-W40", "2026-W41", "2026-W42"]
    assert (season.today, season.current_week, season.focus_week) == (TODAY, "2026-W40", "2026-W40")
    assert season.available_weeks == ["2026-W39", "2026-W40", "2026-W41"]
    assert season.role_weeks == ["2026-W42"]
    assert [(w.start_date, w.end_date) for w in season.weeks][0] == (LAST_WEEK, LAST_WEEK + dt.timedelta(days=6))
    later = _grid("2026-W42")
    assert [w.iso_week for w in later.weeks] == ["2026-W41", "2026-W42", "2026-W43", "2026-W44"]
    assert later.focus_week == "2026-W42" and later.current_week == "2026-W40"
    assert CalendarGridPayload.model_validate_json(season.model_dump_json()) == season


def test_the_rows_cross_a_year_and_its_53rd_week():
    assert grid_weeks("2027-W01") == ["2026-W53", "2027-W01", "2027-W02", "2027-W03"]
    assert grid_weeks("2026-W52") == ["2026-W51", "2026-W52", "2026-W53", "2027-W01"]
    for edge in ("0001-W01", "9999-W52"):
        with pytest.raises(OverflowError):
            grid_weeks(edge)
    with pytest.raises(ValueError):
        grid_weeks("2025-W53")


def test_a_week_of_role_alone_comes_back_with_its_role_and_commitments(season):
    w42 = _weeks(season)["2026-W42"]
    assert (w42.sessions, w42.notes, w42.unplanned) == ([], None, [])
    assert (w42.role.role, w42.role.hours_min, w42.role.hours_max) == ("unload", 5, 6)
    assert [c.date for c in w42.commitments] == [dt.date(2026, 10, 12) + dt.timedelta(days=i) for i in range(5)]
    assert w42.figures.model_dump() == {"state": "undrafted", "trained_minutes": None, "trained_tss": None,
                                        "planned_minutes": None, "planned_tss": None, "load": None}
    assert w42.session_loads == {}


def test_every_week_comes_back_for_an_athlete_with_no_plan_at_all(seed_coach_db):
    """``build_plan_payload`` returns None for an athlete with neither a stored week nor a week item,
    and under ``summary_only`` it returns the present week alone: the grid's weeks are built by
    ``build_week_summaries``, which shows every week asked, with what was recorded in it."""
    seed_coach_db(weeks={})
    with open_session() as s:
        add_activity(s, LAST_WEEK + dt.timedelta(days=2), minutes=50, load=55.0, key="no-plan-run")
    grid = _grid()
    assert [w.iso_week for w in grid.weeks] == ["2026-W39", "2026-W40", "2026-W41", "2026-W42"]
    w39 = _weeks(grid)["2026-W39"]
    assert [(u.activity_key, u.duration_min) for u in w39.unplanned] == [("no-plan-run", 50.0)]
    assert (w39.figures.trained_minutes, w39.figures.trained_tss, w39.figures.planned_minutes) == (50.0, 55.0, None)
    assert (grid.available_weeks, grid.role_weeks) == ([], [])
    with open_session() as s, analytics_memo():
        summaries = build_week_summaries(s, as_of=TODAY, iso_weeks=["2026-W41", "2026-W39"])
    assert [w.iso_week for w in summaries] == ["2026-W39", "2026-W41"]


# ── the figures ──────────────────────────────────────────────────────────────


def test_each_week_has_its_state(season):
    assert [w.figures.state for w in season.weeks] == ["past", "current", "drafted", "undrafted"]


def test_this_weeks_figures_are_what_weekly_volume_shows_for_it(season):
    """One source per question (``ui-ux.md`` charts rule 9): planned minutes and TSS (sessions plus
    commitments) and trained TSS and minutes are the Weekly volume card's own numbers for the week."""
    snap = snapshot()
    tss = {iso_week_of(w.start): w for w in option(snap, "load.weekly", "tss.all").plot.bars()}
    hours = {iso_week_of(w.start): w for w in option(snap, "load.weekly", "hours.all").plot.bars()}
    for iso in ("2026-W40", "2026-W41"):
        figures = _weeks(season)[iso].figures
        assert figures.planned_tss == tss[iso].planned, iso
        assert round(figures.planned_minutes / 60, 3) == hours[iso].planned, iso
    now = _weeks(season)["2026-W40"].figures
    assert now.trained_tss == tss["2026-W40"].done == 45.0
    assert round(now.trained_minutes / 60, 3) == hours["2026-W40"].done
    assert now.trained_minutes == 40.0
    assert now.planned_minutes == 45.0 + 60.0 + 80.0 + COMMUTE_WEEK_MINUTES


def test_a_past_week_has_planned_minutes_from_its_plan_and_no_planned_tss(season):
    """Stats estimates nothing for the past: the planned minutes are the week's own sessions and
    commitments, summed as Stats sums this week's; its TSS is not estimated again."""
    past = _weeks(season)["2026-W39"].figures
    assert past.planned_minutes == 45.0 + 60.0 + COMMUTE_WEEK_MINUTES
    assert past.planned_tss is None
    assert (past.trained_minutes, past.trained_tss) == (50.0 + 90.0, 60.0 + 80.0)  # the unplanned ride counts
    assert _weeks(season)["2026-W41"].figures.trained_minutes is None


def test_a_weeks_commitment_minutes_count_every_day_while_its_rows_start_today(season):
    """A week's planned time counts its standing commitments from Monday, as Stats does, so the phone's
    week figures (``weekFigures``, which read ``commitment_minutes``) and the grid's column agree;
    the expected rows are drawn from today on (past days are the activity mirror's)."""
    weeks = _weeks(season)
    for iso in ("2026-W39", "2026-W40", "2026-W41", "2026-W42"):
        assert weeks[iso].commitment_minutes == {"bike": COMMUTE_WEEK_MINUTES}, iso
    assert weeks["2026-W39"].commitments == []
    assert min(c.date for c in weeks["2026-W40"].commitments) == TODAY
    figures = weeks["2026-W40"].figures
    assert figures.planned_minutes == sum(s.duration_min for s in weeks["2026-W40"].sessions) + COMMUTE_WEEK_MINUTES


def _ill(item_id: str, onset: dt.date, closed_on: dt.date | None = None) -> None:
    """An illness as the athlete's Claude stores it (an episode of type illness): open without
    ``closed_on``, else resolved. Made-up content."""
    from tests.traen.plan_items.seed import seed_item

    content = {"kind": "episode", "episode_type": "illness", "site": "throat",
               "status": "active" if closed_on is None else "resolved", "onset": onset.isoformat(),
               "next_check_on": "not stated", "rests_on": "i_illfact00001", "current_state": "not stated"}
    if closed_on is not None:
        content["closed_on"] = closed_on.isoformat()
    with open_session() as s:
        seed_item(s, item_id, content)


def test_a_weeks_days_ill_are_bands_within_it_never_past_today(season):
    """An illness open since last Saturday is a band over last week's weekend and one over this week
    through today, none ahead; a closed one in the same week is its own band (the counting rule is
    ``items_read.illness_spans``': onset through ``closed_on``, both included)."""
    _ill("i_illgrid00001", LAST_WEEK + dt.timedelta(days=5))
    _ill("i_illgrid00002", LAST_WEEK + dt.timedelta(days=1), LAST_WEEK + dt.timedelta(days=2))
    weeks = _weeks(_grid())
    bands = {iso: [(b.first, b.last) for b in w.ill] for iso, w in weeks.items()}
    assert bands == {
        "2026-W39": [(LAST_WEEK + dt.timedelta(days=1), LAST_WEEK + dt.timedelta(days=2)),
                     (LAST_WEEK + dt.timedelta(days=5), LAST_WEEK + dt.timedelta(days=6))],
        "2026-W40": [(MONDAY, TODAY)],
        "2026-W41": [], "2026-W42": [],
    }


def test_a_role_that_cannot_read_the_plan_store_gets_the_grid_with_no_days_ill(season, monkeypatch):
    from traen.plan import items_read

    _ill("i_illgrid00003", MONDAY)
    monkeypatch.setattr(items_read, "items_readable", lambda session: False)
    grid = _grid()
    assert all(w.ill == [] for w in grid.weeks)
    assert [w.iso_week for w in grid.weeks] == ["2026-W39", "2026-W40", "2026-W41", "2026-W42"]


def test_a_past_week_and_this_week_end_on_the_banded_history(season):
    plot = option(snapshot(), "load.trajectory").plot
    history = {p.date: p for p in load_days(plot.past)}
    for iso, day in (("2026-W39", dt.date(2026, 9, 27)), ("2026-W40", TODAY)):
        load = _weeks(season)[iso].figures.load
        point = history[day]
        assert (load.on, load.ctl, load.atl, load.tsb) == (day, point.ctl, point.atl, point.tsb), iso
        assert load.band == tsb_band(point.tsb) and load.band is not None and not load.projected, iso


def test_this_weeks_load_is_the_history_not_the_forecasts_first_day(season):
    """The tempo run due today is in the forecast's first day (BH-27) but not yet in the history,
    which the grid reads for this week (Neon's trap)."""
    plot = option(snapshot(), "load.trajectory").plot
    ahead = load_days(plot.ahead)[0]
    load = _weeks(season)["2026-W40"].figures.load
    assert ahead.date == TODAY and ahead.atl > load.atl
    assert load.atl == load_days(plot.past)[-1].atl


def test_a_drafted_weeks_load_is_the_projection_at_its_sunday_with_no_band(season):
    plot = option(snapshot(), "load.trajectory").plot
    sunday = dt.date(2026, 10, 11)
    projected = {p.date: p for p in load_days(plot.ahead)}[sunday]
    load = _weeks(season)["2026-W41"].figures.load
    assert (load.on, load.ctl, load.atl, load.tsb) == (sunday, projected.ctl, projected.atl, projected.tsb)
    assert (load.band, load.projected) == (None, True)
    assert plot.end == sunday  # the last drafted Sunday: W42 has no stored week, and no load


def test_a_drafted_week_past_an_undrafted_hole_has_no_load_and_no_estimate(seed_coach_db):
    """W42 is not drafted, so W43 is past every card's horizon: its minutes are its plan's, but it
    has no projected load and no TSS, as Stats draws none."""
    seed_coach_db(weeks={"2026-W40": W40, "2026-W41": W41,
                         "2026-W43": week("2026-W43", run_session("s_grid000009", "wed", "Run", 50.0))})
    _history()
    grid = _weeks(_grid("2026-W41"))
    assert [w.figures.state for w in grid.values()] == ["current", "drafted", "undrafted", "drafted"]
    hole = grid["2026-W43"]
    assert hole.figures.model_dump() == {"state": "drafted", "trained_minutes": None, "trained_tss": None,
                                         "planned_minutes": 50.0, "planned_tss": None, "load": None}
    assert hole.session_loads["s_grid000009"].planned is None
    assert grid["2026-W41"].figures.load.projected


def test_the_load_is_none_while_the_history_is_too_young(seed_coach_db):
    """CTL, ATL and TSB are None in a history's first days (``compute_load_curve``'s warm-up): kept
    None, and no load is sent at all."""
    seed_coach_db(weeks={"2026-W40": W40})
    _history(first_back=1, last_back=4)
    grid = _weeks(_grid())
    assert grid["2026-W40"].figures.load is None
    assert grid["2026-W39"].figures.load is None
    assert grid["2026-W40"].figures.trained_tss == 60.0  # 2 days back, in this week


def test_the_note_and_bands_are_the_load_charts(season):
    assert season.note == TRAJECTORY_NOTE
    assert [(b.key, b.range, b.words) for b in season.bands] == list(TSB_BANDS)


# ── a session's TSS ──────────────────────────────────────────────────────────


def test_a_sessions_tss_is_its_matched_activitys_and_stats_estimate(season):
    loads = {sid: (load.done, load.planned) for w in season.weeks for sid, load in w.session_loads.items()}
    assert set(loads) == {s.id for w in season.weeks for s in w.sessions}
    assert loads["s_grid000001"] == (60.0, None)  # done last week: no estimate for the past
    assert loads["s_grid000002"] == (None, None)  # missed last week: none either (accepted)
    done_mon, planned_mon = loads["s_grid000003"]
    assert done_mon == 45.0 and planned_mon is not None
    assert loads["s_grid000004"][0] is None  # due today, not done
    # The planned TSS of a drafted week's sessions plus its commitments is the week's planned TSS.
    w41 = _weeks(season)["2026-W41"]
    commutes = 10 * COMMUTE["expected"]["estimated_load"]
    assert sum(load.planned for load in w41.session_loads.values()) + commutes == pytest.approx(
        w41.figures.planned_tss, abs=0.15)
    assert [s.status for s in _weeks(season)["2026-W39"].sessions] == ["completed", "missed"]
