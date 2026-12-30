"""Planned-vs-performed strength comparison and progression-safe metrics.

Set outcomes are descriptive, not a readiness or injury verdict. Session RPE
remains the internal-load input; volume-load and top-set tuples stay scoped to
the same stable exercise and load unit.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any, NamedTuple

from pydantic import ValidationError

from traen.plan.schema import PlannedSession
from traen.schemas.strength import (
    PERFORMED,
    StrengthExecutionSummary,
    StrengthExerciseExecution,
    StrengthSetActual,
    StrengthSetComparison,
    StrengthSetEffort,
    StrengthSetOutcome,
    valid_actuals,
)


def exercise_identity(
    program_exercise_id: str | None,
    prescription_id: str | None,
) -> str | None:
    """Namespaced stable identity; free-text titles are intentionally excluded."""
    if program_exercise_id:
        return f"program:{program_exercise_id}"
    if prescription_id:
        return f"prescription:{prescription_id}"
    return None


class LoggedSet(NamedTuple):
    """One logged set as it was done (:func:`set_as_done`), its planned set (None for a set beyond the plan, or
    a log of no planned session) and the outcome against it (None without a planned session)."""

    done: StrengthSetActual
    target: StrengthSetComparison | None
    outcome: StrengthSetOutcome | None
    #: Whether any reps, seconds or load of ``done`` is its planned set's.
    from_plan: bool


def counted_sets(sets: Iterable[LoggedSet]) -> tuple[list[StrengthSetActual], str] | None:
    """The sets one exercise's volume load and top set are read from, with their unit: performed
    (ticked sets included), of at least one rep, with an external load in kg or lb, all in one
    unit. None when no set qualifies, when the qualifying sets mix kg and lb, and when a set done
    at an unknown load or reps was planned heavier than all of them: ticked warm-ups before main
    sets ticked against a range are not the exercise's top set.

    THE one rule for the session view (:func:`build_strength_execution`), the week review's line
    (``execution_lines``) and the progression chart (``strength_progression``), so one session reads
    the same in all three (E-S297)."""
    lifted = [value for value in sets
              if value.done.status in PERFORMED and value.done.mode == "reps"
              and value.done.load_unit in {"kg", "lb"} and value.done.load_semantics == "external"]
    counted = [value.done for value in lifted if value.done.actual_reps and value.done.actual_load is not None]
    units = {value.load_unit for value in counted}
    if len(units) != 1:
        return None
    heaviest = max(value.actual_load or 0 for value in counted)
    unknown = (value.target for value in lifted
               if value.target is not None and None in (value.done.actual_reps, value.done.actual_load))
    if any((target.target_load_min or target.target_load_max or 0) > heaviest for target in unknown):
        return None
    return counted, units.pop()


def volume_load(sets: Iterable[StrengthSetActual]) -> float:
    """Reps x load summed over :func:`counted_sets`' sets, an each-side set's reps counted for
    both sides, to 0.1."""
    volume = sum(
        (value.actual_reps or 0) * (2 if value.side == "each_side" else 1) * (value.actual_load or 0)
        for value in sets
    )
    return round(volume, 1)


def top_set(sets: Sequence[StrengthSetActual]) -> StrengthSetActual:
    """The heaviest of :func:`counted_sets`' sets, more reps breaking a tie (the first such set on
    a full tie)."""
    return max(sets, key=lambda value: (value.actual_load or 0, value.actual_reps or 0))


def _load_semantics(load: dict[str, Any]) -> str:
    mode = load.get("mode") or "bodyweight"
    if mode in {"kg", "lb"}:
        return "external"
    if mode == "assisted":
        return "assistance"
    if load.get("min") is not None or load.get("max") is not None:
        return "added_to_bodyweight"
    return "bodyweight"


def _effort_target(effort: dict[str, Any]) -> StrengthSetEffort | None:
    """Return a single exact target only; ranges must not be collapsed."""
    if not effort or effort.get("min") is None or effort.get("min") != effort.get("max"):
        return None
    try:
        return StrengthSetEffort(mode=effort["mode"], value=effort["min"])
    except (KeyError, ValidationError):
        # Plan effort targets predate capture-scale constraints. A display
        # projection must degrade gracefully, never 500 the whole plan.
        return None


def _reps_left_range(effort: dict[str, Any]) -> tuple[float, float] | None:
    """A planned effort's bounds as reps left, low then high; one bound alone stands for both."""
    bounds = [float(b) for b in (effort.get("min"), effort.get("max")) if b is not None]
    if not bounds:
        return None
    left = sorted(max(0.0, 10 - b) if effort["mode"] == "rpe" else max(0.0, b) for b in bounds)
    return left[0], left[-1]


def _reps_left_target(effort: dict[str, Any]) -> float | None:
    """The middle of :func:`_reps_left_range`."""
    bounds = _reps_left_range(effort)
    return sum(bounds) / 2 if bounds is not None else None


def build_planned_strength_rows(session: PlannedSession) -> list[StrengthSetComparison]:
    dump = session.prescription.model_dump(mode="json")
    rows: list[StrengthSetComparison] = []
    for block_index, block in enumerate(dump.get("blocks") or []):
        for item_index, item in enumerate(block.get("items") or []):
            dose = item.get("dose") or {}
            if item.get("type") != "exercise" or not dose.get("sets"):
                continue
            load = item.get("load_prescription") or {"mode": "bodyweight"}
            reps = dose.get("reps") or {}
            for set_index in range(1, int(dose["sets"]) + 1):
                rows.append(StrengthSetComparison(
                    block_index=block_index,
                    item_index=item_index,
                    set_index=set_index,
                    title=item.get("title") or "Exercise",
                    program_exercise_id=item.get("program_exercise_id"),
                    prescription_id=item.get("prescription_id"),
                    mode=dose.get("mode") or "reps",
                    target_reps_min=reps.get("min"),
                    target_reps_max=reps.get("max"),
                    target_seconds=dose.get("seconds"),
                    target_load_min=load.get("min"),
                    target_load_max=load.get("max"),
                    load_unit=load.get("mode") or "bodyweight",
                    load_semantics=_load_semantics(load),
                    side=dose.get("side") or "bilateral",
                    required=item.get("priority") != "nice_to_have",
                    target_effort=_effort_target(item.get("effort_target") or {}),
                    target_reps_left=_reps_left_target(item.get("effort_target") or {}),
                    target_reps_left_range=_reps_left_range(item.get("effort_target") or {}),
                ))
    return rows


def _direction(value: float | None, low: float | None, high: float | None) -> int:
    if value is None or (low is None and high is None):
        return 0
    if low is not None and value < low:
        return -1
    if high is not None and value > high:
        return 1
    return 0


def _outcome(row: StrengthSetComparison, actual: StrengthSetActual) -> StrengthSetOutcome:
    if actual.status == "skipped":
        return "skipped"
    if actual.status == "as_prescribed":
        return "on_target"
    dose_direction = _direction(
        float(actual.actual_reps) if actual.actual_reps is not None else actual.actual_seconds,
        float(row.target_reps_min) if row.mode == "reps" and row.target_reps_min is not None else row.target_seconds,
        float(row.target_reps_max) if row.mode == "reps" and row.target_reps_max is not None else row.target_seconds,
    )
    load_direction = _direction(actual.actual_load, row.target_load_min, row.target_load_max)
    if row.load_semantics == "assistance":
        # Assistance is subtracted from the load: more help is an easier set, so 35 kg of
        # it against 20-25 kg prescribed is UNDER the prescription, and 10 kg is over it
        # (the pipeline bug hunt's BH-16; the kilograms the athlete logs are the help).
        load_direction = -load_direction
    directions = {d for d in (dose_direction, load_direction) if d}
    if not directions:
        return "on_target"
    if len(directions) > 1:
        return "adjusted"
    return "under" if -1 in directions else "over"


def _same_measurement(row: StrengthSetComparison, actual: StrengthSetActual) -> bool:
    planned_identity = exercise_identity(row.program_exercise_id, row.prescription_id)
    actual_identity = exercise_identity(actual.program_exercise_id, actual.prescription_id)
    if planned_identity is not None or actual_identity is not None:
        identity_matches = planned_identity is not None and planned_identity == actual_identity
    else:
        identity_matches = row.title == actual.title
    return (
        identity_matches
        and row.mode == actual.mode
        and row.load_unit == actual.load_unit
        and row.load_semantics == actual.load_semantics
        and row.side == actual.side
    )


def exact_value(low: float | None, high: float | None) -> float | None:
    """A planned range's one value when it names one (low equals high), else None: never collapsed."""
    return low if low is not None and low == high else None


def set_as_done(row: StrengthSetComparison) -> LoggedSet | None:
    """The logged set of ``row`` with what its log left to the plan filled in: THE one rule for every reader of
    what was lifted (E-S297). None when the set is not logged.

    A set ticked as prescribed takes its planned set's reps (or seconds) and load; a done set whose load was
    left empty takes the planned load, which is what leaving it empty means (the athlete's word, 2026-12-25;
    WORKLOG D317). Only an exact planned value fills: a range, or a single bound, stays unknown. Filled on
    read, so the stored log keeps what the athlete entered; ``done`` keeps the log's ``status``."""
    actual = row.actual
    if actual is None:
        return None
    filled: dict[str, float | None] = {}
    if actual.status in PERFORMED and actual.actual_load is None:
        filled["actual_load"] = exact_value(row.target_load_min, row.target_load_max)
    if actual.status == "as_prescribed" and row.mode == "reps":
        filled["actual_reps"] = exact_value(row.target_reps_min, row.target_reps_max)
    elif actual.status == "as_prescribed":
        filled["actual_seconds"] = row.target_seconds
    done = actual.model_copy(update=filled)
    return LoggedSet(done, row if row.outcome != "extra" else None, row.outcome, done != actual)


def logged_sets(session: PlannedSession | None, raw_actuals: list[dict[str, Any]] | None) -> list[LoggedSet]:
    """A stored set log in its plan coordinates' order, each set as it was done beside its planned set.
    ``session`` is the strength session the activity completed, None when it completed none."""
    execution = build_strength_execution(session, raw_actuals) if session is not None else None
    sets = [LoggedSet(actual, None, None, False) for actual in valid_actuals(raw_actuals)] if execution is None else [
        logged for exercise in execution.exercises for row in exercise.sets if (logged := set_as_done(row)) is not None]
    return sorted(sets, key=lambda value: (value.done.block_index, value.done.item_index, value.done.set_index))


def _top_set_label(sets: list[StrengthSetActual], unit: str) -> str:
    top = top_set(sets)
    effort = ""
    if top.actual_effort:
        effort = f" @ {top.actual_effort.value:g} {top.actual_effort.mode.upper()}"
    side = "/side" if top.side == "each_side" else ""
    return f"{top.actual_load:g} {unit} × {top.actual_reps}{side}{effort}"


def build_strength_execution(
    session: PlannedSession,
    raw_actuals: list[dict[str, Any]] | None,
    *,
    duration_minutes: int | None = None,
    session_rpe: int | None = None,
    feel: int | None = None,
    notes: str | None = None,
) -> StrengthExecutionSummary | None:
    """Join actuals to current plan coordinates; retain unknown coordinates as extras."""
    if session.sport != "strength" or not raw_actuals:
        return None
    actuals = valid_actuals(raw_actuals)
    by_key = {(a.block_index, a.item_index, a.set_index): a for a in actuals}
    planned = build_planned_strength_rows(session)
    comparisons: list[StrengthSetComparison] = []
    # A set logged where the plan holds its own exercise belongs there, and is an extra when it is beyond the
    # planned sets: only one logged elsewhere may match by identity, or a warm-up not logged would take a main
    # set of the same exercise.
    home = {(row.block_index, row.item_index): row for row in planned}
    strays = [a for a in actuals if (row := home.get((a.block_index, a.item_index))) is None
              or not _same_measurement(row, a)]
    used: set[tuple[int, int, int]] = set()
    for row in planned:
        actual = by_key.get((row.block_index, row.item_index, row.set_index))
        if actual is None or not _same_measurement(row, actual):
            # A plan edit can rename or reorder an exercise after capture. The
            # stable identity + within-exercise set number remains authoritative.
            actual = next(
                (
                    candidate for candidate in strays
                    if (candidate.block_index, candidate.item_index, candidate.set_index) not in used
                    and candidate.set_index == row.set_index
                    and _same_measurement(row, candidate)
                ),
                None,
            )
        if actual is not None:
            used.add((actual.block_index, actual.item_index, actual.set_index))
            row = row.model_copy(update={"actual": actual, "outcome": _outcome(row, actual)})
        comparisons.append(row)
    for actual in actuals:
        key = (actual.block_index, actual.item_index, actual.set_index)
        if key in used:
            continue
        comparisons.append(StrengthSetComparison(
            block_index=actual.block_index,
            item_index=actual.item_index,
            set_index=actual.set_index,
            title=actual.title,
            program_exercise_id=actual.program_exercise_id,
            prescription_id=actual.prescription_id,
            mode=actual.mode,
            load_unit=actual.load_unit,
            load_semantics=actual.load_semantics,
            side=actual.side,
            outcome="extra",
            actual=actual,
        ))

    grouped: dict[str, list[StrengthSetComparison]] = defaultdict(list)
    for row in comparisons:
        identity = exercise_identity(row.program_exercise_id, row.prescription_id)
        grouped[identity or f"title:{row.title}"].append(row)
    exercises: list[StrengthExerciseExecution] = []
    ordered_groups = sorted(
        grouped.values(),
        key=lambda rows: min((row.block_index, row.item_index) for row in rows),
    )
    for rows in ordered_groups:
        executed = [logged for r in rows if (logged := set_as_done(r)) is not None]
        performed = [value for value in executed if value.done.status in PERFORMED]
        counted = counted_sets(executed)
        first = next((row for row in rows if row.outcome != "extra"), rows[0])
        exercises.append(StrengthExerciseExecution(
            block_index=first.block_index,
            item_index=first.item_index,
            title=first.title,
            program_exercise_id=first.program_exercise_id,
            prescription_id=first.prescription_id,
            planned_set_count=sum(1 for r in rows if r.outcome != "extra"),
            logged_set_count=len(performed),
            on_target_count=sum(r.outcome == "on_target" for r in rows),
            skipped_count=sum(r.outcome == "skipped" for r in rows),
            volume_load=volume_load(counted[0]) if counted else None,
            load_unit=counted[1] if counted else None,
            top_set_label=_top_set_label(*counted) if counted else None,
            sets=rows,
        ))

    performed = [
        row for row in comparisons
        if row.outcome != "extra" and row.actual is not None
        and row.actual.status in PERFORMED
    ]
    extras = [
        row for row in comparisons
        if row.outcome == "extra" and row.actual is not None
        and row.actual.status in PERFORMED
    ]
    on_target = sum(row.outcome == "on_target" for row in performed)
    skipped = sum(row.outcome == "skipped" for row in comparisons)
    required = sum(row.required for row in planned)
    required_done = sum(row.required for row in performed)
    if 0 < required < len(planned):
        statement = (f"Completed {required_done} of {required} required sets and {len(performed) - required_done} of "
                     f"{len(planned) - required} optional")
    else:
        statement = f"Completed {len(performed)} of {len(planned)} planned sets"
    details: list[str] = []
    if performed:
        details.append(f"{on_target} at target")
    if skipped:
        details.append(f"{skipped} skipped")
    if extras:
        details.append(f"{len(extras)} extra recorded")
    if details:
        statement += f" — {', '.join(details)}"
    statement += "."
    return StrengthExecutionSummary(
        planned_set_count=len(planned),
        logged_set_count=len(performed),
        required_set_count=required,
        required_logged_count=required_done,
        as_prescribed_count=sum(r.actual.status == "as_prescribed" for r in performed),
        exact_set_count=sum(r.actual.status == "done" for r in performed),
        skipped_count=skipped,
        on_target_count=on_target,
        duration_minutes=duration_minutes,
        session_rpe=session_rpe,
        feel=feel,
        notes=notes,
        statement=statement,
        exercises=exercises,
    )
