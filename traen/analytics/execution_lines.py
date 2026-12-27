"""A strength session's sets and a swim's reps as one line each, for ``week_review(detail=true)``.

``execution.with_execution_detail`` lays the week's execution report over its planned sessions; a
strength session's every set (planned row beside logged actual) and a swim's every rep made most of
that read (WORKLOG D249). There each becomes the one line below. The full sets stay where one session
is read: ``activity_detail`` (``strength_sets``, ``interval_adherence``) and ``session_structure``.
The dashboard reads ``SessionExecutionReport`` itself and keeps every set.

- :func:`strength_line`: the planned sets done, the required and the optional apart, their outcomes, any
  required exercise with no set done, and each exercise's top load beside
  the top planned set's range, the delta to the nearer bound only when outside it (``plan 20-24,
  -0.5``). The top set is :func:`traen.analytics.strength_execution.top_set` over ``counted_sets``,
  the one rule the session view and the progression chart read.
- :func:`reps_line`: the reps done of those planned, their outcomes, the mean delta of each kind the
  comparator measured, and the fade: the speed change from the first rep to the last, the definition
  ``transformers.interval_analytics`` stores per set (``fade_pct``), read over the reps of the most
  common planned distance so a set of 200s and 50s is not read as one fade.

Facts only, in the comparator's own outcome words; neither line judges the session.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable

from traen.analytics.strength_execution import counted_sets, set_as_done, top_set
from traen.clock_text import clock_text
from traen.schemas.execution import BoutView, SetView
from traen.schemas.strength import (
    PERFORMED,
    StrengthExecutionSummary,
    StrengthExerciseExecution,
    StrengthSetComparison,
)

#: The order outcomes are counted in, across both lines: a strength set's
#: (``StrengthSetOutcome``) and a rep's (``BoutView.outcome``).
OUTCOME_ORDER = ("on_target", "under", "over", "adjusted", "missed", "skipped", "not_reached", "extra")
#: The comparator's per-rep deltas, in the order a line names them. Distance is named only when
#: nothing else was measured: a pool's reps are counted in lengths, so it is all but always 0.
_DELTAS = (("target", "target_delta_pct"), ("duration", "duration_delta_pct"))


def _outcomes(outcomes: Iterable[str]) -> str:
    counts = Counter(outcomes)
    return ", ".join(f"{counts[o]} {o.replace('_', ' ')}" for o in OUTCOME_ORDER if counts[o])


def _kg(value: float) -> str:
    return f"{value:g}"


def _top_load(exercise: StrengthExerciseExecution) -> str | None:
    """``Back squat 82.5 kg (plan 80-85)``, or ``Split squat 19.5 kg (plan 20-24, -0.5)`` outside
    the range. None for an exercise with no counted set or no planned load in that unit."""
    counted = counted_sets(logged for s in exercise.sets if (logged := set_as_done(s)) is not None)
    if counted is None:
        return None
    sets, unit = counted
    top = top_set(sets).actual_load
    planned = [
        (s.target_load_min, s.target_load_max) for s in exercise.sets
        if s.outcome != "extra" and s.load_unit == unit
        and (s.target_load_min is not None or s.target_load_max is not None)
    ]
    if top is None or not planned:
        return None
    low, high = max(planned, key=lambda bounds: max(b for b in bounds if b is not None))
    plan = "-".join(_kg(b) for b in dict.fromkeys(b for b in (low, high) if b is not None))
    delta = (top - low if low is not None and top < low
             else top - high if high is not None and top > high else None)
    return f"{exercise.title} {_kg(top)} {unit} (plan {plan}{f', {delta:+g}' if delta else ''})"


def strength_line(summary: StrengthExecutionSummary) -> str:
    """``13/13 sets done: 12 on target, 1 under; top load Back squat 82.5 kg (plan 80-85), ...``. With optional
    exercises, ``8/8 required sets done, 0/4 optional: ...``; a required exercise with no set done is named."""
    rows = [s for e in summary.exercises for s in e.sets]
    done = [s.outcome for s in rows if s.actual is not None and s.actual.status in PERFORMED]
    skipped = [s.outcome for s in rows if s.outcome == "skipped"]
    (count, planned), (extra_done, extra) = summary.judged, summary.optional
    line = f"{count}/{planned} {'required ' if extra else ''}sets done"
    if extra:
        line += f", {extra_done}/{extra} optional"
    if outcomes := _outcomes(done + skipped):
        line += f": {outcomes}"
    loads = [text for e in summary.exercises if (text := _top_load(e)) is not None]
    if loads:
        line += f"; top load {', '.join(loads)}"
    items: dict[tuple[int, int], list[StrengthSetComparison]] = defaultdict(list)
    for s in rows:
        if s.required and s.outcome != "extra":
            items[s.block_index, s.item_index].append(s)
    left_out = [sets[0].title for sets in items.values()
                if not any(s.actual is not None and s.actual.status in PERFORMED for s in sets)]
    return line + (f"; no set done of {', '.join(left_out)}" if left_out else "")


def _fade(bouts: list[BoutView]) -> str | None:
    """``fade 1:28 to 1:43 /100m, first to last 100 m rep (speed -14.6 %)``: None under two reps
    with a speed."""
    timed = [b for b in bouts if b.actual_avg_speed_ms]
    distances = Counter(b.planned_distance_m for b in timed if b.planned_distance_m)
    common = distances.most_common(1)[0][0] if distances else None
    reps = [b for b in timed if common is None or b.planned_distance_m == common]
    if len(reps) < 2:
        return None
    first, last = reps[0].actual_avg_speed_ms, reps[-1].actual_avg_speed_ms
    of = f"{common:g} m rep" if common else "rep"
    return (f"fade {clock_text(100.0 / first)} to {clock_text(100.0 / last)} /100m, first to last {of} "
            f"(speed {100.0 * (last - first) / first:+.1f} %)")


def reps_line(bouts: list[BoutView], sets: list[SetView]) -> str:
    """``16/16 reps: 16 on target; mean distance delta +0.0 %; fade 1:28 to 1:43 /100m, ...``."""
    planned = sum(s.planned_count for s in sets) or sum(b.outcome != "extra" for b in bouts)
    done = sum(s.actual_count for s in sets) if sets else sum(b.outcome not in ("missed", "not_reached")
                                                                for b in bouts)
    parts = [f"{done}/{planned} reps" + (f": {o}" if (o := _outcomes(b.outcome for b in bouts)) else "")]
    deltas = [(name, [getattr(b, field) for b in bouts if getattr(b, field) is not None])
              for name, field in _DELTAS]
    measured = [(name, values) for name, values in deltas if values] or [
        ("distance", [b.distance_delta_pct for b in bouts if b.distance_delta_pct is not None])]
    if means := [f"{name} {sum(values) / len(values):+.1f} %" for name, values in measured if values]:
        parts.append("mean delta " + ", ".join(means))
    if (fade := _fade(bouts)) is not None:
        parts.append(fade)
    return "; ".join(parts)
