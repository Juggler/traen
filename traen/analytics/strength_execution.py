"""Planned-vs-performed strength comparison and progression-safe metrics.

Set outcomes are descriptive, not a readiness or injury verdict. Session RPE
remains the internal-load input; volume-load and top-set tuples stay scoped to
the same stable exercise and load unit.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from pydantic import ValidationError

from traen.analytics.strength_progression import counted_sets, exercise_identity, top_set, volume_load
from traen.plan.schema import PlannedSession
from traen.schemas.strength import (
    StrengthExecutionSummary,
    StrengthExerciseExecution,
    StrengthSetActual,
    StrengthSetComparison,
    StrengthSetEffort,
    StrengthSetOutcome,
    StrengthSetStatus,
)

#: A set the athlete did: performed, or done as prescribed. A skipped set is not done (WORKLOG D40).
#: Every count of the sets done reads this: the summary's ``logged_set_count``, which the status
#: ladder judges a session by, and :func:`performed_set_count`, which the week's claim ranks two
#: hand logs of one session by (``analytics/week.py``).
PERFORMED: frozenset[StrengthSetStatus] = frozenset({"done", "as_prescribed"})


def valid_actuals(raw_actuals: list[dict[str, Any]] | None) -> list[StrengthSetActual]:
    """A stored set log's entries that still validate, in order; the query snapshot's ``strength_sets`` reads
    an unplanned log through it (WORKLOG D257)."""
    actuals: list[StrengthSetActual] = []
    for value in raw_actuals or []:
        try:
            actuals.append(StrengthSetActual.model_validate(value))
        except ValidationError:
            # Stored JSON can outlive a boundary revision. Keep the plan/read
            # surface available and ignore only the malformed historical row.
            continue
    return actuals


def performed_set_count(raw_actuals: list[dict[str, Any]] | None) -> int:
    """How many of a stored set log's entries were done (:data:`PERFORMED`); a malformed entry
    counts for nothing, as :func:`build_strength_execution` reads it."""
    return sum(actual.status in PERFORMED for actual in valid_actuals(raw_actuals))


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
    used: set[tuple[int, int, int]] = set()
    for row in planned:
        key = (row.block_index, row.item_index, row.set_index)
        actual = by_key.get(key)
        if actual is None or not _same_measurement(row, actual):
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
        executed = [r.actual for r in rows if r.actual is not None]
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
