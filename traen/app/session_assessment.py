"""``GET /api/plan/sessions/{id}/assessment``: what the coach made of a done session, and the facts of its key part.

The assessment as every reader shows it (``traen.coach.assessments``), its cited ids in words, over the facts the
write stamps and ``week_review`` serves (``analytics.plan_measures.assessed_session``), so the page cannot say
another thing than the coach read. It judges nothing.

**Read as it is served, never stored**, as Memory is (``traen.app.memory``): both turn on the athlete's comments,
which are on ``traen.pages.cache.UNREAD_TABLES``. So the session page asks for it beside its stored document.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.analytics.plan_measures import assessed_session
from traen.coach.assessments import NEXT_WORDS, OUTCOME_WORDS, assessments_for
from traen.pages.dashboard.cited import cited_ids, cited_names, in_words
from traen.pages.dashboard.plan_page import SHOWN_KINDS
from traen.plan.items_read import STORE_NOT_READ
from traen.schemas.dashboard import SessionAssessmentPayload, SessionAssessmentView


def build_session_assessment(session: Session, session_id: str, *, today: dt.date) -> SessionAssessmentPayload | None:
    """One planned session's assessment and key-part facts, each None where there is none (a session not done has
    neither); None when the plan holds no such session. A store this connection cannot read raises: the page
    then says that the assessment could not be loaded, never that there is none."""
    judged = assessed_session(session, session_id, today=today)
    if judged is None:
        return None
    found = assessments_for(session, {session_id: judged.activity_key})
    if found is None:
        raise RuntimeError(STORE_NOT_READ)
    view = found.get(session_id)
    if view is None:
        return SessionAssessmentPayload(key_part=judged.key_part)
    names = cited_names(session, cited_ids([view.why, view.next_note]), shown=SHOWN_KINDS)
    return SessionAssessmentPayload(
        assessment=SessionAssessmentView(
            outcome=_capital(OUTCOME_WORDS[view.outcome]), why=in_words(view.why, names),
            next=_capital(NEXT_WORDS[view.next]),
            next_note=in_words(view.next_note, names) if view.next_note else None,
            on=view.on, came_in_since=view.came_in_since,
        ),
        key_part=judged.key_part,
    )


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]
