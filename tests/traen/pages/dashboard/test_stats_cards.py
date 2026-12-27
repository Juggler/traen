"""The 23 cards the Stats page builds, as a set: one shape, one question each, few words. The 24th, Coach
cost, is added as the snapshot is served (``tests/traen/app/test_coach_cost.py``).

The titles live in the client's registry (``web/src/lib/views.js``), so they are restated here:
a takeaway never repeats its card's title (``DESIGN.md``'s chart rule 1). Every option's words are
checked at every range it speaks for, since the number and sentence of each range are written here.
"""
from __future__ import annotations

import datetime as dt
import re

import pytest
import time_machine

from tests.traen.activity_fixtures import lifted_set
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.dashboard_plots import option_at
from tests.traen.pages.dashboard.stats_card_rows import RANGES
from tests.traen.pages.dashboard.stats_card_rows import ROWS as _ROWS
from tests.traen.pages.dashboard.stats_seed import (
    CLOCK,
    COMMUTE,
    MONDAY,
    STEADY,
    TODAY,
    add_activity,
    add_wellness,
    ride_session,
    run_session,
    snapshot,
    week,
)
from tests.traen.plan_items.seed import seed_item
from traen.analytics import ai_estimates
from traen.coach.commitments import put_commitment
from traen.db.models import AnchorId, AnchorSport, PeakEffort, WellnessMetric
from traen.db.session import open_session
from traen.enums import SportType
from traen.pages.dashboard.ai_estimates import ZONES_NOTE
from traen.pages.dashboard.load import CTL_NOTE, TRAJECTORY_NOTE
from traen.plan.commitments import StandingCommitment
from traen.schemas.dashboard import DashboardSnapshot

#: id: (kind, title), in reading order.
CARDS = {
    "load.weekly": ("week_bars", "Weekly volume"),
    "load.trajectory": ("load_trajectory", "CTL, ATL, TSB"),
    "plan.completion": ("week_bars", "Plan completion"),
    "int.weekly": ("intensity_weeks", "Intensity"),
    "vol.longest": ("week_bars", "Long sessions"),
    "cons.heatmap": ("heatmap", "Consistency"),
    "perf.threshold_history": ("threshold_steps", "Thresholds"),
    "perf.best_efforts": ("best_curve", "Best efforts"),
    "perf.ai_curve": ("ai_curve", "AI curve estimates"),
    "perf.ai_zones": ("ai_zones", "AI zone estimates"),
    "perf.efficiency": ("trend", "Efficiency"),
    "perf.aerobic": ("trend", "Endurance score and VO2max"),
    "tbl.bests": ("bests", "Personal bests"),
    "tbl.strength": ("bests", "Strength"),
    "well.hrv": ("trend", "HRV"),
    "well.rhr": ("trend", "Resting heart rate"),
    "well.sleep": ("trend", "Sleep"),
    "well.weight": ("trend", "Weight"),
    "well.illness": ("illnesses", "Illness"),
    "vol.year_over_year": ("year_over_year", "Year over year"),
    "load.ctl_year_over_year": ("year_over_year", "CTL year over year"),
    "vol.year_by_year": ("year_bars", "Year by year"),
    "vol.months_by_year": ("month_grid", "Months by year"),
}

#: Two lines on a phone: about 90 characters, and the longest date or duration may tip it.
TAKEAWAY_MAX = 96

#: The range each card opens on, today's window; the cards with none have no range row.
_DEFAULT_RANGE = {card: opens_on for card, (_ranges, opens_on) in RANGES.items()}
#: The option each card opens on: Weekly volume's TSS for All is Weekly load's.
_OPENS_ON = {"load.weekly": "tss.all", "vol.longest": "time.run", "vol.year_over_year": "hours.all",
             "vol.year_by_year": "hours.all", "vol.months_by_year": "hours.all"}


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(CLOCK, tick=False):
        yield


#: ``full``'s snapshot, built on the module's first use: the tests that read it never write.
_FULL: list[DashboardSnapshot] = []


@pytest.fixture
def full(seed_coach_db) -> DashboardSnapshot:
    """An athlete with something on every card and every chip, more than a year back: each test its own
    copy of the one snapshot built."""
    if not _FULL:
        _FULL.append(_seed_full(seed_coach_db))
    return _FULL[0].model_copy(deep=True)


def _seed_full(seed_coach_db) -> DashboardSnapshot:
    seed_coach_db(weeks={
        "2026-W39": week("2026-W39", run_session("s_full000001", "tue", "Run", 50.0),
                         run_session("s_full000002", "thu", "Run", 50.0)),
        "2026-W40": week("2026-W40", run_session("s_full000003", "mon", "Run", 50.0),
                         run_session("s_full000004", "sun", "Long run", 95.0, "long")),
        "2026-W41": week("2026-W41", ride_session("s_full000005", "sat", "FTP Test", 57.0, "test",
                                                  protocol="ftp_20min")),
    })
    with open_session() as s:
        put_commitment(s, StandingCommitment.model_validate(COMMUTE))
        for back in range(1, 400, 2):
            day = TODAY - dt.timedelta(days=back)
            run = add_activity(s, day, minutes=50 + back % 30, km=10.0, avg_hr=150, vo2max=52.0, key=f"r{back}",
                               zone_distribution={"Z1": 20.0, "Z2": 25.0, "Z3": 5.0}, **STEADY)
            ride = add_activity(s, day, sport=SportType.BIKE, minutes=90, km=30.0, hour=17, avg_hr=140,
                                weighted_power=210.0, vo2max=55.0, key=f"b{back}",
                                power_zone_distribution={"Z2": 80.0, "Z4": 10.0}, **STEADY)
            s.add(PeakEffort(activity_result_id=run.id, sport_type=SportType.RUN, effort_type="pace",
                             distance_meters=5000.0, value=1300.0 + back, recorded_at=run.started_at))
            s.add(PeakEffort(activity_result_id=ride.id, sport_type=SportType.BIKE, effort_type="power",
                             duration_seconds=1200, value=300.0 - back / 100, recorded_at=ride.started_at))
            if back % 14 == 1:
                add_activity(s, day, sport=SportType.SWIM, minutes=45, km=2.0, hour=7, key=f"s{back}")
                add_activity(s, day, sport=SportType.STRENGTH, minutes=40, km=None, hour=12, key=f"g{back}",
                             strength_sets=[lifted_set(1, 100, 5), lifted_set(2, 70, 5, title="Bench press",
                                                                              exercise="bench-press")])
        for back in range(0, 370):
            day = TODAY - dt.timedelta(days=back)
            add_wellness(s, day, WellnessMetric.OVERNIGHT_HRV, 50.0 + back % 4)
            add_wellness(s, day, WellnessMetric.HRV_7DAY_AVG, 51.0)
            add_wellness(s, day, WellnessMetric.RESTING_HR, 48.0 + back % 3)
            add_wellness(s, day, WellnessMetric.SLEEP_DURATION, 430.0 + back % 40)
            add_wellness(s, day, WellnessMetric.ENDURANCE_SCORE, 6000.0 + back)
            if back % 10 == 0:
                add_wellness(s, day, WellnessMetric.WEIGHT, 74.0 + back / 100)
        for sport, first, step, zones in (("bike", 800, -70, [140, 190, 225, 262]),
                                          ("run", 190, 12, [340, 295, 270, 252])):
            for source, more in (("opus-1", 0), ("opus-2", 3)):
                curve = {point: first + step * i + more for i, point in enumerate(ai_estimates.POINTS[sport])}
                ai_estimates.save(s, sport=sport, curve=curve, zones=zones, source=source,
                                  evidence="Invented.", day=MONDAY)
        # Two recorded illnesses, this year and last (made-up): the Illness card's list and its comparison.
        for item_id, onset, closed_on in (("i_illfull00001", "2026-03-02", "2026-03-06"),
                                          ("i_illfull00002", "2025-02-10", "2025-02-13")):
            seed_item(s, item_id, {
                "kind": "episode", "status": "resolved", "episode_type": "illness", "site": "nose and throat",
                "onset": onset, "closed_on": closed_on, "next_check_on": "not stated", "rests_on": "i_illfact00001",
                "current_state": "not stated",
            })
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 300.0, "W", dt.date(2026, 9, 10))
        add_candidate(s, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", dt.date(2026, 9, 1))
        add_candidate(s, AnchorSport.SWIMMING, AnchorId.CSS, 1.25, "m/s", dt.date(2026, 8, 1))
    return snapshot()


def _texts(snap: DashboardSnapshot):
    """Every (view, option, range, words) the snapshot carries: an option's own and each range's."""
    for view_id, view in snap.views.items():
        for option in view.options:
            yield view_id, option, view.default_range, option_at(option, view.default_range)
            for key, words in option.by_range.items():
                yield view_id, option, key, words


def test_stats_has_exactly_the_23_cards_each_of_its_kind(full):
    assert list(full.views) == list(CARDS)
    for view_id, (kind, _title) in CARDS.items():
        for option in full.views[view_id].options:
            assert option.plot is not None and option.plot.kind == kind, (view_id, option.key)


def test_every_row_and_chip_is_there_when_every_sport_has_data(full):
    for view_id, rows in _ROWS.items():
        view = full.views[view_id]
        assert {row.key: [chip.key for chip in row.chips] for row in view.rows} == rows, view_id
        assert len(view.rows) <= 2, view_id  # at most two rows of chips, and a range row


def test_a_view_with_no_rows_has_one_option(full):
    for view_id in set(CARDS) - set(_ROWS):
        assert not full.views[view_id].rows and len(full.views[view_id].options) == 1, view_id


def test_every_card_opens_on_todays_window_and_option(full):
    for view_id, view in full.views.items():
        assert view.default_range == _DEFAULT_RANGE.get(view_id), view_id
        if view.ranges:
            keys = [r.key for r in view.ranges]
            assert keys == sorted(keys, key=["3m", "6m", "1y", "2y"].index) and len(keys) >= 2, view_id
        if view_id in _OPENS_ON:
            assert view.options[0].key == _OPENS_ON[view_id], view_id


def test_a_distance_is_offered_only_where_one_is_recorded(full):
    """Km for a run, a ride or a swim, never for All or strength: their combination has no option, so the
    screen draws the chip disabled and the row stays still."""
    for view_id in ("load.weekly", "vol.year_by_year", "vol.months_by_year", "vol.year_over_year"):
        km = {o.chips["sport"] for o in full.views[view_id].options if o.chips["measure"] == "km"}
        assert km == {"run", "bike", "swim"}, view_id


def test_every_full_card_has_its_number_and_each_chip_its_own(full):
    for view_id, option, range_key, words in _texts(full):
        where = (view_id, option.key, range_key)
        assert words.value, where
        assert words.value.strip() == words.value and " " not in words.value, (where, words.value)
        assert words.takeaway, where


@pytest.mark.parametrize("seeded", [True, False], ids=["full", "empty"])
def test_every_takeaway_is_one_factual_sentence_that_fits_two_phone_lines(seeded, request):
    snap = request.getfixturevalue("full") if seeded else snapshot()
    for view_id, option, range_key, words in _texts(snap):
        text = words.takeaway
        where = (view_id, option.key, range_key, text)
        assert text.endswith(".") and ". " not in text, where
        assert len(text) <= TAKEAWAY_MAX, where
        assert text[0].isupper() or text[0].isdigit() or text[0] in "+−", where
        assert "(s)" not in text and "!" not in text, where
        if seeded:  # an empty card names what it lacks, and that may be its title
            assert CARDS[view_id][1].lower() not in text.lower(), where  # rule 1: never the title again
            assert re.search(r"\d", text), where  # a fact with a number


def test_no_takeaway_reads_a_verdict_the_data_cannot_carry(full):
    for view_id, option, range_key, words in _texts(full):
        lowered = words.takeaway.lower()
        for word in ("improving", "declining", "good", "bad", "on track", "should", "indicate"):
            assert not re.search(rf"\b{word}\b", lowered), (view_id, option.key, range_key, words.takeaway)


def test_only_ctl_and_the_ais_zones_carry_a_note_where_no_load_is_estimated(full):
    """CTL's label is the two CTL cards' note, and the AI's zones say they set nothing. A Years TSS option
    notes its estimated years itself, once a year's load is mostly estimated (``test_stats_years``)."""
    notes = {view_id: view.note for view_id, view in full.views.items() if view.note}
    assert notes == {"load.trajectory": TRAJECTORY_NOTE, "load.ctl_year_over_year": CTL_NOTE,
                     "perf.ai_zones": ZONES_NOTE}
    assert TRAJECTORY_NOTE.startswith("CTL, ATL and TSB describe training, not fitness. ")
    assert CTL_NOTE == "CTL describes training, not fitness."
    assert not [option.key for view in full.views.values() for option in view.options if option.note]


def test_an_empty_athlete_has_the_23_cards_each_one_option_saying_why(request):
    snap = snapshot()
    assert list(snap.views) == list(CARDS)
    for view_id, view in snap.views.items():
        (only,) = view.options
        assert only.plot is None and only.value is None and only.takeaway, view_id
        assert not view.rows and not view.ranges, view_id
    user_copy = " ".join(o.takeaway for view in snap.views.values() for o in view.options)
    assert "coach.db" not in user_copy and "traen thresholds" not in user_copy


def test_a_plot_says_nothing_about_blocks_races_targets_or_exit_criteria(full):
    dumped = full.model_dump_json(exclude={"profile"})
    for word in ('"blocks"', '"races"', '"race"', '"target"', '"exit_criteria"', '"block"', '"unload"', '"coverage"'):
        assert word not in dumped, word


def test_the_snapshot_round_trips_through_its_own_json(full):
    again = DashboardSnapshot.model_validate_json(full.model_dump_json())
    assert again == full
    assert full.schema_version == 7


def test_a_monday_reads_the_same_shape():
    with time_machine.travel(dt.datetime(2026, 9, 28, 12, 0, tzinfo=CLOCK.tzinfo), tick=False):
        snap = snapshot(as_of=MONDAY)
    assert list(snap.views) == list(CARDS)


# ── the season plan is on no screen ──────────────────────────────────────────

#: Every kind of thing the season plan holds, each named so a leak reads at once.
SEASON_PLAN = """
weekly_availability: {mon: 1.0}
goal_races:
  - name: "Sentinelrace"
    date: "2026-11-15"
    priority: A
    sport: run
blocks:
  - name: "Sentinelblock"
    start_date: "2026-08-31"
    end_date: "2026-11-22"
    focus: aerobic_base
    purpose: "Sentinelpurpose"
    progression_shape:
      pattern: "3+1"
    key_sessions:
      - "Sentinelkey"
    exit_criteria:
      - description: "Sentinelcriterion"
        verify: load
        kind: evidence
        metric: ctl
        target: ">=60"
"""


def test_no_payload_carries_the_season_plan(seed_coach_db):
    """With a macro on record, not a word of it reaches Stats, Today or the Calendar (nothing reads
    the old season row: ``confined-names``)."""
    from traen.memo import analytics_memo
    from traen.pages.dashboard import build_calendar_payload, build_today_payload

    seed_coach_db(plan_yaml=SEASON_PLAN, weeks={
        "2026-W40": week("2026-W40", run_session("s_seas000001", "sun", "Run", 50.0)),
    })
    with open_session() as s:
        add_activity(s, MONDAY)
    surfaces = [snapshot().model_dump_json()]
    with open_session() as s, analytics_memo():
        surfaces.append(build_today_payload(s, as_of=TODAY, generated_at=CLOCK).model_dump_json())
    with open_session() as s, analytics_memo():
        surfaces.append(build_calendar_payload(s, as_of=TODAY).model_dump_json())
    for payload in surfaces:
        assert "Sentinel" not in payload
        for field in ('"goal_race"', '"goal_races"', '"block_name"', '"block_focus"'):
            assert field not in payload, field


def test_a_fact_window_keeps_closing_a_commitments_occurrences(seed_coach_db):
    """A closure a standing fact's window declares suppresses a commitment's occurrences, for Stats
    as for every reader of expected load (the season row's windows until plan-store package 5)."""
    seed_coach_db(weeks={
        "2026-W41": week("2026-W41", run_session("s_clos000001", "sun", "Run", 60.0)),
    })
    with open_session() as s:
        seed_item(s, "i_closedbike01", {
            "kind": "fact", "status": "standing", "said_on": "2026-10-01", "said_by": "athlete",
            "quote": "The bike is in the shop until Wednesday.",
            "window": {"starts_on": "2026-10-05", "ends_on": "2026-10-07", "sports_closed": ["bike"]},
        })
        put_commitment(s, StandingCommitment.model_validate(COMMUTE))
    snap = snapshot()
    bike = next(o for o in snap.views["load.weekly"].options if o.key == "hours.bike")
    drafted = next(w for w in bike.plot.bars() if w.start == dt.date(2026, 10, 5))
    # Thursday and Friday's two legs only: Monday to Wednesday are closed.
    assert drafted.planned == pytest.approx(2 * 2 * 31.0 / 60, abs=0.001)
