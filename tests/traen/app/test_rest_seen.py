"""The engagement beacon (``POST /api/seen``) and the "GETs never stamp" rule that keeps
``last_seen_at`` an honest answer to "has this person been here lately?" (operator
visibility — it gates nothing since the idle auto-pause was removed).

The beacon is the dashboard router's (``traen/app/rest.py``) since the routine controls
left the dashboard in the final-design cleanup; it had lived beside them."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select, update

from traen.db.identity import User
from traen.db.session import open_session
from traen.db.tenancy import provision_user, record_seen


def _last_seen(subject: str) -> dt.datetime:
    with open_session() as s:
        return s.execute(select(User.last_seen_at).where(User.subject == subject)).scalar_one()


def _backdate_last_seen(days: int) -> dt.datetime:
    old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    with open_session() as s:
        s.execute(update(User).values(last_seen_at=old))
    return old.replace(tzinfo=None)  # the UTCDateTime read convention


def test_seen_beacon_stamps_and_gets_do_not(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    old = _backdate_last_seen(days=6)

    # A GET reads but never stamps — the midnight-rollover refetch must not keep an
    # abandoned tab "engaged".
    assert client.get("/api/state").status_code == 200
    assert _last_seen("dev@example.com") == old

    assert client.post("/api/seen").status_code == 204
    assert _last_seen("dev@example.com") > old + dt.timedelta(days=5)


def test_any_write_counts_as_engagement(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    old = _backdate_last_seen(days=6)

    # An unrelated deliberate act (a session comment, via require_athlete) stamps too.
    r = client.post("/api/sessions/s_0123abcd45/comments", json={"body": "felt strong"})
    assert r.status_code == 201
    assert _last_seen("dev@example.com") > old + dt.timedelta(days=5)


def test_the_beacon_refuses_an_unknown_caller(client, monkeypatch):
    """The beacon stamps a provisioned athlete only: an unknown subject is refused, as
    every athlete route refuses it."""
    monkeypatch.setenv("DEV_SUBJECT", "stranger@example.com")
    assert client.post("/api/seen").status_code == 403


def test_record_seen_logs_a_database_failure_without_its_text(monkeypatch):
    """A failed stamp is logged as the error's type and SQLSTATE, with no traceback: libpq
    quotes the connection string, password included, into a connection failure, and a
    traceback carries the message (WP31 fix 3)."""
    import psycopg
    from sqlalchemy.exc import OperationalError
    from structlog.testing import capture_logs

    from traen.db import tenancy

    secret = "postgresql://traen_app:s3cret-pw@db.example:5432/traen"

    def broken_session():
        raise OperationalError("UPDATE users", {}, psycopg.errors.ConnectionFailure(f"failed: {secret}"))

    monkeypatch.setattr(tenancy, "open_session", broken_session)
    with capture_logs() as logs:
        record_seen("luka@example.com")  # fail-open: no raise

    (entry,) = [e for e in logs if e["event"] == "last-seen stamp failed"]
    assert "exc_info" not in entry
    assert entry["error_type"] == "ConnectionFailure" and entry["sqlstate"] == "08006"
    assert "s3cret-pw" not in repr(logs) and "luka@example.com" not in repr(logs)  # nor the login


def test_record_seen_stamps_throttles_and_fails_open():
    """``record_seen`` runs on every non-GET REST request and every /mcp call: it stamps a
    stale ``last_seen_at``, writes nothing again inside its 5-minute throttle window, and
    fails open on a subject nobody provisioned. (Moved here from the routine pause tests
    when the routines went, 2026-10-29.)"""
    provision_user("luka@example.com")
    old = _backdate_last_seen(3)

    record_seen("luka@example.com")
    first = _last_seen("luka@example.com")
    assert first > old + dt.timedelta(days=2)  # stamped fresh

    record_seen("luka@example.com")  # inside the 5-min throttle window: no write
    assert _last_seen("luka@example.com") == first

    record_seen("nobody@example.com")  # unknown subject: zero rows matched, no error
