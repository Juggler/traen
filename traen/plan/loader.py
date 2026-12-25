"""Plan loader: plan-store rows (Postgres) → Pydantic models.

The single read chokepoint for a week's plan. Every plan consumer goes through these
functions and receives the IDENTICAL `WeekFile` the old YAML loader produced —
sessions are stored with their prescription subtree verbatim, so a
``model_validate`` over rows is exactly the file parse.

Public API, each read in the caller's session (the domain core never acquires one):
  load_week_file(session, iso_week) → WeekFile | None   (request-memoized)
  load_all_weeks(session)           → list[WeekFile]    (request-memoized)
  load_weeks(session, iso_weeks)    → list[WeekFile]
  readable_weeks(session, iso_weeks) → list[WeekFile]   (a week that fails to load left out)
  load_week_in(session, iso_week)   → WeekFile | None   (no memo: the rows as they stand now)

Polarity contract (the Stats cards read both sides, ``pages.dashboard.stats_context``):
  - a week with NO row        → None            (an unplanned week: no planned bar)
  - an existing, empty week   → WeekFile([])    (a planned week holding nothing: a bar of nothing)
A missing/uninitialised plan store → None / [] — fail-soft at this level.

Validation failures on stored rows raise `PlanLoadError` naming the entity and
field path — the agent's edit-fix feedback loop, same as the YAML era.
"""

from __future__ import annotations

import contextlib
import datetime as dt
from collections.abc import Iterable

from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from traen.db.coach_models import PlanSession, PlanWeek
from traen.memo import bulk_memo_reads, memoized, tenant_key
from traen.plan.file_io import PlanLoadError, pydantic_error_message
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.session_row import session_of


def _week_from_rows(week: PlanWeek) -> WeekFile:
    payload = {
        "iso_week": week.iso_week,
        "notes": week.notes,
        "structure": week.structure,
        "sessions": [session_of(s) for s in week.sessions],  # relationship orders by ordinal
    }
    # NULL is "nothing authored / nothing recorded" (#362): the schema default
    # applies, so a stored week without rules loads with an empty list.
    for field in ("readiness_rules", "rule_outcomes"):
        if (value := getattr(week, field)) is not None:
            payload[field] = value
    try:
        return WeekFile.model_validate(payload)
    except ValidationError as exc:
        raise PlanLoadError(pydantic_error_message(f"plan week {week.iso_week}", exc)) from exc


def load_all_weeks_in(s: Session) -> list[WeekFile]:
    """All weeks sorted by iso_week, read in the caller's session (and its scope)."""
    rows = (
        s.execute(
            # selectinload: one batched sessions query instead of one lazy
            # query per week row (the dashboard loads every week at once).
            select(PlanWeek).options(selectinload(PlanWeek.sessions)).order_by(PlanWeek.iso_week)
        )
        .scalars()
        .all()
    )
    return [_week_from_rows(row) for row in rows]


# Under an active analytics_memo (the dashboard request), the plan is loaded
# once and every subsequent load — including per-week probes — is served from
# that one read. Outside a memo each call hits the store as before.


def load_week_file(session: Session, iso_week: str) -> WeekFile | None:
    """One week → WeekFile, read in ``session``. None when the week ROW is absent; a WeekFile with
    zero sessions when the row exists but holds none (polarity contract)."""
    if bulk_memo_reads():
        # The dashboard probes many weeks — serve them all from the one
        # memoized whole-plan read instead of a query per probe.
        return next((w for w in load_all_weeks(session) if w.iso_week == iso_week), None)
    return memoized(("plan_week", tenant_key(), iso_week), lambda: load_week_in(session, iso_week))


def load_all_weeks(session: Session) -> list[WeekFile]:
    """All weeks, sorted by iso_week (lexicographic == chronological), read in ``session``: a request
    memo then serves every week read after it (``load_week_file`` in bulk mode, the plan matching) from
    the caller's transaction, as the query tool's snapshot reads the plan inside its one repeatable-read
    transaction."""
    return memoized(("all_weeks", tenant_key()), lambda: load_all_weeks_in(session))


def stored_week_labels(session: Session) -> list[str]:
    """The navigation index only: no session prescriptions are fetched or validated."""
    return memoized(("plan_week_labels", tenant_key()), lambda: list(session.scalars(
        select(PlanWeek.iso_week).order_by(PlanWeek.iso_week)
    )))


def load_week_in(session: Session, iso_week: str) -> WeekFile | None:
    """One week read in the caller's session as it stands now: no memo, and its rows re-read
    (``populate_existing``) rather than the instances an earlier read of this session left. For a
    reader that holds the week's lock (the plan match, ``traen.sync.plan_match.lock_plan_week``)."""
    row = session.execute(
        select(PlanWeek).where(PlanWeek.iso_week == iso_week)
        .options(selectinload(PlanWeek.sessions))
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    return _week_from_rows(row) if row is not None else None


def load_weeks(session: Session, iso_weeks: list[str]) -> list[WeekFile]:
    """Load only requested weeks, seeding the same per-week request memo as matching."""
    if not iso_weeks:
        return []
    rows = session.scalars(select(PlanWeek).where(PlanWeek.iso_week.in_(iso_weeks))
                           .options(selectinload(PlanWeek.sessions)).order_by(PlanWeek.iso_week))
    return [memoized(("plan_week", tenant_key(), row.iso_week), lambda row=row: _week_from_rows(row))
            for row in rows]


def readable_weeks(session: Session, iso_weeks: Iterable[str]) -> list[WeekFile]:
    """:func:`load_weeks` with a stored week that fails to load left out, for a view of many weeks: only then is
    each week read alone, so one malformed week never blanks the rest."""
    wanted = sorted(set(iso_weeks))
    try:
        return load_weeks(session, wanted)
    except PlanLoadError:
        weeks: list[WeekFile] = []
        for iso_week in wanted:
            with contextlib.suppress(PlanLoadError):
                weeks += load_weeks(session, [iso_week])
        return weeks


def weeks_holding(session: Session, ids: Iterable[str | None]) -> list[WeekFile]:
    """The stored weeks that hold any of the sessions ``ids`` name (durable ``s_`` ids; a falsy one or one no
    longer stored names none), whole: one index read, then :func:`load_weeks`."""
    wanted = {sid for sid in ids if sid}
    if not wanted:
        return []
    weeks = session.scalars(select(PlanSession.iso_week).where(PlanSession.id.in_(wanted)))
    return load_weeks(session, sorted(set(weeks)))


def sessions_by_id(session: Session, ids: Iterable[str | None]) -> dict[str, tuple[str, PlannedSession]]:
    """The stored sessions ``ids`` name (a falsy one or one no longer stored is left out), each with its ISO
    week (:func:`weeks_holding`)."""
    wanted = {sid for sid in ids if sid}
    return {s.id: (week.iso_week, s)
            for week in weeks_holding(session, wanted) for s in week.sessions if s.id in wanted}


def session_counts(session: Session, iso_weeks: list[str]) -> dict[str, int]:
    """How many sessions each of ``iso_weeks`` holds, by ISO week (a week with none is absent): an
    index read, no prescription fetched (the Plan page's "drafted" line)."""
    if not iso_weeks:
        return {}
    return dict(session.execute(
        select(PlanSession.iso_week, func.count()).where(PlanSession.iso_week.in_(sorted(set(iso_weeks))))
        .group_by(PlanSession.iso_week)).all())


def session_week(session: Session, session_id: str) -> str | None:
    """The ISO week a stored session (its durable ``s_`` id) sits in, or None: an index read, no
    prescription fetched."""
    return session.scalar(select(PlanSession.iso_week).where(PlanSession.id == session_id))


def next_session_week(session: Session, as_of: dt.date) -> str | None:
    """Find the next session's week using date metadata, even beyond empty weeks."""
    from traen.plan.dates import WEEKDAY_CODES, iso_week_of

    here = iso_week_of(as_of)
    later_day = or_(
        PlanSession.day.in_(WEEKDAY_CODES[as_of.weekday() + 1:]),
        and_(PlanSession.day.not_in(WEEKDAY_CODES), PlanSession.day > as_of.isoformat()),
    )
    return session.scalar(select(PlanSession.iso_week).where(
        or_(PlanSession.iso_week > here, and_(PlanSession.iso_week == here, later_day)),
    ).order_by(PlanSession.iso_week).limit(1))
