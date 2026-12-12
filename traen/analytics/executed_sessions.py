"""Which stored plan sessions already have their matched activity — the past/done guard's
executed read (``traen.coach.past_guard``).

Read through the week summary (``traen.analytics.week``), which hands each ISO week's sessions and
activities to the completion rule (``traen.plan.completion``: the stored link, else the same-day,
same-sport inference, which never lets a standing commitment's occurrence claim a planned session),
so "done" means exactly what ``week_review`` reads as executed and the two cannot disagree. One ISO
week at a time, as the week summary reads it: a session completed only by an activity across the
week's edge reads not done here, where the check-in schedule follows it (only a stale or legacy link
reaches across it: ``traen.plan.completion``).

The plan write path may not import this (its closure would reach the commitment expander:
``commitment-authorship``), so each caller of a session verb hands it in, the way it hands
in the anchor read: :func:`executed_reader`.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from traen.analytics.week import get_planned_summary, get_week_execution_summary
from traen.db.session import session_scope
from traen.plan.dates import iso_week_of, week_span


def executed_days(db: Session, candidates: Mapping[str, dt.date]) -> dict[str, dt.date]:
    """The ids among ``candidates`` (``{session_id: its stored date}``) that already have their matched
    activity, by the week summary of each week they fall in, each with that activity's athlete day."""
    out: dict[str, dt.date] = {}
    for iso_week in {iso_week_of(day) for day in candidates.values()}:
        summary = get_week_execution_summary(db, iso_week)
        day_of = {a.activity_id: day.date for day in summary.days for a in day.activities}
        out |= {entry.id: day_of[entry.matched_activity_id] for entry in summary.planned.sessions
                if entry.id in candidates and entry.matched_activity_id is not None}
    return out


def executed_session_ids(db: Session, candidates: Mapping[str, dt.date]) -> set[str]:
    """The ids of :func:`executed_days`."""
    return set(executed_days(db, candidates))


def activity_kinds(db: Session, iso_week: str) -> dict[str, str]:
    """What the recorded activities of ``iso_week`` count as (``audit.recovery.ActivityKinds``), by
    ``ActivityResult`` id: one the week summary's matcher gave an authored session, that session's row
    (``audit.common.row_sport``, ``rehab`` for a rehab session); one it gave none and the week reader's
    attribution calls commitment-shaped (``completion.commitment_shaped_activity_ids``, honouring only the
    links that resolve into the week), ``commitment``. A stored week that fails to load matches none
    (the summary's note), so its activities count by their own sport or shape."""
    from traen.analytics.activity_history import activities_on_days
    from traen.analytics.audit.common import row_sport
    from traen.analytics.audit.recovery import COMMITMENT
    from traen.analytics.week import resolving_session_links
    from traen.plan.completion import commitment_shaped_activity_ids
    from traen.plan.loader import PlanLoadError, load_week_file

    monday, sunday = week_span(iso_week)
    rows = activities_on_days(db, monday, sunday)
    if not rows:
        return {}
    out = {
        activity_id: COMMITMENT
        for activity_id in commitment_shaped_activity_ids(
            db, rows, resolving_session_ids=resolving_session_links(rows, monday)
        )
    }
    matched = {e.id: e.matched_activity_id for e in get_planned_summary(db, iso_week).sessions if e.matched_activity_id}
    if not matched:
        return out
    try:
        week = load_week_file(iso_week)
    except PlanLoadError:
        return out
    return out | {matched[s.id]: row_sport(s) for s in (week.sessions if week is not None else ()) if s.id in matched}


def executed_reader(engine: Engine) -> Callable[[Mapping[str, dt.date]], set[str]]:
    """The executed read a plan write is handed (``traen.coach.write``'s
    ``read_executed``): :func:`executed_session_ids` over ``engine``, in its own short
    session, inside the caller's athlete scope."""

    def _read(candidates: Mapping[str, dt.date]) -> set[str]:
        if not candidates:
            return set()
        with session_scope(engine) as db:
            return executed_session_ids(db, candidates)

    return _read
