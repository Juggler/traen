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


def counted_sets(sets: Iterable[StrengthSetActual]) -> tuple[list[StrengthSetActual], str] | None:
    """The sets one exercise's volume load and top set are read from, with their unit: performed
    (ticked sets included), counted in reps, with reps and an external load in kg or lb, all in one
    unit. None when no set qualifies or the qualifying sets mix kg and lb.

    THE one rule for the session view (:func:`build_strength_execution`) and the progression chart
    (``strength_progression``), so one session's volume reads the same in both. Handed
    the sets as they were done (:func:`set_as_done`), never as logged: a ticked set
    holds no numbers of its own."""
    eligible = [
        value for value in sets
        if value.status in PERFORMED and value.mode == "reps"
        and value.actual_reps is not None and value.actual_load is not None
        and value.load_unit in {"kg", "lb"} and value.load_semantics == "external"
    ]
    units = {value.load_unit for value in eligible}
    if len(units) != 1:
        return None
    return eligible, units.pop()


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
                    target_effort=_effort_target(item.get("effort_target") or {}),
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


class LoggedSet(NamedTuple):
    """One logged set as it was done (:func:`set_as_done`), its planned set (None for a set beyond the plan, or
    a log of no planned session) and the outcome against it (None without a planned session)."""

    done: StrengthSetActual
    target: StrengthSetComparison | None
    outcome: StrengthSetOutcome | None
    #: Whether any reps, seconds or load it holds is the planned set's value: all of a ticked set's, and the
    #: load of a done set that left it empty.
    from_plan: bool


def exact_value(low: float | None, high: float | None) -> float | None:
    """A planned range's one value when it names one (low equals high), else None: never collapsed."""
    return low if low is not None and low == high else None


def set_as_done(row: StrengthSetComparison) -> StrengthSetActual | None:
    """The logged set with what its log left to the plan filled in: THE one rule for every reader of what
    was lifted (E-S297).

    A set ticked as prescribed takes its planned set's reps, seconds and load; a done set whose load was
    left empty takes the planned load, which is what leaving it empty means (the athlete's word, 2026-12-25;
    WORKLOG D317). Only an exact planned value fills: a range stays unknown. Filled on read, so the stored
    log keeps what the athlete entered; the copy keeps the log's ``status``."""
    actual = row.actual
    if actual is None or actual.status not in PERFORMED:
        return actual
    load = exact_value(row.target_load_min, row.target_load_max)
    if actual.status == "as_prescribed":
        return actual.model_copy(update={
            "actual_reps": exact_value(row.target_reps_min, row.target_reps_max),
            "actual_seconds": row.target_seconds, "actual_load": load,
        })
    return actual.model_copy(update={"actual_load": load}) if actual.actual_load is None else actual


def logged_sets(session: PlannedSession | None, raw_actuals: list[dict[str, Any]] | None) -> list[LoggedSet]:
    """A stored set log in its plan coordinates' order, each set as it was done beside its planned set.
    ``session`` is the strength session the activity completed, None when it completed none."""
    execution = build_strength_execution(session, raw_actuals) if session is not None else None
    if execution is None:
        return [LoggedSet(actual, None, None, False) for actual in sorted(valid_actuals(raw_actuals), key=_place)]
    sets = [
        LoggedSet(done, row if row.outcome != "extra" else None, row.outcome,
                  done != row.actual or (done.status == "as_prescribed" and row.outcome != "extra"))
        for exercise in execution.exercises for row in exercise.sets if (done := set_as_done(row)) is not None
    ]
    return sorted(sets, key=lambda value: _place(value.done))


def _place(actual: StrengthSetActual) -> tuple[int, int, int]:
    return actual.block_index, actual.item_index, actual.set_index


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
    exact = {
        key: actual for row in planned
        if (actual := by_key.get(key := (row.block_index, row.item_index, row.set_index))) is not None
        and _same_measurement(row, actual)
    }
    # Each set logged at its own place is taken before any row looks elsewhere: a warm-up not logged once
    # took the main set of the same exercise, which then counted for both.
    used = set(exact)
    for row in planned:
        actual = exact.get((row.block_index, row.item_index, row.set_index))
        if actual is None:
            # A plan edit can rename or reorder an exercise after capture. The
            # stable identity + within-exercise set number remains authoritative.
            actual = next(
                (
                    candidate for candidate in actuals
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
        executed = [done for r in rows if (done := set_as_done(r)) is not None]
        performed = [value for value in executed if value.status in PERFORMED]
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
