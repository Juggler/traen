"""Weekly volume, CTL/ATL/TSB and plan completion, all read on Tue 2026-09-29.

`load.weekly` is Weekly volume (WP24): it opens on TSS for All, Weekly load's own numbers (pinned
against PR 1's builder on ``parity_seed``), at 26 weeks back through the last drafted week, done
solid and the week's whole expected value as an outline. `load.trajectory` is daily on both sides
of today, its planned part the forecast's own day loop. `plan.completion` counts the sessions done
of those due over its twelve weeks. Stats has no top tiles (WP24), so nothing here reads a headline.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine

from tests.traen.candidate_fixtures import add_candidate
from tests.traen.dashboard_plots import load_days
from tests.traen.pages.dashboard.parity_seed import seed_parity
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
from traen.analytics.estimate_labels import tsb_band
from traen.analytics.forecast.estimator import estimate_session_tss
from traen.analytics.load import compute_load_curve
from traen.analytics.zones_view import build_threshold_dict, resolver_inputs
from traen.coach.commitments import put_commitment
from traen.coach.forecast_read import build_forecast
from traen.db.models import AnchorId, AnchorSport
from traen.db.session import open_session
from traen.pages.dashboard._data import load_activities
from traen.pages.dashboard._text import no_plan
from traen.pages.dashboard.comparison import slot_of
from traen.pages.dashboard.load import CTL_NOTE, _ctl_moved
from traen.pages.dashboard.stats_context import curve_days
from traen.plan.commitments import StandingCommitment
from traen.plan.dates import iso_week_of
from traen.plan.loader import load_all_weeks
from traen.schemas.dashboard import LoadTrajectoryPlot, WeekBar

W40 = week(
    "2026-W40", run_session("s_load000001", "mon", "Easy run", 45.0),
    run_session("s_load000002", "sun", "Long run", 80.0, "long"),
)
W41 = week(
    "2026-W41", run_session("s_load000003", "tue", "Easy run", 45.0),
    ride_session("s_load000004", "sat", "FTP Test", 57.0, "test", protocol="ftp_20min"),
)


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(CLOCK, tick=False):
        yield


def _seed_runs(days_back: range, *, load: float = 60.0) -> None:
    with open_session() as s:
        for back in days_back:
            add_activity(s, TODAY - dt.timedelta(days=back), load=load, session_intent={"primary": "endurance"})


def _planned_load(iso: str) -> float:
    """The forecast estimator's load for a stored week, every session of it."""
    with open_session() as s:
        thresholds, zone_sets = resolver_inputs(s, as_of=TODAY)
        stored = next(w for w in load_all_weeks(s) if w.iso_week == iso)
        return sum(round(estimate_session_tss(p, thresholds, zone_sets).tss, 1) for p in stored.sessions)


@pytest.fixture
def season(seed_coach_db):
    seed_coach_db(weeks={"2026-W40": W40, "2026-W41": W41})
    _seed_runs(range(1, 200, 2))  # every other day, yesterday included
    return snapshot()


# ── load.weekly: weekly volume ───────────────────────────────────────────────


def _tss(snap):
    return option(snap, "load.weekly", "tss.all")


def _weeks(card) -> dict[str, WeekBar]:
    return {iso_week_of(w.start): w for w in card.plot.bars()}


#: Weekly load on the parity seed, as PR 1's builder wrote it (W15 to W41): its number, caption and
#: sentence, then each week's done and planned TSS.
_LOAD = ("61", "TSS", "This week so far, of 278 planned", "The last 4 whole weeks averaged 436 TSS.")
_LOAD_DONE = [383.0, 448.0, 463.0, 448.0, 383.0, 528.0] * 4 + [383.0, 61.0, None]
_LOAD_PLANNED = [None] * 25 + [278.0, 306.2]
#: Weekly hours on the same seed, chip by chip.
_HOURS = {
    "all": (("51", "min", "This week so far, of 7:15 h planned", "The last 4 whole weeks averaged 7:33 h."),
            [6.9, 7.483, 8.367, 7.883, 6.5, 9.45, 6.8, 7.35, 8.6, 7.75, 6.4, 9.65, 6.7, 7.55, 8.5, 7.617, 6.633,
             9.517, 6.6, 7.75, 8.4, 7.483, 6.867, 9.383, 6.5, 0.85, None], [None] * 25 + [7.25, 7.917]),
    "run": (("51", "min", "This week so far, of 2:05 h planned", "The last 4 whole weeks averaged 3:26 h."),
            [3.15, 3.733, 3.117, 4.133, 2.75, 4.2, 3.05, 3.6, 3.35, 4.0, 2.65, 4.4, 2.95, 3.8, 3.25, 3.867, 2.883,
             4.267, 2.85, 4.0, 3.15, 3.733, 3.117, 4.133, 2.75, 0.85, None], [None] * 25 + [2.083, 0.75]),
    "bike": (("3:00", "h", "Done last week", "The last 4 whole weeks averaged 3:22 h."),
             [3.0, 3.0, 4.5] * 8 + [3.0, 0.0, None], [None] * 25 + [5.167, 7.167]),
    "swim": (("45", "min", "Done last week", "The last 4 whole weeks averaged 45 min."),
             [0.75] * 25 + [0.0, None], [None] * 25 + [0.0, 0.0]),
}


def _window(card, snap) -> tuple[list, list]:
    """The option's weeks from where its default range starts: what the card shows when it opens."""
    view = snap.views["load.weekly"]
    start = next(r.start for r in view.ranges if r.key == view.default_range)
    bars = [w for w in card.plot.bars() if w.start >= start]
    return [w.done for w in bars], [w.planned for w in bars]


def test_weekly_volume_opens_on_weekly_loads_tss_for_all(seed_coach_db):
    """Parity (WP24): the merged card opens on what Weekly load showed, word for word and week for week."""
    seed_parity(seed_coach_db)
    snap = snapshot()
    card = _tss(snap)
    assert snap.views["load.weekly"].options[0] is card and snap.views["load.weekly"].default_range == "6m"
    assert (card.value, card.unit, card.caption, card.takeaway) == _LOAD
    assert card.plot.start == dt.date(2026, 4, 6) and card.plot.unit == "TSS"
    assert _window(card, snap) == (_LOAD_DONE, _LOAD_PLANNED)


@pytest.mark.parametrize("sport", list(_HOURS))
def test_weekly_volumes_hours_are_weekly_hours(seed_coach_db, sport):
    """The same parity for Weekly hours, chip by chip: Hours with a sport is what that chip showed."""
    seed_parity(seed_coach_db)
    snap = snapshot()
    card = option(snap, "load.weekly", f"hours.{sport}")
    words, done, planned = _HOURS[sport]
    assert (card.value, card.unit, card.caption, card.takeaway) == words
    assert _window(card, snap) == (done, planned)


def test_a_sports_tss_and_distance_are_its_own(seed_coach_db):
    """TSS by sport sums that sport's load and expected load; a distance has no planned bars."""
    seed_parity(seed_coach_db)
    snap = snapshot()
    ride = _weeks(option(snap, "load.weekly", "tss.bike"))
    assert ride["2026-W39"].done == 160.0 and ride["2026-W38"].done == 240.0
    assert ride["2026-W41"].planned is not None and ride["2026-W41"].done is None
    swim = option(snap, "load.weekly", "km.swim")
    assert (swim.value, swim.unit, swim.caption) == ("2.1", "km", "Done last week")
    assert swim.takeaway == "The last 4 whole weeks averaged 2.1 km."
    assert all(w.planned is None for w in swim.plot.bars())
    run = option(snap, "load.weekly", "km.run")
    assert (run.value, run.unit) == ("9.5", "km")
    assert {o.key for o in snap.views["load.weekly"].options if o.chips["measure"] == "km"} == {
        "km.run", "km.bike", "km.swim"}


def test_weekly_volume_runs_26_weeks_back_through_the_last_drafted_week(season):
    card = _tss(season)
    plot = card.plot
    assert plot.kind == "week_bars" and plot.unit == "TSS" and plot.today == TODAY
    weeks = list(_weeks(card).items())
    assert weeks[0][0] == "2026-W15" and weeks[0][1].start == dt.date(2026, 4, 6)
    assert weeks[-1][0] == "2026-W41"
    assert [w.state for _iso, w in weeks[-3:]] == ["past", "current", "drafted"]


def test_weekly_volume_outlines_the_whole_expected_week_and_leaves_the_past_solid(season):
    by_iso = _weeks(_tss(season))
    assert all(w.planned is None for w in by_iso.values() if w.state == "past")
    # The current week's outline is all of it, the Monday already done included.
    assert by_iso["2026-W40"].done == 60.0
    assert by_iso["2026-W40"].planned == pytest.approx(_planned_load("2026-W40"), abs=0.05)
    assert by_iso["2026-W41"].done is None
    assert by_iso["2026-W41"].planned == pytest.approx(_planned_load("2026-W41"), abs=0.05)


def test_weekly_volume_leads_with_this_week_once_it_has_done_load(season):
    card = _tss(season)
    planned = _planned_load("2026-W40")
    assert (card.value, card.unit) == ("60", "TSS")
    assert card.caption == f"This week so far, of {planned:.0f} planned"
    # W36 to W39: 4, 3, 4 and 3 runs at 60 TSS.
    assert card.takeaway == "The last 4 whole weeks averaged 210 TSS."


def test_on_a_monday_with_nothing_done_the_card_speaks_of_the_last_whole_week(seed_coach_db):
    seed_coach_db(weeks={"2026-W40": W40})
    _seed_runs(range(2, 60, 7))  # the Sundays
    with time_machine.travel(dt.datetime(2026, 9, 28, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen")), tick=False):
        card = _tss(snapshot(as_of=MONDAY))
    assert (card.value, card.caption) == ("60", "Done last week")


def test_the_frame_stops_at_the_first_undrafted_hole(seed_coach_db):
    seed_coach_db(weeks={
        "2026-W40": W40, "2026-W42": week("2026-W42", run_session("s_load000005", "tue", "Run", 40.0)),
    })
    _seed_runs(range(1, 30, 2))
    assert list(_weeks(_tss(snapshot())))[-1] == "2026-W40"


def test_commitments_are_part_of_the_expected_load_and_no_split_is_served(seed_coach_db):
    seed_coach_db(weeks={"2026-W41": W41})
    with open_session() as s:
        put_commitment(s, StandingCommitment.model_validate(COMMUTE))
    _seed_runs(range(1, 30, 2))
    card = _tss(snapshot())
    drafted = _weeks(card)["2026-W41"]
    assert drafted.planned == pytest.approx(_planned_load("2026-W41") + 10 * 19.0, abs=0.05)
    # The wire holds the week's columns alone: no origin split, no block, no unload. No session either:
    # a weekly volume bar opens its week.
    assert set(card.plot.model_dump()) == {"kind", "unit", "today", "start", "current", "done", "planned", "sessions"}
    assert card.plot.sessions is None


def test_with_nothing_at_all_the_card_says_so_in_the_plots_place():
    card = option(snapshot(), "load.weekly")
    assert card.plot is None and card.value is None
    assert card.takeaway == "No training recorded in the last 26 weeks."


def test_a_drafted_plan_with_no_history_shows_its_outline(seed_coach_db):
    seed_coach_db(weeks={"2026-W40": W40, "2026-W41": W41})
    card = _tss(snapshot())
    assert card.value is None and card.plot is not None
    total = _planned_load("2026-W40") + _planned_load("2026-W41")
    assert card.takeaway == f"Nothing done yet, {total:.0f} TSS planned."


def test_four_quiet_weeks_are_said_and_the_last_week_is_still_the_number():
    _seed_runs(range(70, 90, 2))
    card = _tss(snapshot())
    assert (card.value, card.unit, card.caption) == ("0", "TSS", "Done last week")
    assert card.takeaway == "Nothing done in the last 4 whole weeks."


def test_the_planned_load_is_priced_on_the_forecasts_one_anchor_snapshot(seed_coach_db):
    """The outline prices a session as every forecast reader does (session stimulus W3c), on
    ``zones_view.resolver_inputs``: an HR-anchored run of an athlete whose threshold pace is
    stale-admitted only forecasts on pace, as the transform will score it, not on the HR
    model the planning profile alone would choose."""
    hr_run = run_session("s_load000006", "thu", "Steady run", 40.0).replace(
        "            time_minutes: 40.0\n",
        "            time_minutes: 40.0\n          targets: {intensity: {percent: 85, of: lthr_run}}\n",
    )
    seed_coach_db(weeks={"2026-W40": week("2026-W40", hr_run)})
    _seed_runs(range(1, 60, 2))
    with open_session() as s:
        add_candidate(s, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s",
                      TODAY - dt.timedelta(days=130))  # stale-admitted only
        add_candidate(s, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 170.0, "bpm", TODAY - dt.timedelta(days=10))
    with open_session() as s:
        (planned,) = [p for w in load_all_weeks(s) for p in w.sessions if p.id == "s_load000006"]
        priced = estimate_session_tss(planned, *resolver_inputs(s, as_of=TODAY)).tss
        planning = {k: v for k, v in build_threshold_dict(s, as_of=TODAY).items() if v is not None}
        planning_only = estimate_session_tss(planned, planning, {}).tss
    assert round(priced, 1) != round(planning_only, 1)
    assert _weeks(_tss(snapshot()))["2026-W40"].planned == round(priced, 1)


# ── load.trajectory ──────────────────────────────────────────────────────────


def test_the_trajectory_is_daily_on_both_sides_of_today_and_stops_at_the_last_drafted_sunday(season):
    """It opens on its twelve weeks; the 200 days of runs reach six months back, so its history does."""
    view = season.views["load.trajectory"]
    plot = view.options[0].plot
    assert plot.kind == "load_trajectory"
    assert [(r.key, r.start) for r in view.ranges] == [
        ("3m", TODAY - dt.timedelta(days=83)), ("6m", TODAY - dt.timedelta(weeks=26) + dt.timedelta(days=1))]
    assert view.default_range == "3m"
    assert [p.date for p in load_days(plot.past)] == [plot.start + dt.timedelta(days=i) for i in range(26 * 7)]
    assert [p.date for p in load_days(plot.ahead)] == [TODAY + dt.timedelta(days=i) for i in range(13)]
    assert (plot.start, plot.end, plot.today) == (view.ranges[-1].start, dt.date(2026, 10, 11), TODAY)
    assert load_days(plot.ahead)[0].ctl == pytest.approx(load_days(plot.past)[-1].ctl, abs=0.1)
    assert all(p.tsb is not None for p in load_days(plot.ahead))  # one TSB bar per day in the planned part


def test_the_trajectory_carries_no_blocks_target_or_races():
    assert {"blocks", "target", "races"}.isdisjoint(LoadTrajectoryPlot.model_fields)


def test_the_trajectory_keeps_what_the_figures_are(season):
    view = season.views["load.trajectory"]
    assert view.note.startswith("CTL, ATL and TSB describe training, not fitness. ")
    assert "not tested thresholds" in view.note
    assert "not a measure of fitness" in view.options[0].plot.labels["ctl"]


def test_only_the_history_carries_a_tsb_band_and_the_plot_names_every_band(season):
    """Each past day's TSB band rides beside its value; a drafted day carries none (E-S195: a band is
    drawn on what was done, never as a flag on the plan)."""
    plot = season.views["load.trajectory"].options[0].plot
    assert plot.past.band == [tsb_band(v) for v in plot.past.tsb]
    assert any(plot.past.band)
    assert plot.ahead.band == []
    assert [b.key for b in plot.bands] == ["far_below", "below", "near", "above", "far_above"]
    assert set(plot.past.band) - {None} <= {b.key for b in plot.bands}


def test_the_trajectory_card_reads_todays_ctl_and_says_where_the_drafted_weeks_end(season):
    card = option(season, "load.trajectory")
    plot = card.plot
    assert (card.value, card.unit) == (f"{load_days(plot.past)[-1].ctl:.0f}", "CTL")
    assert card.caption == "Chronic training load today"
    assert card.takeaway.endswith(f"the plan takes it to {load_days(plot.ahead)[-1].ctl:.0f} by Sun 11 Oct.")
    assert card.takeaway.startswith("CTL ") and " over the last 4 weeks; " in card.takeaway


@pytest.mark.parametrize(("per_week", "said"), [
    (-2.34, "CTL fell 2.3 a week"), (0.44, "CTL rose 0.4 a week"), (0.04, "CTL held"), (-0.04, "CTL held"),
])
def test_the_trajectory_says_which_way_ctl_moved(per_week, said):
    assert _ctl_moved(per_week) == said


def test_a_trajectory_too_young_to_look_back_opens_on_the_plan(seed_coach_db):
    seed_coach_db(weeks={"2026-W40": W40})
    _seed_runs(range(1, 10, 2))
    card = option(snapshot(), "load.trajectory")
    assert card.takeaway == f"The plan takes it to {load_days(card.plot.ahead)[-1].ctl:.0f} by Sun 4 Oct."


def test_with_nothing_drafted_the_axis_ends_today(seed_coach_db):
    seed_coach_db(weeks={})
    _seed_runs(range(1, 60, 2))
    plot = option(snapshot(), "load.trajectory").plot
    assert load_days(plot.ahead) == [] and plot.end == TODAY


def test_a_hole_in_the_drafted_weeks_ends_every_card_there(seed_coach_db):
    """W41 is not drafted, so W42 is past every card's horizon: one horizon, and no load-free week."""
    seed_coach_db(weeks={
        "2026-W40": W40, "2026-W42": week("2026-W42", run_session("s_load000009", "tue", "Run", 45.0)),
    })
    _seed_runs(range(1, 60, 2))
    snap = snapshot()
    assert list(_weeks(_tss(snap)))[-1] == "2026-W40"
    assert option(snap, "load.trajectory").plot.end == dt.date(2026, 10, 4)
    year = option(snap, "vol.year_over_year", "hours.run").plot
    drafted_slots = [slot for slot, hours in enumerate(year.drafted) if hours is not None]
    assert drafted_slots[-1] <= year.slot_today + 1  # it stops at Sunday's slot, short of W42


def test_a_trajectory_with_no_history_says_so():
    card = option(snapshot(), "load.trajectory")
    assert card.plot is None and card.takeaway == "No load history yet."


def test_the_trajectorys_week_ends_are_the_forecast_tools(seed_coach_db):
    """One source per question: the card's planned part and ``training_forecast``'s weeks are
    the same arithmetic, commitments and all. The tool's last week ends on the last planned
    session (Saturday here), the card's runs on to its Sunday."""
    seed_coach_db(weeks={"2026-W40": W40, "2026-W41": W41})
    with open_session() as s:
        put_commitment(s, StandingCommitment.model_validate(COMMUTE))
    _seed_runs(range(1, 200, 2))
    by_day = {p.date: p for p in load_days(option(snapshot(), "load.trajectory").plot.ahead)}
    with open_session() as s:
        tool = build_forecast(s, anchor_date=TODAY)
    ends = {"2026-W40": dt.date(2026, 10, 4), "2026-W41": dt.date(2026, 10, 10)}
    assert {w.iso_week for w in tool.weeks} == set(ends)
    for row in tool.weeks:
        point = by_day[ends[row.iso_week]]
        assert (point.ctl, point.atl, point.tsb) == (row.end_ctl, row.end_atl, row.end_tsb), row.iso_week


TEMPO = "s_load000009"
W40_TUESDAY = week(
    "2026-W40", run_session("s_load000001", "mon", "Easy run", 45.0),
    run_session(TEMPO, "tue", "Tempo run", 60.0, "tempo"),
    run_session("s_load000002", "sun", "Long run", 80.0, "long"),
)


@pytest.mark.parametrize("done", [False, True], ids=["due", "done"])
def test_the_trajectory_projects_todays_session_as_the_forecast_tool_does(seed_coach_db, done):
    """A session planned today and not yet done is in neither the seed nor the days after it
    unless it is projected on today (BH-27); done, it is in the seed and counted once."""
    seed_coach_db(weeks={"2026-W40": W40_TUESDAY, "2026-W41": W41})
    _seed_runs(range(1, 200, 2))
    if done:
        with open_session() as s:
            add_activity(s, TODAY, hour=8, minutes=60, km=12.0, load=75.0, key="tempo-today")
    plot = option(snapshot(), "load.trajectory").plot
    by_day = {p.date: p for p in load_days(plot.ahead)}
    with open_session() as s:
        tool = build_forecast(s, anchor_date=TODAY)
    (row,) = [w for w in tool.weeks if w.iso_week == "2026-W40"]
    assert (by_day[dt.date(2026, 10, 4)].ctl, by_day[dt.date(2026, 10, 4)].atl) == (row.end_ctl, row.end_atl)
    assert any("Tempo run" in n and TODAY.isoformat() in n for n in tool.notes) is not done
    # The planned part opens on today's own state: with the session due, its load is in it.
    assert load_days(plot.ahead)[0].date == TODAY
    assert (load_days(plot.ahead)[0].atl > load_days(plot.past)[-1].atl) is not done


def test_read_on_a_sunday_with_the_long_run_due_the_planned_part_is_today(seed_coach_db):
    """The week ends today, on the due session, as the tool's does."""
    sunday = dt.date(2026, 10, 4)
    with time_machine.travel(dt.datetime(2026, 10, 4, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen")), tick=False):
        seed_coach_db(weeks={"2026-W40": W40})
        _seed_runs(range(6, 200, 2))
        plot = option(snapshot(as_of=sunday), "load.trajectory").plot
        with open_session() as s:
            tool = build_forecast(s, anchor_date=sunday)
    assert [p.date for p in load_days(plot.ahead)] == [sunday]
    (row,) = tool.weeks
    assert load_days(plot.ahead)[0].ctl == row.end_ctl


# ── plan.completion ──────────────────────────────────────────────────────────


def _completion_weeks() -> dict[str, str]:
    return {
        "2026-W39": week("2026-W39", run_session("s_comp000001", "tue", "Run A", 50.0),
                         run_session("s_comp000002", "thu", "Run B", 50.0)),
        "2026-W40": week("2026-W40", run_session("s_comp000003", "mon", "Run C", 50.0),
                         run_session("s_comp000004", "tue", "Run D", 50.0),
                         run_session("s_comp000005", "sun", "Run E", 50.0)),
    }


def test_plan_completion_counts_twelve_weeks_with_planned_on_every_one(seed_coach_db):
    seed_coach_db(weeks=_completion_weeks())
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), minutes=50)  # Run A, done; Run B, missed
        add_activity(s, MONDAY, minutes=50)  # Run C, done; Run D is today, Run E is Sunday
    card = option(snapshot(), "plan.completion")
    plot = card.plot
    assert plot.kind == "week_bars" and plot.unit == "sessions"
    weeks = plot.bars()
    assert [iso_week_of(w.start) for w in weeks] == [f"2026-W{n}" for n in range(29, 41)]
    assert {w.state for w in weeks[:-1]} == {"past"} and weeks[-1].state == "current"
    assert all(w.planned is not None for w in weeks)
    by_iso = {iso_week_of(w.start): (w.done, w.planned) for w in weeks}
    assert by_iso["2026-W38"] == (0.0, 0.0)
    assert by_iso["2026-W39"] == (1.0, 2.0)
    assert by_iso["2026-W40"] == (1.0, 3.0)  # today's and Sunday's sessions are in the outline only
    # Done of due: the rule `_adherence` always had. Today's open session is not yet a miss.
    assert (card.value, card.unit) == ("67", "%")
    assert card.caption == "of the sessions due, last 12 weeks"
    assert card.takeaway == "2 of 3 done."


def test_key_sessions_are_named_when_there_are_any(seed_coach_db):
    seed_coach_db(weeks={
        "2026-W39": week("2026-W39", ride_session("s_comp000006", "sat", "FTP Test", 57.0, "test",
                                                  protocol="ftp_20min")),
    })
    takeaway = option(snapshot(), "plan.completion").takeaway
    assert takeaway == "0 of 1 done, key sessions 0 of 1."


def test_the_completion_sentence_speaks_for_its_twelve_weeks_alone(seed_coach_db):
    """Its four-week clause went with the Plan tile that opened this card (WP24): with a done
    session more than 28 days back, the last four weeks would differ from the twelve, and the
    sentence still says only the twelve."""
    seed_coach_db(weeks={
        "2026-W33": week("2026-W33", run_session("s_comp000008", "tue", "Run F", 50.0)),
        **_completion_weeks(),
    })
    with open_session() as s:
        add_activity(s, dt.date(2026, 8, 11), minutes=50)  # Run F, done, more than 28 days back
        add_activity(s, dt.date(2026, 9, 22), minutes=50)  # Run A, done; Run B, missed
        add_activity(s, MONDAY, minutes=50)  # Run C, done
    card = option(snapshot(), "plan.completion")
    assert (card.value, card.unit) == ("75", "%")
    assert card.takeaway == "3 of 4 done."


def test_a_plan_whose_sessions_are_all_ahead_has_no_number_yet(seed_coach_db):
    seed_coach_db(weeks={"2026-W40": week("2026-W40", run_session("s_comp000007", "sun", "Run", 50.0))})
    card = option(snapshot(), "plan.completion")
    assert card.value is None and card.plot is not None
    assert card.takeaway == "1 session planned this week, none due yet."


def test_no_plan_at_all_points_at_the_plan():
    card = option(snapshot(), "plan.completion")
    assert card.plot is None and card.takeaway == no_plan("plan completion")


# ── load.ctl_year_over_year: CTL year over year ──────────────────────────────


def _ctl(day: dt.date) -> float | None:
    """The curve's CTL on ``day``, as the CTL, ATL, TSB card and ``training_load`` read it."""
    with open_session() as s:
        curve = compute_load_curve(load_activities(s, TODAY), TODAY, lookback_days=curve_days(TODAY))
    point = next(p for p in curve if p.date == day)
    return None if point.ctl is None else round(point.ctl, 1)


@pytest.fixture
def ctl_years(seed_coach_db):
    """Runs every other day this half year, a September block last year and one in June 2021, the card's
    first year; W40 and W41 drafted."""
    seed_coach_db(weeks={"2026-W40": W40, "2026-W41": W41})
    _seed_runs(range(1, 200, 2))
    with open_session() as s:
        for day in range(1, 30):
            add_activity(s, dt.date(2025, 9, day), load=90.0)
        add_activity(s, dt.date(2021, 6, 1), load=100.0)
    return snapshot()


def test_ctl_year_over_year_draws_each_years_ctl_on_its_slots_last_day(ctl_years):
    card = option(ctl_years, "load.ctl_year_over_year")
    plot = card.plot
    assert (plot.kind, plot.unit, plot.today, plot.slot_today) == ("year_over_year", "CTL", TODAY, slot_of(TODAY))
    # 2021's run starts the history: nothing before it, and every year since is drawn.
    assert [(y.year, y.current) for y in plot.years] == [(y, y == 2026) for y in range(2021, 2027)]
    first = plot.years[0].values
    assert first[slot_of(dt.date(2021, 5, 31))] is None and first[-1] == _ctl(dt.date(2021, 12, 31))
    last_year = plot.years[-2].values
    # 10-16 September, read on its last day.
    assert last_year[slot_of(dt.date(2025, 9, 10))] == _ctl(dt.date(2025, 9, 16))
    # This year stops on today's CTL, the card's number.
    this_year = plot.years[-1].values
    assert this_year[plot.slot_today] == _ctl(TODAY) and f"{this_year[plot.slot_today]:.0f}" == card.value
    assert all(v is None for v in this_year[plot.slot_today + 1:])
    assert (card.unit, card.caption) == ("CTL", "Chronic training load today")
    assert ctl_years.views["load.ctl_year_over_year"].note == CTL_NOTE


def test_ctl_year_over_year_continues_on_the_forecasts_ctl(ctl_years):
    """From today's CTL to the last drafted Sunday (Sun 11 Oct), each slot's last day read off the
    forecast's own day loop, the one the CTL, ATL, TSB card draws."""
    plot = option(ctl_years, "load.ctl_year_over_year").plot
    ahead = {p.date: round(p.ctl, 1) for p in load_days(option(ctl_years, "load.trajectory").plot.ahead)}
    drafted = {slot: v for slot, v in enumerate(plot.drafted) if v is not None}
    assert drafted == {
        plot.slot_today: plot.years[-1].values[plot.slot_today],
        plot.slot_today + 1: ahead[dt.date(2026, 10, 7)],  # 1-7 October
        plot.slot_today + 2: ahead[dt.date(2026, 10, 11)],  # the last drafted day, inside 8-14 October
    }


def test_ctl_year_over_year_compares_today_with_this_date_last_year(ctl_years):
    now, then = _ctl(TODAY), _ctl(dt.date(2025, 9, 29))
    change = round(now) - round(then)
    assert change < 0  # the made-up September block last year rode higher
    takeaway = option(ctl_years, "load.ctl_year_over_year").takeaway
    assert takeaway == f"{-change} below the {then:.0f} on this date in 2025."


@pytest.mark.parametrize(("load_then", "starts"), [(60.0, "Level with the "), (20.0, " above the ")])
def test_ctl_year_over_year_says_level_and_above(seed_coach_db, load_then, starts):
    """The same runs a year apart read level; lighter ones then read above."""
    seed_coach_db(weeks={})
    with open_session() as s:
        for back in range(1, 120, 2):
            add_activity(s, TODAY - dt.timedelta(days=back), load=60.0)
            add_activity(s, TODAY - dt.timedelta(days=back + 365), load=load_then)
    takeaway = option(snapshot(), "load.ctl_year_over_year").takeaway
    assert starts in takeaway or takeaway.startswith(starts), takeaway
    assert takeaway.endswith(" on this date in 2025.")


def test_ctl_year_over_year_with_no_history_last_year_says_so(seed_coach_db):
    seed_coach_db(weeks={})
    _seed_runs(range(1, 60, 2))
    card = option(snapshot(), "load.ctl_year_over_year")
    assert [y.year for y in card.plot.years] == [2026] and card.plot.drafted == []
    assert card.takeaway == "No CTL on this date in 2025."


def test_ctl_year_over_year_with_no_history_says_so():
    card = option(snapshot(), "load.ctl_year_over_year")
    assert card.plot is None and card.takeaway == "No load history yet."
