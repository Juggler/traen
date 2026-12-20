"""Weekly volume's hours, long sessions, intensity per week, consistency and year over year.

Read on Tue 2026-09-29. Each card's chips swap the one plot, and a chip with no data at all is
left out; a combination with no option is left out of the options, and the screen draws its chip
disabled. Weekly volume's TSS and its parity with Weekly load are ``test_stats_load``'s.
"""
from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.dashboard_plots import intensity_weeks
from tests.traen.pages.dashboard.stats_seed import (
    CLOCK,
    COMMUTE,
    CPH,
    MONDAY,
    TODAY,
    add_activity,
    keys,
    option,
    ride_session,
    run_session,
    snapshot,
    week,
)
from tests.traen.plan_items.seed import seed_item
from traen.coach.commitments import put_commitment
from traen.db.session import open_session
from traen.enums import SportType
from traen.pages import dashboard
from traen.pages.dashboard._text import no_data
from traen.plan.commitments import StandingCommitment
from traen.plan.dates import iso_week_of


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(CLOCK, tick=False):
        yield


def _bars(card) -> dict[str, tuple[float | None, float | None]]:
    return {iso_week_of(w.start): (w.done, w.planned) for w in card.plot.bars()}


def _weeks(card) -> dict:
    rows = card.plot.bars() if card.plot.kind == "week_bars" else intensity_weeks(card.plot)
    return {iso_week_of(w.start): w for w in rows}


def _row(snap, view: str, row: str) -> list[tuple[str, str]]:
    (found,) = [r for r in snap.views[view].rows if r.key == row]
    return [(chip.key, chip.label) for chip in found.chips]


# ── load.weekly: hours ───────────────────────────────────────────────────────


@pytest.fixture
def hours(seed_coach_db):
    seed_coach_db(weeks={
        "2026-W40": week("2026-W40", run_session("s_vol0000001", "sun", "Long run", 90.0, "long")),
        "2026-W41": week("2026-W41", run_session("s_vol0000002", "tue", "Run", 45.0),
                         ride_session("s_vol0000003", "sat", "Ride", 120.0)),
    })
    with open_session() as s:
        put_commitment(s, StandingCommitment.model_validate(COMMUTE))
        last_week = dt.date(2026, 9, 21)
        add_activity(s, last_week, sport=SportType.RUN, minutes=60)
        add_activity(s, last_week + dt.timedelta(days=1), sport=SportType.BIKE, minutes=120)
        add_activity(s, last_week + dt.timedelta(days=2), sport=SportType.SWIM, minutes=45)
        add_activity(s, last_week + dt.timedelta(days=3), sport=SportType.OTHER, minutes=15)
        add_activity(s, MONDAY, sport=SportType.RUN, minutes=30)
    return snapshot()


def test_weekly_volume_has_a_sport_chip_per_sport_with_data_and_a_measure_row(hours):
    assert _row(hours, "load.weekly", "sport") == [("all", "All"), ("run", "Run"), ("bike", "Bike"),
                                                    ("swim", "Swim")]  # no strength at all
    assert _row(hours, "load.weekly", "measure") == [("tss", "TSS"), ("hours", "Hours"), ("km", "Km")]
    assert [k for k in keys(hours, "load.weekly") if k.startswith("hours.")] == [
        "hours.all", "hours.run", "hours.bike", "hours.swim"]
    assert option(hours, "load.weekly", "hours.all").plot.unit == "h"


def test_all_pools_every_sport_and_each_chip_counts_its_own(hours):
    assert _bars(option(hours, "load.weekly", "hours.all"))["2026-W39"][0] == 4.0  # the 15-minute "other" too
    assert _bars(option(hours, "load.weekly", "hours.run"))["2026-W39"][0] == 1.0
    assert _bars(option(hours, "load.weekly", "hours.bike"))["2026-W39"][0] == 2.0
    assert _bars(option(hours, "load.weekly", "hours.swim"))["2026-W39"][0] == 0.75


def test_planned_hours_are_the_drafted_sessions_plus_commitments_for_all_and_their_sport(hours):
    commute = 10 * 31.0 / 60  # two legs a weekday
    run_w41 = _bars(option(hours, "load.weekly", "hours.run"))["2026-W41"]
    bike_w41 = _bars(option(hours, "load.weekly", "hours.bike"))["2026-W41"]
    all_w41 = _bars(option(hours, "load.weekly", "hours.all"))["2026-W41"]
    assert run_w41 == (None, 0.75)
    assert bike_w41[1] == pytest.approx(2.0 + commute, abs=0.001)
    assert all_w41[1] == pytest.approx(0.75 + 2.0 + commute, abs=0.001)
    # The current week's outline is all of it; the past stays solid.
    assert _bars(option(hours, "load.weekly", "hours.run"))["2026-W40"] == (0.5, 1.5)
    assert _bars(option(hours, "load.weekly", "hours.swim"))["2026-W39"][1] is None
    # A sport with nothing drafted in a drafted week expects nothing.
    assert _bars(option(hours, "load.weekly", "hours.swim"))["2026-W41"] == (None, 0.0)


def test_the_number_is_hours_and_minutes_and_follows_the_chip(hours):
    run = option(hours, "load.weekly", "hours.run")
    assert (run.value, run.unit) == ("30", "min")  # under an hour, in minutes
    assert run.caption == "This week so far, of 1:30 h planned"
    bike = option(hours, "load.weekly", "hours.bike")
    assert (bike.value, bike.unit, bike.caption) == ("2:00", "h", "Done last week")
    assert bike.takeaway == "The last 4 whole weeks averaged 30 min."


def test_a_distance_has_no_planned_bars_and_none_for_all_or_strength(hours):
    ride = option(hours, "load.weekly", "km.bike")
    assert ride.plot.unit == "km" and all(w.planned is None for w in ride.plot.bars())
    assert _bars(ride)["2026-W41"] == (None, None)  # the drafted ride's week holds no distance
    assert {o.chips["sport"] for o in hours.views["load.weekly"].options if o.chips["measure"] == "km"} == {
        "run", "bike", "swim"}


def test_a_sport_that_records_no_distance_has_no_km_option(seed_coach_db):
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), sport=SportType.RUN, minutes=60, km=None)
        add_activity(s, dt.date(2026, 9, 23), sport=SportType.BIKE, minutes=60, km=25.0)
    snap = snapshot()
    km = [o.key for o in snap.views["load.weekly"].options if o.chips["measure"] == "km"]
    assert km == ["km.bike"]  # a run with no distance offers none: Km with Run is disabled


# ── vol.longest ──────────────────────────────────────────────────────────────


@pytest.fixture
def long_sessions(seed_coach_db):
    seed_coach_db(weeks={
        "2026-W40": week("2026-W40", run_session("s_lng0000001", "wed", "Run", 40.0),
                         run_session("s_lng0000002", "sun", "Long run", 95.0, "long")),
        "2026-W41": week("2026-W41", ride_session("s_lng0000003", "sat", "Long ride", 150.0)),
    })
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 15), sport=SportType.RUN, minutes=130)
        add_activity(s, dt.date(2026, 9, 22), sport=SportType.RUN, minutes=70)
        add_activity(s, dt.date(2026, 9, 24), sport=SportType.RUN, minutes=45)
        add_activity(s, dt.date(2026, 9, 26), sport=SportType.BIKE, minutes=205)
    return snapshot()


def test_long_sessions_are_the_weeks_longest_against_the_longest_drafted(long_sessions):
    assert keys(long_sessions, "vol.longest") == ["time.run", "time.bike", "km.run", "km.bike"]
    run = option(long_sessions, "vol.longest", "time.run")
    assert run.plot.unit == "min"
    bars = _bars(run)
    assert bars["2026-W39"] == (70.0, None)  # past: solid only
    assert bars["2026-W38"] == (130.0, None)
    assert bars["2026-W37"] == (0.0, None)
    assert bars["2026-W40"] == (0.0, 95.0)  # the longest of the two drafted runs
    assert bars["2026-W41"] == (None, None)  # no run drafted that week
    assert _bars(option(long_sessions, "vol.longest", "time.bike"))["2026-W41"] == (None, 150.0)


def test_the_long_session_card_leads_with_the_last_week_that_had_one(long_sessions):
    run = option(long_sessions, "vol.longest", "time.run")
    assert (run.value, run.unit, run.caption) == ("1:10", "h", "Longest last week")
    assert run.takeaway == "The longest in the last 6 months was 2:10 h, in W38."


def test_a_long_session_older_than_last_week_is_named_by_its_week():
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 15), minutes=70)
    assert option(snapshot(), "vol.longest", "time.run").caption == "Longest in W38"


@pytest.mark.parametrize(("minutes", "shown"), [(45, ("45", "min")), (60, ("1:00", "h")), (120, ("2:00", "h"))])
def test_the_long_session_number_is_minutes_under_an_hour_and_h_mm_from_one(minutes, shown):
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), minutes=minutes)
    run = option(snapshot(), "vol.longest", "time.run")
    assert (run.value, run.unit) == shown
    assert run.plot.unit == "min"  # the plot stays in minutes


def test_this_weeks_long_session_leads_once_it_has_one(seed_coach_db):
    seed_coach_db(weeks={"2026-W40": week("2026-W40", run_session("s_lng0000004", "sun", "Long run", 95.0, "long"))})
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), minutes=120)
        add_activity(s, MONDAY, minutes=40)
    run = option(snapshot(), "vol.longest", "time.run")
    assert (run.value, run.unit) == ("40", "min")
    assert run.caption == "This week so far, of 1:35 h planned"
    assert run.takeaway == "The longest in the last 6 months was 2:00 h, in W39."


def test_a_drafted_long_session_with_no_history_shows_its_outline(seed_coach_db):
    seed_coach_db(weeks={"2026-W40": week("2026-W40", run_session("s_lng0000005", "sun", "Long run", 95.0, "long"))})
    run = option(snapshot(), "vol.longest", "time.run")
    assert run.value is None and run.plot is not None
    assert run.takeaway == "Nothing done yet, the longest planned is 1:35 h."


def _opens(card) -> dict[str, tuple[str, str] | None]:
    """Each week's bar, by ISO week: what a tap on it opens (a session or an activity), or None."""
    def what(o):
        return None if o is None else ("session", o.session_id) if o.session_id else ("activity", o.activity_key)
    return {iso_week_of(w.start): what(o) for w, o in zip(card.plot.bars(), card.plot.sessions, strict=True)}


def test_a_long_session_bar_opens_the_session_it_stands_for(seed_coach_db):
    seed_coach_db(weeks={
        "2026-W40": week("2026-W40", run_session("s_lng0000006", "wed", "Run", 40.0),
                         run_session("s_lng0000007", "sun", "Long run", 95.0, "long")),
        "2026-W41": week("2026-W41", run_session("s_lng0000008", "sat", "Long run", 100.0, "long")),
    })
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), minutes=70, km=12.0, key="k-long")
        add_activity(s, dt.date(2026, 9, 24), minutes=45, km=14.0, key="k-far")
        add_activity(s, MONDAY, sport=SportType.BIKE, minutes=60, key="k-ride")
    snap = snapshot()
    run = _opens(option(snap, "vol.longest", "time.run"))
    assert run["2026-W39"] == ("activity", "k-long")  # a past week: its longest done
    assert run["2026-W40"] == ("session", "s_lng0000007")  # this week: its longest planned, still ahead
    assert run["2026-W41"] == ("session", "s_lng0000008")  # a week ahead: its longest planned
    assert run["2026-W38"] is None  # a week with no run opens nothing
    # This week with no ride drafted: the ride done so far.
    assert _opens(option(snap, "vol.longest", "time.bike"))["2026-W40"] == ("activity", "k-ride")
    km = _opens(option(snap, "vol.longest", "km.run"))
    assert km["2026-W39"] == ("activity", "k-far")  # the farthest, not the longest
    assert km["2026-W41"] is None  # a distance has nothing planned
    # Every other card's bars open their week: they name no session.
    assert option(snap, "load.weekly", "tss.all").plot.sessions is None


def test_this_weeks_long_session_bar_opens_the_run_done_once_it_is_as_long_as_the_plan(seed_coach_db):
    seed_coach_db(weeks={"2026-W40": week("2026-W40", run_session("s_lng0000009", "sun", "Long run", 95.0, "long"))})
    with open_session() as s:
        add_activity(s, MONDAY, minutes=100, key="k-done")
        add_activity(s, dt.date(2026, 9, 22), minutes=0, km=None, key="k-empty")  # no time: no bar to open
    run = _opens(option(snapshot(), "vol.longest", "time.run"))
    assert run["2026-W40"] == ("activity", "k-done")  # the done run stands above the plan's outline
    assert run["2026-W39"] is None


def test_long_sessions_with_nothing_yet_is_one_option_with_no_plot():
    card = option(snapshot(), "vol.longest")
    assert card.plot is None and card.takeaway == "No run or ride recorded in the last 26 weeks."


# ── int.weekly ───────────────────────────────────────────────────────────────


def test_intensity_is_minutes_per_week_with_the_easy_share_of_four_whole_weeks():
    with open_session() as s:
        for back in (7, 14, 21, 28, 35):  # Tuesdays of W39 to W35
            add_activity(s, TODAY - dt.timedelta(days=back), minutes=58, zone_distribution={
                "Z1": 20.0, "Z2": 25.0, "Z3": 8.0, "Z4": 5.0,
            })
        add_activity(s, MONDAY, minutes=60, zone_distribution={"Z5a": 60.0})  # this week: not a whole week
    snap = snapshot()
    assert keys(snap, "int.weekly") == ["all", "run"]  # no bike: left out
    card = option(snap, "int.weekly", "run")
    plot = card.plot
    assert plot.kind == "intensity_weeks" and plot.unit == "min"
    weeks = intensity_weeks(plot)
    assert len(weeks) == 26 and iso_week_of(weeks[-1].start) == "2026-W40" and weeks[-1].state == "current"
    by_iso = {iso_week_of(w.start): w for w in weeks}
    assert (by_iso["2026-W39"].low, by_iso["2026-W39"].moderate, by_iso["2026-W39"].high) == pytest.approx(
        (45.0, 13.0, 0.0), abs=0.1,
    )
    assert by_iso["2026-W39"].unread == 0.0 and by_iso["2026-W39"].state == "past"
    assert by_iso["2026-W40"].high == pytest.approx(60.0, abs=0.1)
    # 180 of 232 minutes easy; this week's hard hour is not in the number.
    assert (card.value, card.unit, card.caption) == ("78", "%", "Easy, the last 4 whole weeks")
    assert card.takeaway == "22% moderate and 0% hard."


def test_all_leaves_swims_out_and_says_so_only_where_it_matters():
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), minutes=60, zone_distribution={"Z2": 60.0})
        add_activity(s, dt.date(2026, 9, 23), sport=SportType.SWIM, minutes=40)
    snap = snapshot()
    all_sports = option(snap, "int.weekly", "all")
    week39 = _weeks(all_sports)["2026-W39"]
    assert (week39.low, week39.unread) == pytest.approx((60.0, 0.0), abs=0.1)
    assert all_sports.value == "100"
    assert all_sports.takeaway == "0% moderate and 0% hard, runs and rides only."
    assert option(snap, "int.weekly", "run").takeaway == "0% moderate and 0% hard."
    assert keys(snap, "int.weekly") == ["all", "run"]  # swim has no chip


def test_all_with_only_swims_lately_says_no_runs_or_rides_not_nothing():
    with open_session() as s:
        add_activity(s, TODAY - dt.timedelta(weeks=10), minutes=60, zone_distribution={"Z2": 60.0})
        add_activity(s, dt.date(2026, 9, 23), sport=SportType.SWIM, minutes=40)
    assert option(snapshot(), "int.weekly", "all").takeaway == "No runs or rides in the last 4 whole weeks."


def test_time_with_no_zone_data_is_named_never_dropped():
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), minutes=60, zone_distribution={"Z2": 60.0})
        add_activity(s, dt.date(2026, 9, 23), minutes=90)  # a run with no zones at all
        add_activity(s, dt.date(2026, 9, 24), sport=SportType.BIKE, minutes=45)
    snap = snapshot()
    run = option(snap, "int.weekly", "run")
    week39 = _weeks(run)["2026-W39"]
    assert week39.unread == pytest.approx(90.0, abs=0.1)
    assert run.takeaway == "0% moderate and 0% hard, 1:30 h with no zone data."
    # A chip whose whole time is unread still draws, says so, and has no share to lead with.
    bike = option(snap, "int.weekly", "bike")
    assert bike.value is None
    assert bike.takeaway == "No zones in the last 4 whole weeks, 45 min with no zone data."
    assert option(snap, "int.weekly", "all").takeaway == (
        "0% moderate and 0% hard, 2:15 h with no zone data, runs and rides only."
    )


def test_power_stands_in_where_it_covers_most_of_the_time_and_is_never_blended():
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 22), sport=SportType.BIKE, minutes=60,
                     zone_distribution={"Z2": 60.0}, power_zone_distribution={"Z5": 60.0})
    week39 = _weeks(option(snapshot(), "int.weekly", "bike"))["2026-W39"]
    assert (week39.low, week39.high) == pytest.approx((0.0, 60.0), abs=0.1)


def test_intensity_with_nothing_yet_is_one_option_with_no_plot():
    card = option(snapshot(), "int.weekly")
    assert card.plot is None and card.takeaway == no_data("zone")


def test_a_chip_quiet_for_four_weeks_still_draws_and_says_so():
    with open_session() as s:
        add_activity(s, TODAY - dt.timedelta(weeks=10), minutes=60, zone_distribution={"Z2": 60.0})
    card = option(snapshot(), "int.weekly", "run")
    assert card.value is None and card.plot is not None
    assert card.takeaway == "No runs in the last 4 whole weeks."


# ── cons.heatmap ─────────────────────────────────────────────────────────────


def test_the_heatmap_counts_training_days_over_a_fixed_52_weeks():
    with open_session() as s:
        for back in range(1, 91):
            add_activity(s, TODAY - dt.timedelta(days=back), load=50.0)
        add_activity(s, TODAY - dt.timedelta(days=2), load=None, hour=18)  # unscored: still a training day
    card = option(snapshot(), "cons.heatmap")
    plot = card.plot
    assert plot.kind == "heatmap" and plot.unit == "load" and len(plot.cells) == 364
    assert plot.cells[-1].date == TODAY.isoformat() and plot.cells[-1].value is None  # no training today
    assert plot.cells[-2].value == 50.0
    assert plot.vmax == 50.0
    assert (card.value, card.unit, card.caption) == ("90", "days", "with training, last 52 weeks")
    assert card.takeaway == "That is 25% of days, at a mean of 50 TSS on those days."


def test_one_training_day_agrees_with_its_noun():
    with open_session() as s:
        add_activity(s, TODAY - dt.timedelta(days=1), load=40.0)
    assert option(snapshot(), "cons.heatmap").unit == "day"


def test_a_heatmap_with_no_training_says_so_in_the_plots_place():
    card = option(snapshot(), "cons.heatmap")
    assert card.plot is None and card.takeaway == no_data("training load")


@pytest.fixture
def kinds(seed_coach_db):
    """A plan in 2026-W36 from Mon 31 Aug, none in W37, then again from Sat 19 Sep (W38) through today, Tue
    29 Sep. Ill on Fri 25 and Sat 26; Wednesday's run done on Thursday, through its link (D282)."""
    seed_coach_db(weeks={
        "2026-W36": week("2026-W36", run_session("s_con0000007", "mon", "Run", 45.0)),
        "2026-W38": week("2026-W38", run_session("s_con0000000", "sat", "Run", 45.0)),
        "2026-W39": week("2026-W39", run_session("s_con0000001", "mon", "Run", 45.0),
                         run_session("s_con0000002", "tue", "Run", 45.0),
                         run_session("s_con0000003", "wed", "Run", 45.0),
                         ride_session("s_con0000004", "thu", "Ride", 60.0),
                         run_session("s_con0000005", "fri", "Run", 45.0)),
        "2026-W40": week("2026-W40", run_session("s_con0000006", "tue", "Run", 45.0)),
    })
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 16), load=40.0)
        add_activity(s, dt.date(2026, 9, 21), load=50.0)
        add_activity(s, dt.date(2026, 9, 24), load=45.0, planned_session_id="s_con0000003")
        add_activity(s, dt.date(2026, 9, 26), load=30.0)
        seed_item(s, "i_conill000001", {
            "kind": "episode", "episode_type": "illness", "site": "nose and throat", "status": "resolved",
            "onset": "2026-09-25", "closed_on": "2026-09-26", "next_check_on": "not stated",
            "rests_on": "i_confact00001", "current_state": "not stated",
        })


def _days(snap) -> dict[str, tuple[str | None, float | None, int]]:
    return {c.date: (c.kind, c.value, c.undone) for c in option(snap, "cons.heatmap").plot.cells}


def test_each_day_of_the_heatmap_says_what_it_was(kinds):
    days = _days(snapshot())
    assert days["2026-08-30"] == (None, None, 0)  # no plan reaches its week: not planned
    assert days["2026-08-31"] == ("missed", None, 1)
    assert days["2026-09-01"] == ("rest", None, 0)
    assert days["2026-09-12"] == (None, None, 0)  # nor this one's
    assert days["2026-09-16"] == ("training", 40.0, 0)
    assert days["2026-09-18"] == (None, None, 0)  # the plan resumes the day after, its week's first session
    assert days["2026-09-19"] == ("missed", None, 1)
    assert days["2026-09-20"] == ("rest", None, 0)
    assert days["2026-09-21"] == ("training", 50.0, 0)  # its run done
    assert days["2026-09-22"] == ("missed", None, 1)
    assert days["2026-09-23"] == ("rest", None, 0)  # its run done on Thursday: nothing missed
    assert days["2026-09-24"] == ("training", 45.0, 1)  # trained, its ride left undone
    assert days["2026-09-25"] == ("ill", None, 1)  # ill wins over the run it missed
    assert days["2026-09-26"] == ("ill", 30.0, 0)  # and over the run it did
    assert days["2026-09-27"] == ("rest", None, 0)
    assert days["2026-09-28"] == ("rest", None, 0)
    assert days["2026-09-29"] == ("planned", None, 1)  # today, its run still to do
    card = option(snapshot(), "cons.heatmap")  # the count and the sentence are the training days' alone
    assert (card.value, card.takeaway) == ("4", "That is 1% of days, at a mean of 41 TSS on those days.")


def test_a_role_that_cannot_read_the_plan_store_marks_no_day_ill(kinds, monkeypatch):
    monkeypatch.setattr(dashboard, "items_readable", lambda session: False)
    days = _days(snapshot())
    assert days["2026-09-25"] == ("missed", None, 1)
    assert days["2026-09-26"] == ("training", 30.0, 0)


# ── vol.year_over_year ───────────────────────────────────────────────────────


@pytest.fixture
def years(seed_coach_db):
    seed_coach_db(weeks={
        "2026-W40": week("2026-W40", run_session("s_yoy0000001", "sun", "Long run", 80.0, "long")),
        "2026-W41": week("2026-W41", run_session("s_yoy0000002", "tue", "Run", 45.0)),
    })
    with open_session() as s:
        for back in range(1, 11):  # ten 60-minute runs this September
            add_activity(s, TODAY - dt.timedelta(days=back), minutes=60)
        add_activity(s, dt.date(2026, 9, 3), sport=SportType.STRENGTH, minutes=30)
        add_activity(s, dt.date(2026, 9, 2), sport=SportType.BIKE, minutes=120)
        add_activity(s, dt.date(2025, 9, 1), minutes=300)  # by this date last year
        add_activity(s, dt.date(2025, 10, 20), minutes=300)  # after this date last year
        add_activity(s, dt.date(2024, 5, 1), sport=SportType.SWIM, minutes=60)  # an earlier year only
    return snapshot()


def test_year_over_year_has_sport_chips_never_strength_and_measures_with_no_distance_for_all(years):
    assert [k for k, _l in _row(years, "vol.year_over_year", "sport")] == ["all", "run", "bike", "swim"]
    assert [k for k, _l in _row(years, "vol.year_over_year", "measure")] == ["hours", "km", "tss"]
    assert "km.all" not in keys(years, "vol.year_over_year")
    km = option(years, "vol.year_over_year", "km.run")
    assert (km.value, km.unit, km.plot.unit) == ("90", "km", "km") and km.plot.drafted == []
    assert km.takeaway == "900% over the 9.0 km by this date in 2025."  # one 9 km run then, ten now
    tss = option(years, "vol.year_over_year", "tss.run")
    assert (tss.value, tss.unit) == ("600", "TSS") and tss.plot.drafted  # the drafted load continues it


def test_each_chip_draws_its_own_years_and_drafted_part(years):
    plot = option(years, "vol.year_over_year", "hours.run").plot
    assert plot.kind == "year_over_year" and plot.today == TODAY
    assert [(y.year, y.current) for y in plot.years] == [(2025, False), (2026, True)]
    this_year = plot.years[-1]
    assert this_year.values[plot.slot_today] == 10.0
    assert all(v is None for v in this_year.values[plot.slot_today + 1:])
    # From today's total on: Sunday's 80 minutes and next Tuesday's 45 fall in one 7-day slot, and
    # the line stops where drafting does.
    assert [v for v in plot.drafted if v is not None] == [10.0, 12.1, 12.1]
    assert plot.drafted[plot.slot_today - 1] is None
    assert not hasattr(plot, "table")


def test_the_drafted_line_stops_at_31_december_when_the_drafted_weeks_cross_new_year(seed_coach_db):
    """W53 of 2026 ends on Sunday 3 January 2027, so the last drafted Sunday falls in next year."""
    with time_machine.travel(dt.datetime(2026, 12, 16, 12, 0, tzinfo=CPH), tick=False):
        seed_coach_db(weeks={
            "2026-W52": week("2026-W52", run_session("s_yoy0000003", "tue", "Run", 60.0)),
            "2026-W53": week("2026-W53", run_session("s_yoy0000004", "mon", "Run", 30.0),
                             run_session("s_yoy0000005", "sat", "Long run", 90.0, "long")),  # 2 January 2027
        })
        with open_session() as s:
            add_activity(s, dt.date(2026, 12, 14), minutes=60)
        snap = snapshot(as_of=dt.date(2026, 12, 16))
    plot = option(snap, "vol.year_over_year", "hours.run").plot
    assert plot.slot_today == 49
    # From today's hour on: Tuesday's hour, Monday's half, and the slot holding 31 December; the
    # session on 2 January is next year's, and the line ends with this one.
    assert {slot: hours for slot, hours in enumerate(plot.drafted) if hours is not None} == {
        49: 1.0, 50: 2.0, 51: 2.5, 52: 2.5,
    }


def test_the_number_is_this_year_and_the_sentence_last_years_by_this_date(years):
    run = option(years, "vol.year_over_year", "hours.run")
    assert (run.value, run.unit, run.caption) == ("10", "h", "so far in 2026")
    assert run.takeaway == "100% over the 5 h by this date in 2025."
    swim = option(years, "vol.year_over_year", "hours.swim")
    assert (swim.value, swim.unit) == ("0", "h")
    assert swim.takeaway == "No hours by this date in 2025."
    # All pools every sport, strength included: 10 + 0.5 + 2 hours.
    assert option(years, "vol.year_over_year", "hours.all").value == "12"


@pytest.mark.parametrize(("minutes_then", "said"), [(600, "50% under the 10 h"), (300, "Level with the 5 h")])
def test_the_year_over_year_sentence_says_under_and_level(minutes_then, said):
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 1), minutes=300)
        add_activity(s, dt.date(2025, 9, 1), minutes=minutes_then)
    assert option(snapshot(), "vol.year_over_year", "hours.run").takeaway == f"{said} by this date in 2025."


def test_year_over_year_reaches_this_year_and_the_five_before_it():
    """The owner's ask (12-20): five years back, so 2021 is drawn on 2026's card and 2020 is not."""
    with open_session() as s:
        add_activity(s, dt.date(2026, 9, 1), minutes=60)
        add_activity(s, dt.date(2021, 1, 1), minutes=120)  # the first year's first day
        add_activity(s, dt.date(2020, 12, 31), minutes=600)  # a year too far back
    plot = option(snapshot(), "vol.year_over_year", "hours.run").plot
    assert [(y.year, y.current) for y in plot.years] == [(2021, False), (2026, True)]
    assert plot.years[0].values[0] == 2.0 and plot.years[0].values[-1] == 2.0


def test_year_over_year_with_nothing_yet_is_one_option_with_no_plot():
    card = option(snapshot(), "vol.year_over_year")
    assert card.plot is None and card.takeaway == no_data("volume")
