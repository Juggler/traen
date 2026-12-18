"""Plan source for activity→session matching, and the activity link's resolver.

``prescribed_sessions_for_date`` resolves an activity date to its ISO week,
loads that week from the plan store (through ``traen.plan.loader``), and
converts each :class:`PlannedSession` into the plain-dict shape that
:func:`traen.transformers.matching.match_session` and the interval-adherence
comparator (:mod:`traen.analytics.adherence`) consume; ``prescribed_sessions_in``
is the same read in the transform's own session, under its week lock, and
``prescribed_sessions_of_weeks`` the same read for several weeks at once.

**The activity link is the session's own id** (``PlanSession.id``, ``s_…``):
what ``ActivityResult.planned_session_id``, ``RawActivity.completion_claim`` and
a manual payload's ``planned_session_id`` store, and the ``id`` of every dict
below. It never changes while the session exists, so no plan edit — a removal,
a move, a reorder — can detach another session's link. Until 2026-11 the link
was the session's place in its week (``iso_week:position:day:sport:slug``), and
the plan write refused any edit that would move a done session's place;
migration ``c5d8e2a7f914`` rewrote every stored link to the id (a positional
link that no longer resolved was left as it was, and resolves to nothing).

Dict shape produced per session:
    id              the session's ``s_`` id: the link, and the handle every
                    session read and write takes
    session_type    sport string ("run"/"bike"/…) — what match_session compares
    day_of_week     int 0–6 (Mon=0) resolved from PlannedSession.day
    week_start      Monday of the iso_week (date)
    title, purpose  passthrough
    duration_minutes general_info.estimated_duration_minutes (or duration_minutes)
    generated_data  the prescription dump (snake_case) — general_info drives
                    workout_type + test_protocol_id; session_structure drives
                    the comparator
"""

from __future__ import annotations

import contextlib
import datetime as _dt
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.coach_models import PlanSession
from traen.plan.dates import WEEKDAY_INDEX, iso_week_of, week_monday
from traen.plan.drift import content_minutes
from traen.plan.file_io import PlanLoadError
from traen.plan.loader import load_week_file, load_week_in, load_weeks
from traen.plan.schema import PlannedSession


def plan_sessions_for_links(db: Session, links: Iterable[str | None]) -> dict[str, PlanSession]:
    """Resolve stored activity links to their ``PlanSession`` rows.

    Returns ``{link -> PlanSession row}``; falsy links and links that name no stored
    session (a removed session's, or a positional link the 2026-11 rewrite could not
    resolve) are simply absent. RLS scopes the read to the ambient athlete.
    """
    from traen.memo import bulk_memo_reads, memoized, tenant_key

    wanted = {link for link in links if link}
    if not wanted:
        return {}
    if bulk_memo_reads():
        # The week summaries resolve links once per week (~20 calls per dashboard
        # request): read every session once and answer from that.
        by_id = memoized(
            ("plan_link_index", tenant_key()),
            lambda: {row.id: row for row in db.execute(select(PlanSession)).scalars()},
        )
        return {link: by_id[link] for link in wanted if link in by_id}
    rows = db.execute(select(PlanSession).where(PlanSession.id.in_(wanted))).scalars()
    return {row.id: row for row in rows}


def linked_workout_types(db: Session, links: Iterable[str | None]) -> dict[str, str]:
    """``{link -> workout_type}``: the stored prescription's ``general_info.workout_type`` of the session
    each link names (:func:`plan_sessions_for_links`). A link that names no stored session is absent, and so
    is one whose session has no workout type (an ``other`` session, which has no vocabulary)."""
    out: dict[str, str] = {}
    for link, row in plan_sessions_for_links(db, links).items():
        info = row.prescription.get("general_info") if isinstance(row.prescription, dict) else None
        named = info.get("workout_type") if isinstance(info, dict) else None
        if isinstance(named, str):
            out[link] = named
    return out


def day_of_week(day: str) -> int:
    """Resolve PlannedSession.day (weekday name or ISO date) to a 0–6 index."""
    if day in WEEKDAY_INDEX:
        return WEEKDAY_INDEX[day]
    # PlannedSession validation guarantees this parses when not a weekday name.
    return _dt.date.fromisoformat(day).weekday()


def planned_session_to_dict(iso_week: str, session: PlannedSession) -> dict[str, Any]:
    """Convert one stored PlannedSession to the match/comparator dict shape."""
    if not session.id:
        raise ValueError(f"a stored session in {iso_week} has no id")
    dump = session.prescription.model_dump()
    return {
        "id": session.id,
        "session_type": session.sport,
        "day_of_week": day_of_week(session.day),
        "week_start": week_monday(iso_week),
        "title": session.title,
        "purpose": session.purpose,
        "duration_minutes": content_minutes({"prescription": dump}),
        # Full snake_case prescription dump; the comparator reads
        # session_structure, the matcher reads general_info.workout_type and
        # general_info.test_protocol_id.
        "generated_data": dump,
    }


def prescribed_sessions_of_weeks(db: Session, iso_weeks: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """``{iso_week -> its sessions}``: :func:`prescribed_sessions_for_date` for several ISO weeks, read in
    ``db`` at once (``loader.load_weeks``). A week with no row is absent, and so is a stored week that fails
    to load, which the week summary reads as matching nothing (its note); only then is each week read
    alone, so one malformed week never blanks the rest."""
    wanted = sorted(set(iso_weeks))
    try:
        weeks = load_weeks(db, wanted)
    except PlanLoadError:
        weeks = []
        for iso_week in wanted:
            with contextlib.suppress(PlanLoadError):
                weeks += load_weeks(db, [iso_week])
    return {week.iso_week: [planned_session_to_dict(week.iso_week, s) for s in week.sessions] for week in weeks}


def prescribed_sessions_in(db: Session, activity_date: _dt.date) -> list[dict[str, Any]]:
    """:func:`prescribed_sessions_for_date`, read in ``db`` as it stands now (``loader.load_week_in``):
    the transform's read (the plan match, and the pick-up of what an un-tick left), under the week lock
    its transaction holds (``traen.sync.plan_match.lock_plan_week``), so no plan write can change the
    week it reads before that transaction commits."""
    iso_week = iso_week_of(activity_date)
    week_file = load_week_in(db, iso_week)
    if week_file is None:
        return []
    return [planned_session_to_dict(iso_week, s) for s in week_file.sessions]


def prescribed_sessions_for_date(db: Session, activity_date: _dt.date) -> list[dict[str, Any]]:
    """Load the plan week containing ``activity_date`` in ``db`` (``loader.load_week_file``, request-memoized)
    and return its sessions as match/comparator dicts.

    ``activity_date`` is a day on the ATHLETE'S calendar — the plan is an
    athlete-local calendar, so a caller holding a UTC ``started_at`` converts
    it through ``traen.timezone.athlete_day`` first (the sync transform and the
    week summary both do); a UTC date here looks one day back for every
    early-morning session east of Greenwich (audit §2.14).

    Returns ``[]`` when there is no coach.db, no week row, or the week has no
    sessions — callers treat an empty list as "nothing prescribed".
    Raises :class:`traen.plan.loader.PlanLoadError` only if the stored week
    exists but is malformed (callers run this inside a per-activity savepoint).
    """
    iso_week = iso_week_of(activity_date)
    week_file = load_week_file(db, iso_week)
    if week_file is None:
        return []
    return [planned_session_to_dict(iso_week, s) for s in week_file.sessions]
