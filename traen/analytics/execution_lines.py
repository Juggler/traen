"""A strength session's sets as one line, in its key-part facts (``analytics.key_part``).

A strength session's every set (planned row beside logged actual) made most of ``week_review(detail=true)``
(WORKLOG D249), where the line below now stands. The full sets stay where one session is read
(``activity_detail``'s ``strength_sets``) and on the dashboard, which reads ``SessionExecutionReport`` itself.

- :func:`strength_line`: the planned sets done, the required and the optional apart, their outcomes, any
  required exercise with no set done, and each exercise's top load beside
  the top planned set's range, the delta to the nearer bound only when outside it (``plan 20-24,
  -0.5``). The top set is :func:`traen.analytics.strength_execution.top_set` over ``counted_sets``,
  the one rule the session view and the progression chart read.
Facts only, in the comparison's own outcome words; the line judges no session.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable

from traen.analytics.strength_execution import counted_sets, set_as_done, top_set
from traen.schemas.strength import (
    PERFORMED,
    StrengthExecutionSummary,
    StrengthExerciseExecution,
    StrengthSetComparison,
)

#: The order a set's outcomes (``StrengthSetOutcome``) are counted in.
OUTCOME_ORDER = ("on_target", "under", "over", "adjusted", "skipped", "extra")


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
