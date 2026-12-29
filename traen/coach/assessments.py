"""The coach's assessments of completed sessions, as every reader shows them: the week review, ``activity_detail``,
the session page and the brief.

An assessment is a plan item (``schemas.plan_items.AssessmentFormat``): the coach's judgement of whether a
session's key part did what the session was for, beside the facts it was judged on, which the write stamps
(``analytics.plan_measures.AssessedSession``). traen computes no verdict of its own (E-S314).

**What came in after it** (:func:`assessments_for`): a comment, a change to the athlete's session record, or
another recording of the session, each later than the assessment's last write. The judgement stands as written
until its coach looks again; the reader is told what they had not seen. A second look that changes nothing is a
``confirm`` of the item, which stamps the facts anew.

**The brief's part** (:func:`brief_key_sessions`, injected as its dose and block are): the key sessions done in the
last :data:`KEY_SESSION_DAYS` days, those with no assessment named first, so what the last key work did is read
before the next is written.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.plan.items_read import StoredAssessment, assessments_of, items_readable
from traen.schemas.plan_items import AssessedNext, AssessedOutcome
from traen.timezone import athlete_day, naive_utc

#: How far back the brief lists the key sessions done, today included: the two weeks a coach plans the next from.
KEY_SESSION_DAYS = 14
#: The most sessions with no assessment the brief names, the newest first; the rest are counted.
LACKING_NAMED = 6
#: The day assessments began: the brief lists no session before it, so none is asked for in hindsight. It has no
#: effect once :data:`KEY_SESSION_DAYS` have passed since, and may then go.
ASSESSED_FROM = dt.date(2026, 12, 30)

#: An outcome in words, for a line and a screen.
OUTCOME_WORDS: Mapping[AssessedOutcome, str] = {
    "achieved": "achieved", "partly": "partly achieved", "not_achieved": "not achieved", "cannot_tell": "can't tell",
}
NEXT_WORDS: Mapping[AssessedNext, str] = {
    "progress": "progress", "repeat": "repeat", "change": "change", "as_planned": "as planned",
}


class AssessmentView(BaseModel):
    """One session's assessment as every reader shows it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    outcome: AssessedOutcome
    next: AssessedNext
    why: str
    next_note: str | None = None
    #: The athlete's day it was last written or confirmed.
    on: dt.date
    #: What came in after that, in words; empty when nothing did.
    came_in_since: list[str] = Field(default_factory=list)

    def view(self) -> dict:
        """The assessment as a tool serves it: an empty field left out."""
        return {name: value for name, value in self.model_dump(mode="json").items() if value}


def _instant(stamp: str) -> dt.datetime:
    return naive_utc(dt.datetime.fromisoformat(stamp))


def _records_changed(session: Session, keys: list[str]) -> dict[str, dt.datetime]:
    """When the athlete's record of each activity in ``keys`` last changed, for those that have one."""
    from traen.db.models import RawActivity
    from traen.db.session_report_models import SessionReport

    if not keys:
        return {}
    return {key: naive_utc(at) for key, at in session.execute(
        select(RawActivity.provider_activity_id, SessionReport.updated_at)
        .join(SessionReport, SessionReport.raw_activity_id == RawActivity.id)
        .where(RawActivity.provider_activity_id.in_(keys)))}


def assessments_for(session: Session, activity_keys: Mapping[str, str | None]) -> dict[str, AssessmentView] | None:
    """The written assessment of each planned session in ``activity_keys`` that has one, by the session's id.
    Each value is the key of the activity that completes the session now, None when none does. None instead of
    a mapping when this connection's role cannot read the plan store (``items_read.STORE_NOT_READ``)."""
    from traen.interactions.store import latest_comments

    if not activity_keys:
        return {}
    if not items_readable(session):
        return None
    stored = assessments_of(session, activity_keys)
    comments = latest_comments(session, stored)
    records = _records_changed(session, sorted({key for ref in stored if (key := activity_keys[ref]) is not None}))

    def since(ref: str, one: StoredAssessment) -> list[str]:
        written, key = naive_utc(one.written_at), activity_keys[ref]
        said, changed = comments.get(ref), records.get(key) if key is not None else None
        out = []
        if key != one.judged.get("activity_key"):
            out.append("another recording" if key is not None else "its recording gone")
        if said is not None and _instant(said) > written:
            out.append("a comment")
        if changed is not None and changed > written:
            out.append("the session record")
        return out

    return {ref: AssessmentView(
        id=one.item.id, outcome=one.item.outcome, next=one.item.next, why=one.item.why, next_note=one.item.next_note,
        on=athlete_day(one.written_at), came_in_since=since(ref, one),
    ) for ref, one in stored.items()}


class _KeySession(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    day: dt.date
    sport: str
    title: str
    activity_key: str | None


def _key_sessions_done(session: Session, first: dt.date, last: dt.date) -> list[_KeySession]:
    """The key sessions planned for ``first`` … ``last`` and done, newest first: done as ``week_review`` reads it
    (the week summary's matching), key by ``plan_vocabulary.is_key_session``."""
    from traen.analytics.week import activity_keys, get_planned_summary
    from traen.plan.dates import iso_weeks_between, session_date
    from traen.plan.loader import readable_weeks
    from traen.schemas.plan_vocabulary import is_key_session

    key: dict[str, tuple[dt.date, str, str]] = {}
    weeks: set[str] = set()
    for week in readable_weeks(session, iso_weeks_between(first, last)):
        for planned in week.sessions:
            day = session_date(week.iso_week, planned.day)
            info = planned.prescription.model_dump().get("general_info")
            if planned.id is not None and first <= day <= last and is_key_session(planned.sport, info):
                key[planned.id] = (day, planned.sport, planned.title)
                weeks.add(week.iso_week)
    done = {entry.id: entry.matched_activity_id for iso in weeks for entry in get_planned_summary(session, iso).sessions
            if entry.id in key and entry.matched_activity_id is not None}
    keys = activity_keys(session, done.values())
    rows = [_KeySession(id=ref, day=key[ref][0], sport=key[ref][1], title=key[ref][2], activity_key=keys.get(activity))
            for ref, activity in done.items()]
    return sorted(rows, key=lambda one: (one.day, one.id), reverse=True)


def brief_key_sessions(session: Session, *, today: dt.date) -> list[str]:
    """The brief's key sessions done: first the line that counts them and names each with no assessment (all the
    brief keeps when it is cut), then a line for each assessed one, newest first."""
    first = max(today - dt.timedelta(days=KEY_SESSION_DAYS - 1), ASSESSED_FROM)
    done = _key_sessions_done(session, first, today)
    since = f"since {first.isoformat()}"
    if not done:
        return [f"{since}: none"]
    judged = assessments_for(session, {one.id: one.activity_key for one in done}) or {}
    lacking = [f"{one.id} {one.day:%m-%d}" for one in done if one.id not in judged]
    if len(lacking) > LACKING_NAMED:
        lacking = [*lacking[:LACKING_NAMED], f"+{len(lacking) - LACKING_NAMED}"]
    return [
        f"{since}: {len(done)}, assessed {len(judged)}" + (f"; not assessed {', '.join(lacking)}" if lacking else ""),
        *(f"{one.id} {one.day:%m-%d} {one.sport} {' '.join(one.title.split())}: {OUTCOME_WORDS[view.outcome]}, next "
          f"{NEXT_WORDS[view.next]} ({view.id})"
          + (f"; since then {', '.join(view.came_in_since)}" if view.came_in_since else "")
          for one in done if (view := judged.get(one.id)) is not None),
    ]
