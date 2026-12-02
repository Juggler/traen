"""The dashboard's read of one post-session record: the record, and the watch's own answers beside it.

The record's card shows the watch's effort and feel as its answers while the athlete has given none of
their own, and asks only what the watch left out (WORKLOG D213); the rule is
``traen.analytics.efficiency.watch_effort``. The coach's reads take the same answers through
``resolve_effort``, so the card and the coach read one order.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from traen.analytics.efficiency import watch_effort
from traen.interactions.session_report import raw_for_key, report_for_raw, report_view, result_for_raw
from traen.schemas.session_report import SessionReportView, WatchEffort


def report_with_watch(db: Session, activity_key: str) -> tuple[SessionReportView | None, WatchEffort | None]:
    """``(record, watch)`` for one activity key: the record, None when none exists, and the watch's
    effort and feel on the record's scales, None when the watch gave neither. Raises
    ``SessionReportError`` for an unknown key (``raw_for_key``)."""
    raw = raw_for_key(db, activity_key)
    report = report_for_raw(db, raw.id)
    result = result_for_raw(db, raw.id)
    effort, feel = watch_effort(result) if result is not None else (None, None)
    watch = None if effort is None and feel is None else WatchEffort(session_rpe=effort, feel=feel)
    minutes = result.duration_minutes if result is not None else None
    view = None if report is None else report_view(raw.provider_activity_id, report, minutes)
    return view, watch
