"""Altitude-controlled reads over the plan tables — compact views for a reader with
a limited context (the athlete's Claude, through the plan tools).

Design principles (migration plan §1.2 / §5.1):
- **Altitude control**: `planned_range` shows a range's SHAPE in one row per
  session (the default read); `dated_session_document(s)` give the full verbatim
  tree on demand.
- **show output IS put input**: the YAML emitters produce exactly what the
  put-verbs accept — the canonical read-modify-write loop.
- **A complete document is read WITH its base_revision, in one transaction**
  (``*_document``): the token and the content the caller is about to edit
  describe the same instant, which is what makes the write's compare-and-write
  guard meaningful. Reading them separately reopens the window the guard exists
  to close. The compact views issue no token on purpose — see
  ``traen.plan.revision``.
"""

from __future__ import annotations

import datetime as _dt

import structlog
from pydantic import BaseModel
from sqlalchemy import Engine, select

from traen.db.coach_models import PlanSession
from traen.db.scoped import get_plan_session
from traen.db.session import session_scope
from traen.plan.dates import iso_weeks_between, session_date, weekday_abbr
from traen.plan.drift import DriftSummary, content_minutes, since_authored, summarize
from traen.plan.revision import session_token
from traen.plan.session_row import session_of
from traen.refusal import Refused
from traen.schemas.plan_vocabulary import EFFECTIVE_INTENSITY_FIELD
from traen.schemas.yaml_keys import dump_yaml

logger = structlog.get_logger(__name__)


class CoachReadError(Refused):
    """A coach read refused: an unknown or ambiguous handle, or arguments that do not fit together."""

    code = "COACH_READ_ERROR"


def _dump_yaml(data: dict) -> str:
    return dump_yaml(data, width=100)


def _authored_prescription(prescription: dict | None) -> dict | None:
    """The stored prescription as an author writes it: without the derived
    ``general_info.effective_intensity`` (session stimulus W1b), which every write
    derives and refuses from a caller. Left in, a verbatim round trip would be refused."""
    general = (prescription or {}).get("general_info")
    if not isinstance(general, dict) or EFFECTIVE_INTENSITY_FIELD not in general:
        return prescription
    return {
        **prescription,
        "general_info": {k: v for k, v in general.items() if k != EFFECTIVE_INTENSITY_FIELD},
    }


# ── the dated reads (the tools' plan surface, the MCP pivot) ──────────────────
#
# The tools read sessions by DATE, never by week: a range of dates in, each session with
# its ISO date out, and the YAML's ``day`` is that date — exactly what ``put_sessions``
# takes back. Storage keeps ``(iso_week, day)`` (``traen.plan.dates``); these reads
# resolve it, and nothing here rewrites it.

#: The widest range the compact table reads, and the widest the full documents read (a
#: session's YAML is a few thousand characters, so a fortnight is already a long answer).
MAX_TABLE_DAYS = 92
MAX_DOCUMENT_DAYS = 14


class SessionDocument(BaseModel):
    """One planned session read with its token, and its id and date beside the YAML (for
    ``plan_revert``'s answer). The read tools publish only its ``put_sessions`` item,
    ``{session_yaml, base_revision}`` (``traen.app.tools.plan._write_item``)."""

    session_id: str
    date: _dt.date
    base_revision: str
    session_yaml: str


class DatedDocuments(BaseModel):
    """The full read over a date range (``plan_week(full=true)``): every session dated
    inside it, each with its own token."""

    start: _dt.date
    end: _dt.date
    sessions: list[SessionDocument]


class PlannedRow(BaseModel):
    """One planned session as the compact read lists it, by its date."""

    date: _dt.date
    weekday: str
    session_id: str
    sport: str | None = None
    title: str | None = None
    #: The planned minutes (``content_minutes``); None when the session carries none.
    minutes: float | None = None
    workout_type: str | None = None


class PlannedWeek(BaseModel):
    """One ISO week the range touches, counted WHOLE — its days outside the range too: a
    week's load is planned whole — with its drift since it was first written."""

    iso_week: str
    session_count: int
    #: The week's planned minutes, over the sessions that carry them.
    minutes: int | float
    #: Sessions counted in ``session_count`` whose minutes cannot be read.
    without_minutes: int = 0
    #: None when the week has no revision trail.
    since_authored: DriftSummary | None = None


class PlannedRange(BaseModel):
    """The compact plan read over a date range (``plan_week``): the first and last dates
    planned at all, each ISO week the range touches that holds a session or a revision
    trail, and one row per session dated inside the range. Issues no token."""

    start: _dt.date
    end: _dt.date
    #: The whole plan on record, beyond the range; None when nothing is planned at all.
    first_planned: _dt.date | None = None
    last_planned: _dt.date | None = None
    weeks: list[PlannedWeek]
    rows: list[PlannedRow]


def _dated_session_dict(row: PlanSession, day: _dt.date) -> dict:
    """The session as an author writes it, ``day`` its ISO date: a put_sessions item's YAML."""
    return {**session_of(row), "day": day.isoformat(), "prescription": _authored_prescription(row.prescription)}


def _dated_document(row: PlanSession, day: _dt.date) -> SessionDocument:
    return SessionDocument(
        session_id=row.id, date=day, base_revision=session_token(row.id, row.revision),
        session_yaml=_dump_yaml(_dated_session_dict(row, day)),
    )


def _row_date(row: PlanSession) -> _dt.date | None:
    return date_or_none(row.iso_week, row.day)


def _check_range(start: _dt.date, end: _dt.date, *, max_days: int) -> None:
    if end < start:
        raise CoachReadError(f"end ({end.isoformat()}) is before start ({start.isoformat()})")
    if (end - start).days + 1 > max_days:
        raise CoachReadError(
            f"{start.isoformat()} to {end.isoformat()} is {(end - start).days + 1} days; this read takes at most "
            f"{max_days} — narrow the range"
        )


def dated_rows(s, start: _dt.date, end: _dt.date) -> tuple[list[str], list[PlanSession], list]:
    """``(weeks, every row of those weeks, [(date, row)] inside the range)``, by date then
    the week's own order."""
    weeks = iso_weeks_between(start, end)
    rows = list(s.execute(
        select(PlanSession).where(PlanSession.iso_week.in_(weeks))
        .order_by(PlanSession.iso_week, PlanSession.ordinal, PlanSession.id)
    ).scalars())
    # The id last: a revert can restore an ordinal another session holds by then.
    dated = sorted(
        ((day, row) for row in rows if (day := _row_date(row)) is not None and start <= day <= end),
        key=lambda pair: (pair[0], pair[1].ordinal, pair[1].id),
    )
    return weeks, rows, dated


def dated_session_document(engine: Engine, session_id: str) -> SessionDocument:
    """One session's YAML with its id, date and token — one transaction."""
    with session_scope(engine) as s:
        row = get_plan_session(s, session_id)
        if row is None:
            raise CoachReadError(f"session {session_id} does not exist — see plan_week")
        day = _row_date(row)
        if day is None:
            raise CoachReadError(f"session {session_id} has no readable date ({row.iso_week}, {row.day!r})")
        return _dated_document(row, day)


def dated_session_documents(engine: Engine, start: _dt.date, end: _dt.date) -> DatedDocuments:
    """Every session dated ``start``…``end`` as a :class:`SessionDocument`, each with its
    token, read in one transaction (at most :data:`MAX_DOCUMENT_DAYS`)."""
    _check_range(start, end, max_days=MAX_DOCUMENT_DAYS)
    with session_scope(engine) as s:
        _weeks, _rows, dated = dated_rows(s, start, end)
        return DatedDocuments(start=start, end=end, sessions=[_dated_document(row, day) for day, row in dated])


def _row_minutes(row: PlanSession) -> float | None:
    return content_minutes({"prescription": row.prescription})


def _whole(minutes: float) -> int | float:
    """A sum of minutes as a reader reads it: 175, not 175.0."""
    return int(minutes) if float(minutes).is_integer() else round(minutes, 1)


def planned_range(engine: Engine, start: _dt.date, end: _dt.date) -> PlannedRange:
    """The compact plan read over a date range (at most :data:`MAX_TABLE_DAYS`), in one
    transaction.

    The first and last dates planned at all; each ISO week the range touches with its
    sessions and minutes, counted over the WHOLE week (its days outside the range too: a
    week's load is planned whole, and this replaced the per-week inventory), and what
    changed since it was first written, each change with its latest reason
    (``traen.plan.drift``); one row per session in range. A week is listed when it holds
    a session or a revision trail: a week whose sessions all left still says where they
    went. Issues no token: a replacement is authored from the full documents
    (:func:`dated_session_documents`)."""
    _check_range(start, end, max_days=MAX_TABLE_DAYS)
    with session_scope(engine) as s:
        weeks, rows, dated = dated_rows(s, start, end)
        extent = [
            day for iso_week, stored_day in s.execute(select(PlanSession.iso_week, PlanSession.day)).all()
            if (day := date_or_none(iso_week, stored_day)) is not None
        ]
        drifts = {week: since_authored(s, week, [r for r in rows if r.iso_week == week]) for week in weeks}
    summaries: list[PlannedWeek] = []
    for week in weeks:
        in_week = [row for row in rows if row.iso_week == week]
        drift = drifts[week]
        if not in_week and drift is None:
            continue
        minutes = [m for row in in_week if (m := _row_minutes(row)) is not None]
        summaries.append(PlannedWeek(
            iso_week=week, session_count=len(in_week), minutes=_whole(sum(minutes)),
            without_minutes=len(in_week) - len(minutes),
            since_authored=None if drift is None else summarize(drift),
        ))
    return PlannedRange(
        start=start, end=end, first_planned=min(extent, default=None), last_planned=max(extent, default=None),
        weeks=summaries,
        rows=[
            PlannedRow(
                date=day, weekday=weekday_abbr(day), session_id=row.id, sport=row.sport,
                title=row.title, minutes=_row_minutes(row),
                workout_type=str(kind) if (kind := general_info(row).get("workout_type")) else None,
            )
            for day, row in dated
        ],
    )


def general_info(row: PlanSession) -> dict:
    info = (row.prescription or {}).get("general_info")
    return info if isinstance(info, dict) else {}


def date_or_none(iso_week: str, day: str | None) -> _dt.date | None:
    """A stored session's date (``traen.plan.dates.session_date``), or None when its week or
    its ``day`` does not parse."""
    try:
        return session_date(iso_week, str(day))
    except ValueError:
        return None


