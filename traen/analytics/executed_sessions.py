"""Which stored plan sessions already have their matched activity — the past/done guard's
executed read (``traen.coach.past_guard``), and the same read for the views.

Each ISO week's sessions and activities go to the completion rule (``traen.plan.completion``: the stored
link, else the same-day, same-sport inference, which never lets a standing commitment's occurrence claim
a planned session) as the week summary (``traen.analytics.week``) hands them, so "done" means exactly
what ``week_review`` reads as executed and the two cannot disagree. One ISO week at a time, as the week
summary reads it: a session completed only by an activity across the week's edge reads not done here,
where the check-in schedule follows it (only a stale or legacy link reaches across it:
``traen.plan.completion``).

Two reads of it, by what a failure may cost. A stored week that does not load (a session that no longer
validates) can match nothing, so neither read can tell a done session in it from an open one:

- :func:`executed_session_ids_in` is REQUIRED, the read every session write judges by (``put_sessions``,
  ``plan_revert``'s restore and undo, and the repredict, which re-issues no record of a done session). It
  loads each week strictly in the caller's session (``week.week_completions_in``), inside the write's
  transaction under its week locks, and raises :class:`~traen.plan.file_io.PlanLoadError` for such a week;
  the writer refuses, nothing written (``traen.coach.write.txn``, ``COMPLETION_UNREADABLE``).
- :func:`executed_days` and :func:`executed_session_ids` are ENRICHMENTS, the reads of views that write
  nothing (the audit and the forecast, the draft overlay they read the plan through, the shoe pick): they
  read the week summary, which turns such a week into its note and matches nothing there, as
  ``week_review`` shows it.

The plan write path may not import this (its closure would reach the commitment expander:
``commitment-authorship``), so each caller of a session verb hands the required read in, the way it
hands in the anchor read.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping

from sqlalchemy.orm import Session

from traen.analytics.week import get_planned_summary, get_week_execution_summary, week_completions_in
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


def executed_session_ids_in(db: Session, candidates: Mapping[str, dt.date]) -> set[str]:
    """The ids among ``candidates`` (``{session_id: its stored date}``) that already have their matched
    activity, each week read as it stands in ``db`` (``week.week_completions_in``); raises
    :class:`~traen.plan.file_io.PlanLoadError` for a week that does not load. The required read."""
    out: set[str] = set()
    for iso_week in sorted({iso_week_of(day) for day in candidates.values()}):
        out |= set(week_completions_in(db, iso_week)) & set(candidates)
    return out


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
            db, rows, resolving_session_ids=resolving_session_links(db, rows, monday)
        )
    }
    matched = {e.id: e.matched_activity_id for e in get_planned_summary(db, iso_week).sessions if e.matched_activity_id}
    if not matched:
        return out
    try:
        week = load_week_file(db, iso_week)
    except PlanLoadError:
        return out
    return out | {matched[s.id]: row_sport(s) for s in (week.sessions if week is not None else ()) if s.id in matched}

