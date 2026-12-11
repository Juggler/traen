"""The brief's weeks back and ahead (WORKLOG D225): the weeks around this one, a TSV row each
(``traen.coach.block``).

The weeks: four before this one, this week, and the weeks to the current phase's end, at most eight,
four with no phase, the next one always. Each row: the week item's role and hours, planned and done
hours and load, each sport's minutes (rehab apart from strength, by the dose's rule, D223) and the
longest run and ride (done before this week, planned after it, done/planned in it), the farthest run
recorded, the open goals dated in the week (two named, A first, the rest counted). Planned is what
the dated audit counts for a week, commitments included, and reads ``-`` where nothing is stored or a
stored session no longer reads; a commitment-shaped recording is never a longest. Invented data only.
"""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_seed import seed_week
from traen.coach.audit_read import build_dated_audit
from traen.coach.block import COLUMNS, MAX_AHEAD, Tally, block_rows, block_weeks, brief_block, legend, unread_line
from traen.db.session import session_scope
from traen.enums import SportType
from traen.plan.dates import week_monday
from traen.schemas.plan_items import GoalFormat, PhaseFormat, WeekFormat

#: Wednesday of 2026-W48.
TODAY = dt.date(2026, 11, 25)


def _phase(ends_on: str) -> PhaseFormat:
    return PhaseFormat.model_validate({**MINIMAL["phase"], "id": "i_blockphase01", "ends_on": ends_on})


# ── the weeks ────────────────────────────────────────────────────────────────


def test_the_weeks_run_from_four_back_to_the_phase_end_at_most_eight_ahead_four_without_a_phase():
    assert block_weeks(TODAY, None) == [f"2026-W{n}" for n in range(44, 53)]  # 4 back, this, 4 ahead
    assert block_weeks(TODAY, _phase("2026-12-20")) == [f"2026-W{n}" for n in range(44, 52)]  # to W51
    ahead = block_weeks(TODAY, _phase("2027-04-25"))
    assert len(ahead) == 4 + 1 + MAX_AHEAD and ahead[-1] == "2027-W03"  # 2026 has a W53
    # A phase ending this week still shows the next one, which the dose part shows beside this one.
    assert block_weeks(TODAY, _phase("2026-11-29"))[-2:] == ["2026-W48", "2026-W49"]


# ── the rows ─────────────────────────────────────────────────────────────────


def _tally(**by_sport: tuple[float, float]) -> Tally:
    tally = Tally()
    for sport, (minutes, load) in by_sport.items():
        tally.add(sport, minutes, load, km=10.04 if sport == "run" else None)
    return tally


def test_a_row_reads_done_before_this_week_planned_after_it_and_both_in_it():
    items = {
        "2026-W47": WeekFormat.model_validate({**MINIMAL["week"], "week": "2026-W47", "role": "step",
                                               "hours": {"min": 8, "max": 10}}),
    }
    goals = [GoalFormat.model_validate({**MINIMAL["goal"], "id": "i_blockgoal001", "on": "2026-12-06"}),
             GoalFormat.model_validate({**MINIMAL["goal"], "id": "i_blockgoal002", "on": "2026-12-05",
                                        "priority": "C"})]
    planned = {w: _tally(run=(60, 50), bike=(120, 90)) for w in ("2026-W47", "2026-W48", "2026-W49")}
    done = {"2026-W47": _tally(run=(55, 45), swim=(40, 30)), "2026-W48": _tally(bike=(61, 55))}
    rows = block_rows(["2026-W47", "2026-W48", "2026-W49"], today=TODAY, items=items, goals=goals, planned=planned,
                      done=done)
    assert list(rows[0]) == COLUMNS
    assert [list(row.values()) for row in rows] == [
        ["2026-W47", "step", "8-10", "3.0", "1.6", "140", "75", "55", "1", "0", "40", "0", "0", "55", "10.0", "-",
         "-"],
        ["2026-W48", "-", "-", "3.0", "1.0", "140", "55", "0/60", "0/1", "61/120", "0/0", "0/0", "0/0", "-/60", "-",
         "61/120", "-"],
        ["2026-W49", "-", "-", "3.0", "-", "140", "-", "60", "1", "120", "0", "0", "0", "60", "-", "120",
         "i_blockgoal001 A, i_blockgoal002 C"],
    ]


def test_a_goal_cell_names_two_goals_a_first_and_counts_the_rest():
    goals = [GoalFormat.model_validate({**MINIMAL["goal"], "id": f"i_blockgoal00{n}", "on": on, "priority": priority})
             for n, on, priority in ((1, "2026-12-01", "C"), (2, "2026-12-05", "A"), (3, "2026-12-02", "B"),
                                     (4, "2026-12-03", "C"))]
    (row,) = block_rows(["2026-W49"], today=TODAY, items={}, goals=goals, planned={}, done={})
    assert row["goal"] == "i_blockgoal002 A, i_blockgoal003 B +2"


def test_nothing_stored_or_a_week_unread_reads_dash_on_the_planned_side():
    """A week with no stored session and no commitment has no plan to set its done figures against, and a
    week holding a session that no longer reads has none whole: both read ``-``, never ``0``."""
    done = {"2026-W47": _tally(run=(55, 45)), "2026-W48": _tally(bike=(61, 55))}
    planned = {"2026-W49": _tally(run=(60, 50))}
    rows = block_rows(["2026-W47", "2026-W48", "2026-W49"], today=TODAY, items={}, goals=[], planned=planned,
                      done=done, unread={"2026-W49"})
    assert [(r["planned_h"], r["load_planned"], r["done_h"], r["run_min"], r["longest_run_min"]) for r in rows] == [
        ("-", "-", "0.9", "55", "55"), ("-", "-", "1.0", "0/-", "-/-"), ("-", "-", "-", "-", "-")]
    assert unread_line("2026-W49", 2) == "2026-W49: 2 stored sessions could not be read, so its planned cells read -"


def test_the_legend_names_this_week_and_how_each_load_is_had():
    assert legend(TODAY) == (
        "sport, runs, longest: done before 2026-W48, planned after, done/planned in it, - if no plan stored; a run is "
        "a recording or session; load_planned on today's thresholds, load_done as stored; rehab_min: strength typed "
        "rehab/mobility, not in strength_min; longest_run_km done; no longest is a commitment")


def test_runs_count_each_recording_and_each_planned_session_or_commitment_occurrence_as_one():
    """The ``runs`` column counts exactly what ``run_min`` sums (D243): a commitment's run in, never a longest;
    a rehab session on its own row, never a run."""
    planned = Tally()
    planned.add("run", 40, 30)
    planned.add("run", 20, 10, longest=False)  # a commitment occurrence
    planned.add("rehab", 20, 10)
    done = Tally()
    for minutes in (30, 25, 45):
        done.add("run", minutes, 20)
    rows = block_rows(["2026-W47", "2026-W48"], today=TODAY, items={}, goals=[], planned={"2026-W48": planned},
                      done={"2026-W47": done})
    assert [(r["run_min"], r["runs"], r["longest_run_min"]) for r in rows] == [
        ("100", "3", "45"), ("0/60", "0/2", "-/40")]


# ── from the store ───────────────────────────────────────────────────────────


def _seed(engine) -> None:
    with session_scope(engine) as s:
        seed_item(s, "i_blockphase01", MINIMAL["phase"])  # 2026-11-23 to 2026-12-20: to W51
        seed_item(s, "i_blockweek047", {**MINIMAL["week"], "week": "2026-W47", "role": "step",
                                        "hours": {"min": 8, "max": 10}})
        seed_item(s, "i_blockweek048", MINIMAL["week"])
        seed_item(s, "i_blockgoal001", {**MINIMAL["goal"], "on": "2026-12-06"})
    seed_week(week_yaml("2026-W47", [
        endurance_session(sport="run", day="mon", minutes=45, workout_type="easy", sid="s_block47mon"),
        endurance_session(sport="bike", day="sat", minutes=120, workout_type="endurance", sid="s_block47sat"),
        endurance_session(sport="run", day="sun", minutes=90, workout_type="long", sid="s_block47sun"),
    ]))
    seed_week(week_yaml("2026-W48", [
        endurance_session(sport="run", day="mon", minutes=40, workout_type="easy", sid="s_block48mon"),
        endurance_session(sport="bike", day="wed", minutes=60, workout_type="endurance", sid="s_block48wed"),
        strength_session(day="thu", minutes=30, workout_type="full_body", sid="s_block48thu"),
        endurance_session(sport="run", day="sat", minutes=100, workout_type="long", sid="s_block48sat"),
    ]))
    seed_week(week_yaml("2026-W49", [
        endurance_session(sport="run", day="tue", minutes=50, workout_type="easy", sid="s_block49tue"),
        endurance_session(sport="bike", day="sat", minutes=150, workout_type="endurance", sid="s_block49sat"),
    ]))
    with session_scope(engine) as s:
        for day, sport, minutes, km, load in (
            ("2026-10-28", SportType.SWIM, 40, 1.6, 30.0),
            ("2026-11-16", SportType.RUN, 44, 9.0, 40.0),
            ("2026-11-21", SportType.BIKE, 118, 51.0, 110.0),
            ("2026-11-22", SportType.RUN, 95, 18.4, 90.0),
            ("2026-11-23", SportType.RUN, 41, 8.1, 38.0),
            ("2026-11-25", SportType.BIKE, 61, 27.0, 55.0),
        ):
            add_activity(s, dt.datetime.combine(dt.date.fromisoformat(day), dt.time(7), tzinfo=dt.UTC), sport=sport,
                         minutes=minutes, key=f"block-{day}", distance_km=km, load_score=load)


def _table(lines: list[str]) -> dict[str, dict[str, str]]:
    header, *rows = (line.split("\t") for line in lines[1:])
    return {row[0]: dict(zip(header, row, strict=True)) for row in rows}


def test_the_block_reads_the_store_and_the_activities(engine):
    _seed(engine)
    with session_scope(engine) as s:
        lines = brief_block(s, today=TODAY)
    assert lines[0] == legend(TODAY)
    rows = _table(lines)
    assert list(rows) == [f"2026-W{n}" for n in range(44, 52)]
    w44, w47, w48, w49, w50 = (rows[f"2026-W{n}"] for n in (44, 47, 48, 49, 50))
    # Nothing was stored for W44: its planned side reads -, its done side stands.
    assert (w44["planned_h"], w44["load_planned"], w44["done_h"], w44["swim_min"], w44["load_done"]) == (
        "-", "-", "0.7", "40", "30")
    assert (w47["role"], w47["hours"], w47["planned_h"], w47["done_h"], w47["load_done"]) == (
        "step", "8-10", "4.2", "4.3", "240")
    assert (w47["run_min"], w47["bike_min"], w47["longest_run_min"], w47["longest_run_km"],
            w47["longest_ride_min"]) == ("139", "118", "95", "18.4", "118")
    # This week: done through today against the week planned; the strength session counts its minutes.
    assert (w48["role"], w48["planned_h"], w48["done_h"], w48["load_done"]) == ("hold", "3.8", "1.7", "93")
    assert (w48["run_min"], w48["bike_min"], w48["strength_min"], w48["rehab_min"], w48["longest_run_min"],
            w48["longest_run_km"], w48["longest_ride_min"]) == ("41/140", "61/60", "0/30", "0/0", "41/100", "8.1",
                                                                "61/60")
    # Ahead: planned only; the goal's week names it.
    assert (w49["planned_h"], w49["done_h"], w49["load_done"], w49["run_min"], w49["longest_ride_min"]) == (
        "3.3", "-", "-", "50", "150")
    assert w49["goal"] == "i_blockgoal001 A" and w48["goal"] == "-"
    assert (w50["role"], w50["planned_h"], w50["run_min"], w50["longest_run_min"]) == ("-", "-", "-", "-")
    for iso in ("2026-W47", "2026-W48", "2026-W49"):
        assert float(rows[iso]["load_planned"]) >= 0


def _commute(db_session) -> None:
    """A weekday bike commute of 30 minutes from 2026-11-01, matching recordings of 20 to 40."""
    from traen.coach.commitments import put_commitment
    from traen.plan.commitments import StandingCommitment

    put_commitment(db_session, StandingCommitment.model_validate({
        "label": "Made-up commute", "sport": "bike", "active_from": dt.date(2026, 11, 1),
        "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 1},
        "expected": {"duration_minutes": 30.0, "estimated_load": 20.0}, "load_basis": "device",
        "consumes_availability": False, "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 40},
    }))
    db_session.commit()


def test_the_planned_side_is_the_dated_audits_commitments_included(engine, db_session):
    """One definition: this week's and the next's planned minutes and load are the audit's ramp totals."""
    _seed(engine)
    _commute(db_session)
    with session_scope(engine) as s:
        rows = _table(brief_block(s, today=TODAY))
        for iso in ("2026-W48", "2026-W49"):
            report = build_dated_audit(s, start=week_monday(iso), end=week_monday(iso), evidence_date=TODAY)
            ramp = report.weeks[0].ramp
            assert rows[iso]["planned_h"] == f"{ramp.total_planned_minutes / 60:.1f}", iso
            assert rows[iso]["load_planned"] == f"{ramp.total_planned_tss:.0f}", iso
    # The commute counts in the week's minutes, never as its longest ride.
    assert rows["2026-W49"]["bike_min"] == "300" and rows["2026-W49"]["longest_ride_min"] == "150"


def test_a_commitment_shaped_recording_counts_its_minutes_but_is_never_a_longest(engine, db_session):
    """As on the planned side: a ride the week reader attributes to the commute counts in the week's minutes
    and load, never as its longest ride; this week a longer ride, unmatched, still is."""
    _seed(engine)
    _commute(db_session)
    with session_scope(engine) as s:
        for day, minutes, key in (("2026-11-10", 35, "commute-46"), ("2026-11-24", 34, "commute-48")):
            add_activity(s, dt.datetime.combine(dt.date.fromisoformat(day), dt.time(7), tzinfo=dt.UTC),
                         sport=SportType.BIKE, minutes=minutes, key=key, distance_km=12.0, load_score=20.0)
    with session_scope(engine) as s:
        rows = _table(brief_block(s, today=TODAY))
    w46, w48 = rows["2026-W46"], rows["2026-W48"]
    assert (w46["bike_min"], w46["done_h"], w46["load_done"], w46["longest_ride_min"]) == ("35", "0.6", "20", "-")
    assert (w48["bike_min"].split("/")[0], w48["longest_ride_min"].split("/")[0]) == ("95", "61")


def test_rehab_has_its_own_column_planned_by_type_and_done_when_its_recording_completed_one(engine):
    """The dose's one rule (WORKLOG D223, E-S207): a strength session typed rehab or mobility counts on
    ``rehab_min``, not ``strength_min``; a recording counts there when it completed one (the week's
    matcher, ``executed_sessions.activity_kinds``), an unplanned strength recording on ``strength_min``.
    The week's hours and load keep both."""
    seed_week(week_yaml("2026-W47", [
        strength_session(day="tue", minutes=20, workout_type="rehab", sid="s_bkreh47tue"),
        strength_session(day="thu", minutes=40, workout_type="lower", sid="s_bkreh47thu"),
    ]))
    seed_week(week_yaml("2026-W48", [
        strength_session(day="mon", minutes=15, workout_type="mobility", sid="s_bkreh48mon"),
        strength_session(day="thu", minutes=30, workout_type="full_body", sid="s_bkreh48thu"),
        strength_session(day="fri", minutes=25, workout_type="rehab", sid="s_bkreh48fri"),
    ]))
    seed_week(week_yaml("2026-W49", [strength_session(day="wed", minutes=20, workout_type="rehab",
                                                      sid="s_bkreh49wed")]))
    with session_scope(engine) as s:
        for day, minutes, key, link in (
            ("2026-11-17", 21, "blkreh-47tue", "s_bkreh47tue"),  # completed W47's rehab
            ("2026-11-19", 38, "blkreh-47thu", "s_bkreh47thu"),  # completed W47's lower
            ("2026-11-21", 30, "blkreh-47sat", None),  # unplanned strength
            ("2026-11-23", 16, "blkreh-48mon", "s_bkreh48mon"),  # completed this week's mobility
        ):
            add_activity(s, dt.datetime.combine(dt.date.fromisoformat(day), dt.time(7), tzinfo=dt.UTC),
                         sport=SportType.STRENGTH, minutes=minutes, key=key, load_score=minutes / 2,
                         planned_session_id=link)
    with session_scope(engine) as s:
        rows = _table(brief_block(s, today=TODAY))
    w47, w48, w49 = (rows[f"2026-W{n}"] for n in (47, 48, 49))
    assert (w47["strength_min"], w47["rehab_min"], w47["planned_h"], w47["done_h"]) == ("68", "21", "1.0", "1.5")
    assert (w48["strength_min"], w48["rehab_min"], w48["planned_h"], w48["done_h"]) == ("0/30", "16/40", "1.2", "0.3")
    assert (w49["strength_min"], w49["rehab_min"]) == ("0", "20")
