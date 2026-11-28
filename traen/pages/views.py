"""Which pages the athlete opens: the record a rebuild reads before building ahead (WP22).

``page_views`` holds, per athlete and page, when the page was last served. ``serve_page`` notes
each page it serves, but writes at most once per ``NOTE_EVERY_S`` per athlete, page and process,
so a viewer costs one small write an hour, not one per view. ``opened_pages`` answers "opened in
the last N days" for the athlete in scope. No page reads the table (``cache.UNREAD_TABLES``), so
noting a view moves no data version. A failed note or read is logged (type and SQLSTATE) and
never costs a page: a page missing from the record is only not rebuilt ahead.
"""

from __future__ import annotations

import threading
import time
import uuid

import structlog
from sqlalchemy import text

from traen.db.errors import error_fields
from traen.db.session import open_session

logger = structlog.get_logger(__name__)

#: How often a page's view is written, per athlete and process: the record's resolution.
NOTE_EVERY_S = 3600.0

_NOTED: dict[tuple[uuid.UUID, str], float] = {}
_NOTED_LOCK = threading.Lock()

_NOTE = text("""
INSERT INTO page_views (page, last_served_at) VALUES (:page, now())
ON CONFLICT (athlete_id, page) DO UPDATE SET last_served_at = excluded.last_served_at
""")

_OPENED = text("SELECT page FROM page_views WHERE last_served_at >= now() - make_interval(days => :days)")


def _failed(what: str, exc: Exception) -> None:
    # SEC: the type and SQLSTATE only; a driver's message can quote a connection string.
    error_type, sqlstate = error_fields(exc)
    logger.error("page_views.failed", step=what, error_type=error_type, sqlstate=sqlstate)


def note_served(athlete_id: uuid.UUID, page: str) -> None:
    """Record that ``page`` was served to the athlete in scope (``athlete_id``), at most once per
    ``NOTE_EVERY_S`` in this process. Never raises."""
    now = time.monotonic()
    with _NOTED_LOCK:
        last = _NOTED.get((athlete_id, page))
        if last is not None and now - last < NOTE_EVERY_S:
            return
        _NOTED[(athlete_id, page)] = now
    try:
        with open_session() as session:
            session.execute(_NOTE, {"page": page})
    except Exception as exc:  # noqa: BLE001 - the record never costs a page
        with _NOTED_LOCK:
            _NOTED.pop((athlete_id, page), None)  # try again on the next view
        _failed("note", exc)


def opened_pages(days: int) -> frozenset[str] | None:
    """The pages served to the athlete in scope in the last ``days`` days; None if the read failed."""
    try:
        with open_session() as session:
            return frozenset(session.execute(_OPENED, {"days": days}).scalars())
    except Exception as exc:  # noqa: BLE001 - the record never costs a page
        _failed("read", exc)
        return None
