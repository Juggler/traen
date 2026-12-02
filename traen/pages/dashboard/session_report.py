"""The dashboard's read of one post-session record: the record, and the watch's answers beside it
(``traen.analytics.efficiency.watch_effort`` says which, WORKLOG D213)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from traen.analytics.efficiency import watch_effort
from traen.interactions.session_report import raw_for_key, report_for_raw, report_view, result_for_raw
from traen.schemas.session_report import SessionReportView, WatchEffort


def report_with_watch(db: Session, activity_key: str) -> tuple[SessionReportView | None, WatchEffort | None]:
    """``(record, watch)`` for one activity key: the record, None when none exists, and the watch's
    answers, None when there are none. Raises ``SessionReportError`` for an unknown key."""
    raw = raw_for_key(db, activity_key)
    report = report_for_raw(db, raw.id)
    result = result_for_raw(db, raw.id)
    effort, feel = watch_effort(result, report) if result is not None else (None, None)
    watch = None if effort is None and feel is None else WatchEffort(session_rpe=effort, feel=feel)
    minutes = result.duration_minutes if result is not None else None
    view = None if report is None else report_view(raw.provider_activity_id, report, minutes)
    return view, watch
