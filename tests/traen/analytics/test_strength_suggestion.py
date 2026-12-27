"""What a set's form starts from (``traen.analytics.strength_suggestion``, E-S309). Invented lifts only."""

from __future__ import annotations

import datetime as dt

import pytest

from traen.analytics.strength_execution import LoggedSet
from traen.analytics.strength_history import StrengthLog
from traen.analytics.strength_suggestion import last_time, set_starts
from traen.schemas.strength import StrengthSetActual, StrengthSetComparison

DAY = dt.date(2026, 3, 30)
SEMANTICS = {"kg": "external", "bodyweight": "bodyweight", "assisted": "assistance"}


def _plan(reps: tuple | None, load: tuple | None, *, sets: int = 1, unit: str = "kg", title: str = "Back squat",
          slot: str | None = "lower-a-squat", seconds: float | None = None) -> list[StrengthSetComparison]:
    few, many = reps or (None, None)
    low, high = load or (None, None)
    return [StrengthSetComparison(
        block_index=0, item_index=0, set_index=n, title=title, program_exercise_id="back-squat", prescription_id=slot,
        mode="time" if seconds else "reps", target_reps_min=few, target_reps_max=many, target_seconds=seconds,
        target_load_min=low, target_load_max=high, load_unit=unit, load_semantics=SEMANTICS[unit], side="bilateral",
    ) for n in range(1, sets + 1)]


def _done(set_index: int, load: float | None, reps: int | None, *, unit: str = "kg", title: str = "Back squat",
          slot: str | None = "lower-a-squat", item: int = 0, status: str = "done") -> LoggedSet:
    done = StrengthSetActual(
        block_index=0, item_index=item, set_index=set_index, title=title, program_exercise_id="back-squat",
        prescription_id=slot, mode="reps", load_unit=unit, load_semantics=SEMANTICS[unit], side="bilateral",
        status="done", actual_reps=1, actual_load=None)
    return LoggedSet(done.model_copy(update={"actual_reps": reps, "actual_load": load, "status": status}),
                     None, None, False)


def _log(days_ago: int, *sets: LoggedSet, session: str = "s_earlier") -> StrengthLog:
    return StrengthLog(DAY - dt.timedelta(days=days_ago), f"key-{days_ago}", session, list(sets))


def _starts(rows, *logs) -> list[tuple]:
    last = last_time(sorted(logs, key=lambda log: log.day), rows, before=DAY, session_id="s_today")
    return [(start.load, start.reps) for start in set_starts(rows, last, day=DAY)]


def test_an_exact_target_is_offered_as_it_stands():
    """The plan leads: last time's heavier set is shown beside the form, never put in it."""
    assert _starts(_plan((5, 5), (80, 80), sets=2), _log(7, _done(1, 85, 6))) == [(80, 5), (80, 5)]


@pytest.mark.parametrize(("reps", "load", "unit", "start"), [
    ((3, 5), (40, 60), "kg", (40, 5)),  # a load range: the easiest load, where the most reps belong
    ((6, 8), (32, 32), "kg", (32, 6)),  # a fixed load: the fewest reps, or the tap reads as progress
    ((5, 8), None, "bodyweight", (None, 5)),
    ((6, 6), (20, 30), "assisted", (30, 6)),  # the most help is the easiest
    ((5, None), (40, None), "kg", (None, None)),  # a bound the plan leaves out is never invented
])
def test_with_no_last_time_the_easier_set_is_offered(reps, load, unit, start):
    assert _starts(_plan(reps, load, unit=unit)) == [start]


def test_a_warm_up_written_as_one_row_climbs_through_its_range():
    warm = _plan((3, 5), (40, 90), sets=3, title="Back squat, warm-up sets")
    assert _starts(warm) == [(40, 5), (65, 4), (90, 3)]
    helped = _plan((3, 5), (20, 30), sets=2, unit="assisted", title="Pull-up, warm-up sets")
    assert _starts(helped) == [(30, 5), (20, 3)]


def test_inside_a_range_the_same_set_of_last_time_is_offered_again():
    """A set beyond last time's starts from its last."""
    rows = _plan((8, 12), (20, 30), sets=3)
    assert _starts(rows, _log(7, _done(1, 25, 12), _done(2, 27.5, 14))) == [(25, 12), (27.5, 12), (27.5, 12)]


@pytest.mark.parametrize("past", [
    _log(7, _done(1, 60, 1)),  # reps under today's fewest: never 60 kg for 3, a set they failed
    _log(7, _done(1, 65, 4)),  # a load outside today's range
    _log(7, _done(1, 60, 0)),  # a miss
    _log(22, _done(1, 50, 5)),  # more than three weeks ago
    _log(7, _done(1, None, None, status="as_prescribed")),  # ticked against a range: nothing is known of it
    _log(7, _done(1, 50, 5, status="skipped")),
    _log(0, _done(1, 50, 5)),  # the session's own day is not last time
    _log(7, _done(1, 50, 5), session="s_today"),  # nor is its own log, moved to another day
])
def test_a_last_time_that_does_not_fit_leaves_the_plans_own(past):
    assert _starts(_plan((3, 5), (40, 60)), past) == [(40, 5)]


def test_the_oldest_day_a_last_time_is_offered_from():
    assert _starts(_plan((3, 5), (40, 60)), _log(21, _done(1, 50, 5))) == [(50, 5)]


def test_a_missed_set_is_not_offered_as_done():
    """The third set was missed, and read as if last time ended at the second: it was offered 55 kg for 3 again."""
    rows = _plan((3, 5), (40, 60), sets=3)
    log = _log(7, _done(1, 55, 3), _done(2, 55, 3), _done(3, 55, 0))
    assert _starts(rows, log) == [(55, 3), (55, 3), (40, 5)]
    assert [one.actual_reps for one in last_time([log], rows, before=DAY, session_id=None).sets] == [3, 3, 0]


@pytest.mark.parametrize("newest", [_done(1, 60, 0), _done(1, None, None, status="as_prescribed")])
def test_last_time_is_the_newest_day_whatever_it_says(newest):
    """A day of misses, or one ticked against a range, was passed over, and an older day read as last time."""
    logs = [_log(14, _done(1, 50, 5)), _log(7, newest)]
    assert last_time(logs, _plan((3, 5), (40, 60)), before=DAY, session_id=None).day == DAY - dt.timedelta(days=7)


def test_a_warm_up_and_its_lift_share_an_id_and_never_each_others_last_time():
    """A new plan's slot falls back to the exercise, a warm-up to a warm-up."""
    log = _log(7, _done(1, 50, 5, title="Back squat, warm-up", slot="old-warm"), _done(1, 80, 5, slot="old", item=1),
               _done(2, 82.5, 5, slot="old", item=1))
    assert _starts(_plan((3, 5), (40, 90), slot="new"), log) == [(80, 5)]
    assert _starts(_plan((3, 5), (40, 90), slot="new", title="Back squat, warm-up"), log) == [(50, 5)]


def test_the_same_slot_comes_before_the_same_exercise():
    log = _log(7, _done(1, 60, 5, slot="other"), _done(1, 70, 5, item=1))
    assert _starts(_plan((3, 5), (40, 90)), log) == [(70, 5)]


def test_a_timed_set_starts_from_its_planned_seconds():
    (start,) = set_starts(_plan(None, None, unit="bodyweight", seconds=40), None, day=DAY)
    assert (start.seconds, start.reps, start.load) == (40, None, None)


@pytest.mark.parametrize(("held", "load"), [(40, 20), (15, 10)])
def test_a_load_not_held_for_the_planned_seconds_is_not_offered_again(held, load):
    timed = _done(1, 20, None)
    log = _log(7, timed._replace(done=timed.done.model_copy(update={"mode": "time", "actual_seconds": held})))
    rows = _plan(None, (10, 20), seconds=40)
    (start,) = set_starts(rows, last_time([log], rows, before=DAY, session_id=None), day=DAY)
    assert (start.load, start.seconds) == (load, 40)


def test_an_item_with_no_planned_set_has_no_start():
    assert set_starts([], None, day=DAY) == []
