"""A strength session's sets and a swim's reps as one line each (WORKLOG D249, ``analytics.execution_lines``).

- **Strength:** the planned sets done, their outcomes (a skipped set counted, a set not logged not), and each
  exercise's top counted load beside the range of its top planned set, the delta to the nearer bound only when
  outside it; an exercise with no counted set (body weight) has no load.
- **Reps:** the reps done of those planned, their outcomes, the mean of each delta the comparator measured
  (distance only when nothing else was), and the fade over the reps of the most common planned distance.

Invented sets and reps.
"""

from __future__ import annotations

from traen.analytics.execution_lines import reps_line, strength_line
from traen.schemas.execution import BoutView, SetView
from traen.schemas.strength import (
    StrengthExecutionSummary,
    StrengthExerciseExecution,
    StrengthSetActual,
    StrengthSetComparison,
)


def _set(title: str, index: int, low: float | None, high: float | None, *, load: float | None = None,
         reps: int = 5, status: str = "done", outcome: str = "on_target", unit: str = "kg") -> StrengthSetComparison:
    semantics = "external" if unit in ("kg", "lb") else "bodyweight"
    actual = None
    if status is not None:
        actual = StrengthSetActual(
            block_index=0, item_index=0, set_index=index, title=title, mode="reps", load_unit=unit,
            load_semantics=semantics, side="bilateral", status=status,
            actual_reps=reps if status == "done" else None, actual_load=load if status == "done" else None)
    return StrengthSetComparison(
        block_index=0, item_index=0, set_index=index, title=title, mode="reps", target_reps_min=5,
        target_reps_max=6, target_load_min=low, target_load_max=high, load_unit=unit, load_semantics=semantics,
        side="bilateral", outcome=outcome if status is not None else "pending", actual=actual)


def _summary(*exercises: tuple[str, list[StrengthSetComparison]]) -> StrengthExecutionSummary:
    rows = [s for _, sets in exercises for s in sets if s.outcome != "extra"]
    done = [s for s in rows if s.actual is not None and s.actual.status in ("done", "as_prescribed")]
    return StrengthExecutionSummary(
        planned_set_count=len(rows), logged_set_count=len(done), statement="made-up statement",
        exercises=[StrengthExerciseExecution(block_index=0, item_index=i, title=title, sets=sets)
                   for i, (title, sets) in enumerate(exercises)])


def test_a_top_load_outside_its_range_names_the_delta_to_the_nearer_bound():
    line = strength_line(_summary(
        ("Split squat", [_set("Split squat", 1, 20, 24, load=19.5, outcome="under"),
                         _set("Split squat", 2, 20, 24, load=19.0, outcome="under")]),
        ("Hip thrust", [_set("Hip thrust", 1, 60, 70, load=72.5, outcome="over")]),
    ))
    assert line == ("3/3 sets done: 2 under, 1 over; top load Split squat 19.5 kg (plan 20-24, -0.5), "
                    "Hip thrust 72.5 kg (plan 60-70, +2.5)")


def test_the_top_load_is_read_against_the_top_planned_set_and_a_single_bound_prints_once():
    pyramid = [_set("Squat", 1, 60, 65, load=62.5), _set("Squat", 2, 70, 75, load=72.5),
               _set("Squat", 3, 80, 85, load=82.5)]
    single = [_set("Press", 1, 40, 40, load=42.5, outcome="over")]
    assert strength_line(_summary(("Squat", pyramid), ("Press", single))) == (
        "4/4 sets done: 3 on target, 1 over; top load Squat 82.5 kg (plan 80-85), Press 42.5 kg (plan 40, +2.5)")


def test_a_weight_left_to_an_exact_plan_is_the_top_load_and_a_range_names_none():
    """2026-12-25: a session ticked at its planned weights printed no top load at all."""
    ticked = [_set("Squat", 1, 80, 80, status="as_prescribed"), _set("Squat", 2, 80, 80)]
    ranged = [_set("Press", 1, 40, 45, status="as_prescribed")]
    for row in ticked:
        row.target_reps_min = row.target_reps_max = 5
    assert strength_line(_summary(("Squat", ticked), ("Press", ranged))) == (
        "3/3 sets done: 3 on target; top load Squat 80 kg (plan 80)")


def test_a_skipped_set_is_counted_a_set_not_logged_is_not_and_body_weight_has_no_load():
    sets = [_set("Push-up", 1, None, None, unit="bodyweight"),
            _set("Push-up", 2, None, None, status="skipped", outcome="skipped", unit="bodyweight"),
            _set("Push-up", 3, None, None, status=None, unit="bodyweight")]
    assert strength_line(_summary(("Push-up", sets))) == "1/3 sets done: 1 on target, 1 skipped"


def test_required_and_optional_sets_are_counted_apart_and_a_required_exercise_left_out_is_named():
    squat = [_set("Squat", n, 80, 85, load=82.5) for n in (1, 2)]
    pull_up = [_set("Pull-up", 1, None, None, status=None, unit="bodyweight")]
    bench = [_set("Bench press", 1, 60, 60, status=None)]
    summary = _summary(("Squat", squat), ("Pull-up", pull_up), ("Bench press", bench))
    for i, exercise in enumerate(summary.exercises):
        for row in exercise.sets:
            row.item_index, row.required = i, exercise.title != "Bench press"
    summary.required_set_count, summary.required_logged_count = 3, 2
    assert strength_line(summary) == (
        "2/3 required sets done, 0/1 optional: 2 on target; top load Squat 82.5 kg (plan 80-85); "
        "no set done of Pull-up")


def _rep(order: int, distance: float | None, seconds: float, outcome: str = "on_target", **deltas) -> BoutView:
    return BoutView(order=order, set_id=1, outcome=outcome, planned_distance_m=distance,
                    actual_duration_s=seconds, actual_distance_m=distance,
                    actual_avg_speed_ms=(distance or 0) / seconds or None, **deltas)


def test_every_delta_measured_is_named_and_distance_only_when_nothing_else_was():
    reps = [_rep(1, 100.0, 90, target_delta_pct=1.0, duration_delta_pct=-2.0, distance_delta_pct=0.0),
            _rep(2, 100.0, 92, outcome="under", target_delta_pct=-3.0, duration_delta_pct=0.0, distance_delta_pct=0.0)]
    sets = [SetView(set_id=1, planned_count=3, actual_count=2)]
    assert reps_line(reps, sets) == ("2/3 reps: 1 on target, 1 under; mean delta target -1.0 %, duration -1.0 %; "
                                     "fade 1:30 to 1:32 /100m, first to last 100 m rep (speed -2.2 %)")


def test_the_fade_reads_the_reps_of_the_most_common_planned_distance_and_needs_two():
    mixed = [_rep(1, 200.0, 180), _rep(2, 200.0, 184), _rep(3, 50.0, 40), _rep(4, 50.0, 41), _rep(5, 50.0, 44)]
    assert reps_line(mixed, []).endswith("fade 1:20 to 1:28 /100m, first to last 50 m rep (speed -9.1 %)")
    assert "fade" not in reps_line([_rep(1, 100.0, 90), _rep(2, None, 60, outcome="missed")], [])
    assert reps_line([_rep(1, 100.0, 90), _rep(2, None, 60, outcome="missed")], []).startswith(
        "1/2 reps: 1 on target, 1 missed")
