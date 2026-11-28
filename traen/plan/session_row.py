"""A stored session row as a session mapping: the one place a ``PlanSession``'s columns are read out.

Two shapes, one function (:func:`session_of`). The session as its schema reads it
(``PlannedSession``): its id and :data:`SESSION_COLUMNS`, which the loader, the draft overlay, the
dated reads and the drift read validate or show. And, ``placed``, as a revision's content holds it
(``plan_revisions.content``): its container week and ordinal beside them (:data:`CONTENT_FIELDS`),
which the write path compares and stores. ``day`` is the stored code in both, a weekday code or a
legacy date (``traen.plan.dates``); a read that dates the session sets its ISO date itself, and one
that serves the prescription otherwise (the round trip leaves the derived effective intensity out,
the drift read takes the derived values from a revision) sets that itself. The keys come in the
order a session's YAML shows them. A column a session gains is added here once.
"""

from __future__ import annotations

from traen.db.coach_models import PlanSession

#: Where storage keeps a session: its container week and its place there.
PLACEMENT = ("iso_week", "ordinal")
#: A session's columns as its schema reads them, beside its id.
SESSION_COLUMNS = ("day", "sport", "title", "purpose", "export_to_garmin", "export_zwo", "prescription")
#: A revision's content beside its id: the placement, then the session.
CONTENT_FIELDS = (*PLACEMENT, *SESSION_COLUMNS)


def session_of(row: PlanSession, *, placed: bool = False) -> dict:
    """``row`` as a session mapping: ``id`` and :data:`SESSION_COLUMNS`, the values as stored (the
    same objects, not copies); with ``placed``, its week and ordinal too, as a revision's content."""
    fields = CONTENT_FIELDS if placed else SESSION_COLUMNS
    return {"id": row.id, **{field: getattr(row, field) for field in fields}}
