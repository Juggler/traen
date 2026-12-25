"""Logged sessions grouped into exercises (``traen.analytics.strength_history``). Invented lifts only."""

from __future__ import annotations

import datetime as dt

import pytest

from traen.analytics.strength_execution import LoggedSet
from traen.analytics.strength_history import ExerciseHistory, StrengthLog, exercise_histories
from traen.schemas.strength import StrengthSetActual

DAY = dt.date(2026, 3, 2)


def _set(load: float, reps: int = 5, *, left: float | None = 2, title: str = "Back squat", unit: str = "kg",
         exercise: str | None = "back-squat", status: str = "done") -> LoggedSet:
    done = StrengthSetActual(
        block_index=0, item_index=0, set_index=1, title=title, program_exercise_id=exercise, mode="reps",
        load_unit=unit, load_semantics="external", side="bilateral", status="done", actual_reps=reps, actual_load=load,
        actual_effort=None if left is None else {"mode": "rir", "value": left})
    return LoggedSet(done.model_copy(update={"status": status}), None, None, False)


def _histories(*days: tuple[int, list[LoggedSet]]) -> list[ExerciseHistory]:
    return exercise_histories([StrengthLog(DAY + dt.timedelta(days=n), f"key-{i}", None, sets)
                               for i, (n, sets) in enumerate(days)])


def test_an_exercise_is_read_in_the_unit_last_used():
    """225 lb is 102.1 kg, so it stays the best and the test beside a later 80 kg."""
    (history,) = _histories((0, [_set(225, 1, left=0, unit="lb")]), (30, [_set(80)]))
    assert history.unit == "kg"
    day, best = history.best
    assert (day, best.actual_load, best.load_unit) == (DAY, 102.1, "kg")
    assert history.tested.load == 102.1
    (history,) = _histories((0, [_set(100)]), (7, [_set(225, unit="lb")]))
    assert [value.done.actual_load for day in history.days for value in day.sets] == [220.5, 225]


def test_two_sessions_of_one_day_are_two_sessions_and_one_piece_of_evidence():
    (history,) = _histories((0, [_set(90)]), (0, [_set(80)]))
    assert [day.log.activity_key for day in history.days] == ["key-0", "key-1"]
    assert [evidence.load for evidence in history.evidence] == [90]


def test_a_skipped_set_was_not_done():
    assert _histories((0, [_set(80, status="skipped")])) == []


def test_a_name_without_an_id_is_one_exercise_however_it_is_typed():
    histories = _histories((0, [_set(80, title="Back  Squat", exercise=None)]),
                           (7, [_set(82.5, title="back squat", exercise=None)]))
    assert [(h.exercise_id, h.title, len(h.days)) for h in histories] == [(None, "back squat", 2)]


def test_a_warm_up_under_the_exercises_own_id_neither_names_it_nor_speaks_for_it():
    (history,) = _histories((0, [_set(40, left=4, title="Back squat, warm-up"), _set(80)]))
    assert (history.title, history.kind.warm_up) == ("Back squat", False)
    assert [evidence.load for evidence in history.evidence] == [80]


def test_a_lift_the_curve_does_not_cover_keeps_its_best_set_and_has_no_estimate():
    (history,) = _histories((0, [_set(24, 8, title="Split squat", exercise="split-squat")]))
    assert history.best[1].actual_load == 24
    assert history.estimate(DAY) is None


def test_an_estimate_ends_a_year_after_the_last_set_that_said_something():
    (history,) = _histories((0, [_set(80)]))
    assert history.estimate(DAY + dt.timedelta(days=365)) is not None
    assert history.estimate(DAY + dt.timedelta(days=366)) is None


@pytest.mark.parametrize("later", [30, 700])
def test_a_test_stays_the_last_test_whenever_it_was(later):
    (history,) = _histories((0, [_set(100, 1, left=0)]), (later, [_set(80)]))
    assert history.tested.load == 100
