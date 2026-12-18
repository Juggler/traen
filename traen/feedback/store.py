"""Feedback data access — pure functions over a scoped Session.

The dashboard REST layer (``traen/app/feedback_api.py``) calls these. RLS scopes
every row to the athlete on the connection, so nothing here names ``athlete_id``:
the insert lets the column default fill it, and reads see only the caller's rows.
A ``Session`` in, plain dicts out.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.feedback_models import Suggestion
from traen.refusal import Refused
from traen.timezone import utc_stamp

# The categories the UI offers; anything else is coerced to "other" at the boundary.
KINDS = ("idea", "bug", "other")


def _row_dict(r: Suggestion) -> dict:
    return {
        "id": r.id,
        "body": r.body,
        "kind": r.kind,
        "created_at": r.created_at,
    }


def add_suggestion(s: Session, body: str, kind: str = "idea") -> dict:
    """Store one suggestion. ``body`` must be non-empty; ``kind`` is normalised."""
    body = body.strip()
    if not body:
        raise Refused("empty suggestion")
    kind = kind if kind in KINDS else "other"
    row = Suggestion(body=body, kind=kind, source="athlete", created_at=utc_stamp())
    s.add(row)
    s.flush()  # assign the surrogate id so the caller can echo the saved row back
    return _row_dict(row)


def list_suggestions(s: Session, limit: int = 50) -> list[dict]:
    """The caller's own suggestions, newest first."""
    rows = s.execute(
        select(Suggestion).order_by(Suggestion.created_at.desc(), Suggestion.id.desc()).limit(limit)
    ).scalars().all()
    return [_row_dict(r) for r in rows]
