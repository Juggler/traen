"""The two measures a goal without a race rests on (``traen.analytics.goal_measures``) and what they say since it
began (``traen.plan.goal_progress``). Invented sessions and lifts only."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.activity_fixtures import lifted_set
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.measure_rows import seed_activity
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_seed import seed_week
from traen.analytics.goal_measures import _day_bests, print_exercise_best, print_weekly_sessions
from traen.analytics.strength_execution import LoggedSet
from traen.coach.commitments import put_commitment
from traen.enums import SportType
from traen.plan.commitments import StandingCommitment
from traen.plan.goal_progress import (
    Began,
    began,
    bests_since,
    evidence_day,
    exercise_text,
    kept,
    nothing_newer,
    set_text,
    weekly_text,
    weeks_since,
)
from traen.schemas.plan_items import ExerciseBestMeasure, WeeklySessionsMeasure
from traen.schemas.strength import StrengthSetActual

#: Wednesday of 2026-W25; the last whole week, 2026-W24, is Monday 8 June to Sunday 14 June.
TODAY = dt.date(2026, 6, 17)
W24 = dt.date(2026, 6, 8)


def _day(n: int) -> dt.date:
    """Day ``n`` of 2026-W24, Monday 0."""
    return W24 + dt.timedelta(days=n)


def _goal_from(day: dt.date, value: dict | None = None) -> Began:
    """A goal that began on ``day``, with ``value`` in its first stamp."""
    return Began(day, value, day if value is not None else None)


def _weekly(session, *, on: dt.date = TODAY, **fields):
    ref = WeeklySessionsMeasure(measure="weekly_sessions", **{"sport": "all", "at_least": 3, "weeks": 4, **fields})
    return print_weekly_sessions(session, ref, on=on)


def _w24(value):
    (week,) = [w for w in value.whole if w.iso_week == "2026-W24"]
    return week


# ── sessions a week ──────────────────────────────────────────────────────────


def test_a_brick_day_is_one_day_and_two_sessions(db_session):
    for n in range(3):
        seed_activity(db_session, day=_day(n), sport=SportType.BIKE, minutes=60)
        seed_activity(db_session, day=_day(n), sport=SportType.RUN, minutes=20, hour=9)
    week = _w24(_weekly(db_session, at_least=5))
    assert (week.days, week.sessions, week.minutes, week.reads) == (3, 6, 240, "short")
    assert _w24(_weekly(db_session, at_least=5, per="session")).reads == "kept"
    assert _w24(_weekly(db_session, at_least=3)).reads == "kept"


def test_a_triathlon_file_is_one_session_with_its_legs_minutes(db_session):
    seed_activity(db_session, day=_day(-7))  # the record begins before W24, so W24 is whole
    flagged = {"anomalies": ["multisport_fit"]}
    seed_activity(db_session, day=_day(6), sport=SportType.OTHER, minutes=150, key="900", **flagged,
                  raw_data={"activityType": {"typeKey": "multi_sport"}})
    for n, (sport, minutes) in enumerate([(SportType.SWIM, 30), (SportType.BIKE, 75), (SportType.RUN, 45)]):
        seed_activity(db_session, day=_day(6), sport=sport, minutes=minutes, hour=8 + n, raw_data={"parentId": 900},
                      **flagged)
    week = _w24(_weekly(db_session, at_least=1, per="session"))
    assert (week.days, week.sessions, week.minutes) == (1, 1, 150)
    # One sport's goal counts that leg.
    assert _w24(_weekly(db_session, sport="bike", at_least=1)).minutes == 75


def test_a_multisport_file_whose_legs_are_not_stored_counts_itself(db_session):
    seed_activity(db_session, day=_day(-7))  # the record begins before W24, so W24 is whole
    seed_activity(db_session, day=_day(6), sport=SportType.OTHER, minutes=150, key="900",
                  anomalies=["multisport_fit"], raw_data={"activityType": {"typeKey": "multi_sport"}})
    assert _w24(_weekly(db_session, at_least=1)).minutes == 150


def test_a_mobility_session_stands_apart_from_strength(db_session):
    seed_week(week_yaml("2026-W24", [
        strength_session(day="mon", workout_type="strength", sid="s_goalstr001", minutes=45),
        strength_session(day="wed", workout_type="strength", sid="s_goalstr002", minutes=45),
        strength_session(day="fri", workout_type="mobility", sid="s_goalmob001", minutes=20),
    ]))
    for n, sid in ((0, "s_goalstr001"), (2, "s_goalstr002"), (4, "s_goalmob001")):
        seed_activity(db_session, day=_day(n), sport=SportType.STRENGTH, planned_session_id=sid)
    week = _w24(_weekly(db_session, sport="strength"))
    assert (week.days, week.rehab, week.reads, week.planned) == (2, 1, "short", 2)


def test_mobility_and_breathwork_the_watch_names_are_no_training_day(db_session):
    seed_activity(db_session, day=_day(0))
    for n, key in ((1, "mobility"), (2, "breathwork"), (3, "yoga")):
        seed_activity(db_session, day=_day(n), sport=SportType.OTHER, raw_data={"activityType": {"typeKey": key}})
    week = _w24(_weekly(db_session))
    assert (week.days, week.sessions, week.rehab, week.reads) == (2, 2, 2, "short")


def test_a_mobility_session_done_before_its_day_is_no_training_day(db_session):
    """Planned for Sunday and done on Tuesday, with the week read on Wednesday."""
    seed_week(week_yaml("2026-W24", [
        strength_session(day="sun", workout_type="mobility", sid="s_goalmob001", minutes=20)]))
    seed_activity(db_session, day=_day(-7))
    seed_activity(db_session, day=_day(1), sport=SportType.STRENGTH, planned_session_id="s_goalmob001")
    running = _weekly(db_session, on=_day(2)).running
    assert (running.iso_week, running.days, running.rehab) == ("2026-W24", 0, 1)


def test_a_commute_is_no_session_and_is_counted_apart(db_session):
    seed_activity(db_session, day=_day(-7))  # the record begins before W24, so W24 is whole
    put_commitment(db_session, StandingCommitment.model_validate({
        "label": "Made-up commute", "sport": "bike", "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["tue"], "times_per_day": 1},
        "expected": {"duration_minutes": 60.0, "estimated_load": 30.0}, "load_basis": "device",
        "consumes_availability": False, "match_rule": {"duration_minutes_min": 50, "duration_minutes_max": 70},
    }))
    seed_activity(db_session, day=_day(1), sport=SportType.BIKE, minutes=60)
    seed_activity(db_session, day=_day(1), sport=SportType.RUN, minutes=30, hour=17)
    week = _w24(_weekly(db_session, at_least=1))
    assert (week.days, week.sessions, week.minutes, week.commitments) == (1, 1, 30, 1)


@pytest.fixture
def two_done_one_untraced(db_session):
    seed_week(week_yaml("2026-W24", [
        endurance_session(sport="run", day=day, minutes=45, workout_type="easy", sid=sid)
        for day, sid in (("mon", "s_goalrun001"), ("wed", "s_goalrun002"), ("fri", "s_goalrun003"))]))
    seed_activity(db_session, day=_day(0), planned_session_id="s_goalrun001")
    seed_activity(db_session, day=_day(2), planned_session_id="s_goalrun002")
    return db_session


def test_a_planned_session_with_no_trace_leaves_the_week_unknown(two_done_one_untraced):
    value = _weekly(two_done_one_untraced)
    week = _w24(value)
    assert (week.reads, week.untraced, week.not_done, week.planned) == ("unknown", 1, 0, 3)
    said = weekly_text(value.model_dump(mode="json"))
    assert "0 of 1 whole week held at least 3 days, 1 unknown" in said
    assert "2026-W24 unknown, 1 planned with no trace" in said


def test_a_review_that_names_the_session_does_not_say_it_was_missed(two_done_one_untraced):
    """A deviation says the session went otherwise: moved, cut short, or done with no watch on."""
    seed_item(two_done_one_untraced, "i_goalreview01", {
        **MINIMAL["review"], "about": "2026-W24", "on": "2026-06-15",
        "deviations": [{"session": "s_goalrun003", "cause": "life", "note": "made-up"}]})
    week = _w24(_weekly(two_done_one_untraced))
    assert (week.reads, week.untraced, week.not_done) == ("unknown", 1, 0)


def test_a_strength_log_with_every_set_skipped_is_no_session(db_session):
    seed_week(week_yaml("2026-W24", [
        strength_session(day="mon", workout_type="strength", sid="s_goalstr001", minutes=45)]))
    skipped = {**lifted_set(1, 60, 5), "status": "skipped", "actual_reps": None, "actual_load": None}
    seed_activity(db_session, day=_day(0), sport=SportType.STRENGTH, planned_session_id="s_goalstr001",
                  strength_sets=[skipped])
    seed_activity(db_session, day=_day(1), sport=SportType.STRENGTH, strength_sets=[lifted_set(1, 60, 5)])
    week = _w24(_weekly(db_session, sport="strength", at_least=2))
    assert (week.days, week.not_done, week.untraced, week.reads) == (1, 1, 0, "short")


def test_what_stood_beside_a_short_week_is_said(db_session):
    seed_activity(db_session, day=dt.date(2026, 6, 1))
    seed_week(week_yaml("2026-W24", [
        endurance_session(sport="run", day="mon", minutes=45, workout_type="easy", sid="s_goalrun001")]))
    seed_activity(db_session, day=_day(0), planned_session_id="s_goalrun001")
    seed_item(db_session, "i_goalfact0001", MINIMAL["fact"])
    seed_item(db_session, "i_goalill00001", {
        **MINIMAL["episode"], "status": "resolved", "episode_type": "illness", "rests_on": "i_goalfact0001",
        "onset": "2026-06-10", "closed_on": "2026-06-12"})
    value = _weekly(db_session)
    week = _w24(value)
    assert (week.ill_days, week.planned, week.reads) == (3, 1, "short")
    said = weekly_text(value.model_dump(mode="json"))
    assert "2026-W24 short, 3 ill days, plan held 1" in said
    assert "2026-W23 short, no plan stored" in said


def test_the_weeks_begin_with_the_first_whole_one_and_the_running_week_stands_apart(db_session):
    assert _weekly(db_session).missing == "no recorded activity yet"
    seed_activity(db_session, day=dt.date(2026, 6, 4))  # a Thursday: 2026-W23 is no whole week
    seed_activity(db_session, day=_day(3))
    seed_activity(db_session, day=dt.date(2026, 6, 15))
    value = _weekly(db_session)
    assert [w.iso_week for w in value.whole] == ["2026-W24"]
    assert (value.running.iso_week, value.running.days, value.running.reads) == ("2026-W25", 1, None)
    assert _weekly(db_session, at_least=1).running.reads == "kept"
    begun = _weekly(db_session, on=dt.date(2026, 6, 5))
    assert (begun.available, begun.whole, begun.running.iso_week, begun.running.days) == (True, [], "2026-W23", 1)


def test_the_weeks_before_the_goal_are_not_in_its_count(db_session):
    for monday in (dt.date(2026, 5, 25), dt.date(2026, 6, 1), W24):
        for n in range(3):
            seed_activity(db_session, day=monday + dt.timedelta(days=n))
    value = _weekly(db_session).model_dump(mode="json")
    assert kept(value["whole"]) == 3
    # Set on Tuesday 2 June: W23 had begun, so the first whole week is W24.
    tuesday = _goal_from(dt.date(2026, 6, 2))
    assert [w["iso_week"] for w in weeks_since(value, tuesday)] == ["2026-W24"]
    assert weekly_text(value, tuesday, short=True) == "1 of 1 whole week held at least 3 days"
    assert weekly_text(value, _goal_from(dt.date(2026, 6, 16)), short=True) == "no whole week since the goal began"


def test_a_count_shorter_than_the_goal_says_where_it_starts(db_session):
    for n in range(8):
        seed_activity(db_session, day=W24 - dt.timedelta(weeks=n))
    value = _weekly(db_session, at_least=1).model_dump(mode="json")
    assert weekly_text(value, _goal_from(dt.date(2026, 5, 18)), short=True) == (
        "4 of 4 whole weeks held at least 1 day")
    assert weekly_text(value, _goal_from(dt.date(2026, 5, 4)), short=True) == (
        "4 of 4 whole weeks from 2026-W21 held at least 1 day")


def test_a_day_count_never_passes_seven():
    with pytest.raises(ValueError, match="per: session"):
        WeeklySessionsMeasure(measure="weekly_sessions", sport="all", at_least=8)
    WeeklySessionsMeasure(measure="weekly_sessions", sport="all", at_least=8, per="session")


# ── the best logged of one exercise ──────────────────────────────────────────


def _set(reps: int, *, load: float | None = None, semantics: str = "bodyweight", index: int = 1, **fields) -> dict:
    row = lifted_set(index, None, reps, title="Pull-up", exercise="pull_up", left=fields.pop("left", None),
                     side=fields.pop("side", "bilateral"))
    unit = "assisted" if semantics == "assistance" else "bodyweight"
    return {**row, "actual_load": load, "load_unit": unit, "load_semantics": semantics, **fields}


def _log(session, day: dt.date, *sets: dict) -> None:
    seed_activity(session, day=day, sport=SportType.STRENGTH, strength_sets=list(sets))


def _best(session, exercise: str = "pull_up", *, on: dt.date = TODAY) -> dict:
    ref = ExerciseBestMeasure(measure="exercise_best", exercise=exercise)
    return print_exercise_best(session, ref, on=on).model_dump(mode="json")


def test_help_never_beats_no_help(db_session):
    _log(db_session, _day(0), _set(12, load=20, semantics="assistance"), _set(3, index=2))
    found = {b.best["form"]: set_text(b.best) for b in bests_since(_best(db_session), None)}
    assert found == {"assisted": "12 reps with 20 kg help", "body_weight": "3 reps"}


def test_less_help_beats_more_reps_and_a_heavier_load_beats_a_longer_set(db_session):
    _log(db_session, _day(0), _set(12, load=20, semantics="assistance"), _set(8, load=5, index=2,
                                                                          semantics="added_to_bodyweight"))
    _log(db_session, _day(3), _set(5, load=10, semantics="assistance"), _set(2, load=10, index=2,
                                                                         semantics="added_to_bodyweight"))
    assert [set_text(b.best) for b in bests_since(_best(db_session), None)] == [
        "5 reps with 10 kg help", "10 kg added × 2"]


def test_reps_left_are_said_and_never_counted(db_session):
    _log(db_session, _day(0), _set(8, left=3))
    said = exercise_text(_best(db_session))
    assert "best 8 reps (2026-06-08, 3 left)" in said
    assert "11" not in said
    _log(db_session, _day(1), _set(9, left=6))
    assert "best 9 reps (2026-06-09, 5 or more left)" in exercise_text(_best(db_session))


def test_a_ticked_set_says_so_and_one_ticked_against_a_range_has_no_reps(db_session):
    """A ticked set holds its planned set's numbers (``strength_execution.set_as_done``): reps where the plan named
    one number, none where it named a range."""
    done = StrengthSetActual.model_validate(_set(6))
    ticked, ranged = (LoggedSet(done.model_copy(update={"status": "as_prescribed", "actual_reps": reps}), None, None,
                                True) for reps in (6, None))
    assert [(b.reps, b.ticked) for b in _day_bests([ticked])] == [(6, True)]
    assert _day_bests([ranged]) == []
    _log(db_session, _day(1), {**_set(6), "status": "as_prescribed", "actual_reps": None})
    said = exercise_text(_best(db_session))
    assert said == "best not stated in reps; logged on 1 day"


def test_ten_each_side_is_not_ten(db_session):
    _log(db_session, _day(0), _set(10, side="each_side"), _set(9, index=2))
    assert [set_text(b.best) for b in bests_since(_best(db_session), None)] == ["9 reps", "10 reps each side"]


def test_a_hold_is_read_in_seconds(db_session):
    _log(db_session, _day(0), {**_set(0), "mode": "time", "actual_reps": None, "actual_seconds": 75})
    assert "best 75 s" in exercise_text(_best(db_session))


def test_a_hold_with_help_stands_apart_from_one_without(db_session):
    timed = {"mode": "time", "actual_reps": None}
    _log(db_session, _day(0),
         {**_set(0, load=20, semantics="assistance", left=2), **timed, "actual_seconds": 60},
         {**_set(0, index=2), **timed, "actual_seconds": 20},
         {**_set(0, load=5, index=3, semantics="added_to_bodyweight"), **timed, "actual_seconds": 30},
         {**_set(0, load=10, index=4, semantics="added_to_bodyweight"), **timed, "actual_seconds": 12})
    found = bests_since(_best(db_session), None)
    assert [(b.best["form"], set_text(b.best)) for b in found] == [
        ("hold_assisted", "60 s with 20 kg help"), ("hold", "20 s"), ("hold_loaded", "12 s with 10 kg")]
    assert {b.best["reps_left"] for b in found} == {None}  # reps left say nothing of a hold


def test_no_help_at_all_is_the_least_help(db_session):
    """0 kg of help is a known amount, and is not a set logged at body weight."""
    _log(db_session, _day(0), _set(9, load=5, semantics="assistance"), _set(3, load=0, index=2, semantics="assistance"),
         _set(12, index=3, semantics="assistance"))
    assert [set_text(b.best) for b in bests_since(_best(db_session), None)] == ["3 reps with 0 kg help"]


def test_an_empty_set_log_counts_as_none(db_session):
    _log(db_session, _day(0), _set(5))
    _log(db_session, _day(1))
    seed_activity(db_session, day=_day(2), sport=SportType.STRENGTH)
    assert _best(db_session)["without_log"] == 2


def test_an_exercise_is_found_by_its_id_or_its_name_and_a_warm_up_is_not_it(db_session):
    _log(db_session, _day(0), _set(4), _set(20, index=2, title="Pull-up warm-up", program_exercise_id="pu_warm"))
    _log(db_session, _day(2), {**_set(6), "program_exercise_id": None})
    for name in ("pull_up", "Pull-up", "pull up"):
        value = _best(db_session, name)
        assert [s["day"] for s in value["sessions"]] == ["2026-06-08", "2026-06-10"], name
        assert "best 6 reps" in exercise_text(value)
    unknown = _best(db_session, "chin-up")
    assert (unknown["available"], unknown["last_day"]) == (False, None)
    assert "strength_exercises" in unknown["missing"]


def test_a_best_that_leaves_the_window_is_no_fall(db_session):
    """Nothing logged for three months says nothing of what the athlete can do now."""
    _log(db_session, dt.date(2026, 3, 1), _set(9))
    seed_activity(db_session, day=_day(0), sport=SportType.STRENGTH)
    value = _best(db_session)
    assert value["available"] is False
    assert value["missing"] == "not logged in the 84 days, last on 2026-03-01"
    assert (value["last_day"], value["without_log"]) == ("2026-03-01", 1)


def test_the_best_since_the_goal_began_leaves_the_earlier_ones_out(db_session):
    _log(db_session, dt.date(2026, 5, 20), _set(9))
    _log(db_session, _day(0), _set(6))
    _log(db_session, _day(3), _set(7), _set(5, index=2))
    value = _best(db_session)
    said = exercise_text(value, _goal_from(dt.date(2026, 6, 1)))
    assert "best 7 reps (2026-06-11)" in said and "logged on 2 days" in said and "latest 06-08 6 reps, 06-11 7" in said
    assert exercise_text(value, _goal_from(TODAY)) == "not logged since the goal began"


def test_a_best_of_84_days_never_passes_for_the_whole_time_since(db_session):
    _log(db_session, _day(0), _set(6))
    value = _best(db_session)
    long_ago = dt.date.fromisoformat(value["starts_on"]) - dt.timedelta(days=1)
    assert f"logged on 1 day from {value['starts_on']}" in exercise_text(value, _goal_from(long_ago))
    assert "logged on 1 day from" not in exercise_text(value, _goal_from(long_ago + dt.timedelta(days=1)))


def test_a_set_logged_later_on_the_goals_own_day_counts(db_session):
    """The goal was set in the morning, its first stamp cut, and the pull-ups done that evening."""
    _log(db_session, _day(0), _set(6))
    morning = _best(db_session, on=_day(2))
    _log(db_session, _day(2), _set(7))
    evening = _best(db_session)
    begun = _goal_from(_day(2), morning)
    assert not nothing_newer(evening, begun)
    assert "best 7 reps (2026-06-10); logged on 1 day" in exercise_text(evening, begun)
    assert nothing_newer(evening, _goal_from(_day(2), evening))


# ── since a goal began ───────────────────────────────────────────────────────


def _stamp(day: str, ref: dict, value: dict) -> dict:
    return {"athlete_today": day, "values": [{"ref": ref, "value": value}]}


def test_a_goal_begins_at_its_first_stamp_of_the_same_measure():
    ref, moved = {"measure": "weekly_sessions", "at_least": 3}, {"measure": "weekly_sessions", "at_least": 4}
    missing, first, later = {"available": False}, {"available": True, "n": 1}, {"available": True, "n": 2}
    stamps = [_stamp("2026-05-01", ref, missing), _stamp("2026-05-08", ref, first), _stamp("2026-05-15", ref, later),
              _stamp("2026-06-01", moved, later)]
    start = began(stamps, ref)
    assert (start.day, start.value, start.value_day) == (dt.date(2026, 5, 1), first, dt.date(2026, 5, 8))
    assert start.since == dt.date(2026, 5, 8)  # what the first value held is the beginning, not progress
    assert began(stamps, moved).day == dt.date(2026, 6, 1)  # other arguments begin anew
    assert began(stamps, {"measure": "body_weight"}) is None


def test_evidence_from_before_the_goal_says_nothing_of_the_time_since(db_session):
    """A goal thirty days old whose best set came before it, and a threshold tested before it."""
    began_on = TODAY - dt.timedelta(days=30)
    start = _goal_from(began_on)
    _log(db_session, began_on - dt.timedelta(days=4), _set(9))
    value = _best(db_session)
    assert evidence_day(value) == began_on - dt.timedelta(days=4)
    assert nothing_newer(value, start)
    threshold = {"measure": "threshold", "available": True, "source_date": "2026-05-01"}
    assert nothing_newer(threshold, start)
    assert not nothing_newer({**threshold, "source_date": "2026-06-10"}, start)
    # A week volume names its own week, so it has no "since".
    assert evidence_day({"measure": "week_volume", "available": True}) is None
