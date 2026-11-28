"""PLANNED_NOT_RECORDED reads the plan week by week through the week reader. A malformed stored
week is the reader's to say: its summary carries a note and no sessions, so the health report
stands (B-13). Nothing else is caught there: a database error inside the shared transaction
aborts it, and swallowing it only moved the failure to the next check, with a less useful
error."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy.exc import OperationalError

from traen.analytics import sync_health, week
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.plan.loader import PlanLoadError
from traen.timezone import use_athlete_zone

TODAY = dt.date(2026, 11, 25)


def _raising(exc: Exception):
    def read(*_args):
        raise exc

    return read


def test_a_malformed_stored_week_is_the_week_readers_note_and_no_finding(monkeypatch):
    """The real path: the stored week fails to load where the week reader loads it
    (``prescribed_sessions_for_date``), which turns it into a note."""
    monkeypatch.setattr(week, "prescribed_sessions_for_date", _raising(PlanLoadError("plan week 2026-W47: bad")))
    aid = provision_user(f"github|health-plan-{uuid.uuid4().hex[:8]}")
    with use_athlete_zone(dt.timezone.utc), use_athlete(aid), open_session() as s:
        summary = week.get_planned_summary(s, "2026-W47")
        assert summary.sessions == []
        assert summary.note == "plan week for 2026-W47 failed to load: plan week 2026-W47: bad"
        assert sync_health._check_planned_not_recorded(s, TODAY) == []


def test_a_database_error_is_not_swallowed(monkeypatch):
    monkeypatch.setattr(
        week, "get_planned_summary", _raising(OperationalError("SELECT 1", {}, Exception("connection lost")))
    )
    with pytest.raises(OperationalError):
        sync_health._check_planned_not_recorded(None, TODAY)
