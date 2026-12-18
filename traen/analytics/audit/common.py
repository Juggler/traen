"""Small shared helpers for the audit section builders."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from traen.enums import SportType
from traen.plan.dates import session_date
from traen.plan.schema import PlannedSession, WeekFile
from traen.schemas.interval_adherence import PlannedBout
from traen.transformers.plan_flattener import flatten_plan

#: The ``(profile, zone_sets)`` one session is read on: the dated audit's, by the session's date
#: (``prediction.snapshot.DayInputs``). A builder handed none reads every session on its own
#: ``profile`` and ``zone_sets``.
SessionInputs = Callable[[PlannedSession], tuple[dict, dict]]


def inputs_for(inputs_of: SessionInputs | None, profile: dict, zone_sets: dict) -> SessionInputs:
    """``inputs_of``, or every session on ``profile`` and ``zone_sets``."""
    return inputs_of if inputs_of is not None else (lambda _session: (profile, zone_sets))


def dated_sessions(week: WeekFile) -> list[tuple[dt.date, PlannedSession]]:
    """Sessions with resolved dates, in (date, authored-order) order."""
    pairs = [(session_date(week.iso_week, s.day), s) for s in week.sessions]
    return sorted(pairs, key=lambda p: p[0])


def session_minutes(session: PlannedSession) -> float:
    """Planned duration proxy — general_info.estimated_duration_minutes.

    An UNRESOLVED duration counts as 0.0, so the caller's total is a LOWER BOUND
    rather than an exception. `estimated_duration_minutes` is `float | None`:
    None on a row no write derived (a draft, an older row); a write that cannot time
    every bout stores the partial sum of those it can (``estimator.minutes_to_store``),
    whose load estimate is then ``untimed``, which the day lines read (``recovery``).

    Without the guard this raised `TypeError` and took the WHOLE audit report
    down: the ramp, recovery, distribution and the projected baseline's exposures all
    call this. One live session (2026-W30) had an unresolved duration, so `plan_audit`
    for that week returned nothing at all.

    Zero is not a claim that the session is free, so a total built on it says it is a
    lower bound: the week's ``DURATION_UNRESOLVED`` note (``dated._week_audit``) names
    the sessions it counts as 0.

    The ``other`` sport has no ``general_info`` at all — its prescription carries
    a flat ``duration_minutes`` (:func:`planned_minutes`). Reading ``general_info`` unguarded raised
    ``AttributeError`` from every audit section and, through the week writer's
    availability fit (gone since WP29 step 6c), refused to author ANY week holding a yoga
    or mobility session into a plan with a declared budget (found by #307's fixture).
    """
    minutes = planned_minutes(session)
    return 0.0 if minutes is None else minutes


def planned_minutes(session: PlannedSession) -> float | None:
    """The planned minutes as authored or derived, or None when unresolved —
    run/bike/swim/strength from ``general_info.estimated_duration_minutes``,
    ``other`` from its flat ``duration_minutes``. The one rule behind
    :func:`session_minutes` and :func:`unresolved_duration`."""
    info = getattr(session.prescription, "general_info", None)
    value = (
        getattr(info, "estimated_duration_minutes", None)
        if info is not None
        else getattr(session.prescription, "duration_minutes", None)
    )
    return None if value is None else float(value)


def unresolved_duration(session: PlannedSession) -> bool:
    """True when this session's planned duration could not be derived.

    The companion to `session_minutes`' zero: it lets a caller distinguish
    "this day holds nothing" from "this day holds something of unknown size".
    """
    return planned_minutes(session) is None


def session_bouts(session: PlannedSession) -> list[PlannedBout]:
    """The session's flattened bouts (``plan_flattener.flatten_plan``); none without a
    ``session_structure`` (strength, ``other``, a structureless endurance session)."""
    structure = session.prescription.model_dump().get("session_structure")
    return flatten_plan(SportType(session.sport), structure) if structure else []


def workout_type(session: PlannedSession) -> str | None:
    """The prescription's closed workout_type — None for the ``other`` sport,
    whose prescription carries no vocabulary (an ``effort`` and a free
    ``activity_type`` instead). Every membership test in the audit treats None
    as "not one of these", which is the truthful answer for yoga."""
    info = getattr(session.prescription, "general_info", None)
    return getattr(info, "workout_type", None)


#: The strength workout types that make a session rehab (WORKLOG D223, E-S207); what rehab is to a
#: training day and a rest day: ``recovery``'s module docstring. Its load stays the strength rate
#: (E-S94); the ramp's rows, the dose's tables and the 28-day state print it as the row :data:`REHAB`,
#: beside ``strength``, the totals over all rows unchanged.
REHAB_TYPES = frozenset({"rehab", "mobility"})
#: The row a rehab session is counted on.
REHAB = "rehab"


def is_rehab(session: PlannedSession) -> bool:
    """Whether ``session`` is a strength session of a :data:`REHAB_TYPES` workout type."""
    return session.sport == "strength" and workout_type(session) in REHAB_TYPES


def row_sport(session: PlannedSession) -> str:
    """The row ``session`` is counted on: its sport, or :data:`REHAB` for a rehab session."""
    return REHAB if is_rehab(session) else session.sport
