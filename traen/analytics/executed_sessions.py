"""Which stored plan sessions already have their matched activity — the past/done guard's
executed read (``traen.coach.past_guard``).

Read through the week summary's own matcher (``traen.analytics.week``: the sync's link,
else the same-day, same-sport inference, which never lets a standing commitment's
occurrence claim a planned session), so "done" means exactly what ``week_review`` reads
as executed and the two cannot disagree.

The plan write path may not import this (its closure would reach the commitment expander:
``commitment-authorship``), so each caller of a session verb hands it in, the way it hands
in the anchor read: :func:`executed_reader`.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from typing import Literal

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from traen.analytics.week import get_planned_summary
from traen.db.session import session_scope
from traen.plan.dates import iso_week_of, week_span


def executed_session_ids(db: Session, candidates: Mapping[str, dt.date]) -> set[str]:
    """The ids among ``candidates`` (``{session_id: its stored date}``) that already
    have their matched activity, by the week summary of each week they fall in."""
    if not candidates:
        return set()
    out: set[str] = set()
    for iso_week in {iso_week_of(day) for day in candidates.values()}:
        out |= {entry.id for entry in get_planned_summary(db, iso_week).sessions if entry.executed}
    return out & set(candidates)


def activity_kinds(db: Session, iso_week: str) -> dict[str, Literal["rehab", "commitment"]]:
    """The recorded activities of ``iso_week`` that make no training day by their sport alone
    (``audit.recovery.ActivityKinds``), by ``ActivityResult`` id: ``rehab``, the one the week summary's
    matcher gave a rehab session (``audit.common.is_rehab``), and ``commitment``, one commitment-shaped
    by the week reader's attribution (``week.commitment_shaped_activity_ids``, honouring only the links
    that resolve into the week)."""
    from traen.analytics.activity_history import activities_on_days
    from traen.analytics.audit.common import is_rehab
    from traen.analytics.week import commitment_shaped_activity_ids, resolving_session_links
    from traen.plan.loader import load_week_file

    monday, sunday = week_span(iso_week)
    rows = activities_on_days(db, monday, sunday)
    if not rows:
        return {}
    week = load_week_file(iso_week)
    rehab = {s.id for s in (week.sessions if week is not None else ()) if is_rehab(s)}
    out: dict[str, Literal["rehab", "commitment"]] = {
        activity_id: "commitment"
        for activity_id in commitment_shaped_activity_ids(
            db, rows, resolving_session_ids=resolving_session_links(rows, monday)
        )
    }
    out |= {
        entry.matched_activity_id: "rehab"
        for entry in get_planned_summary(db, iso_week).sessions
        if entry.id in rehab and entry.matched_activity_id is not None
    }
    return out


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
