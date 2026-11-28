"""`traen sync --all` reports one athlete's failure on stderr without a database error's text.

The Scaleway Job `mirror-sync` keeps that stderr in its log, and libpq quotes the connection
string, password included, into a connection failure (WP31 fix 3).
"""

from __future__ import annotations

import uuid
from contextlib import nullcontext

import psycopg
from sqlalchemy.exc import OperationalError

from traen.commands import sync as sync_command
from traen.db import context
from traen.garmin import service

SECRET_DSN = "postgresql://traen_app:s3cret-pw@db.example:5432/traen"


def test_a_database_failure_is_reported_by_type_and_sqlstate(monkeypatch, capsys):
    def failing_pull(days=None):
        raise OperationalError("SELECT 1", {}, psycopg.errors.ConnectionFailure(f"failed: {SECRET_DSN}"))

    monkeypatch.setattr(context, "use_athlete", lambda athlete_id: nullcontext())
    monkeypatch.setattr(service, "sync_current_athlete", failing_pull)

    assert sync_command._sync_one("athlete@example.com", uuid.uuid4(), None) is None
    err = capsys.readouterr().err
    assert "s3cret-pw" not in err
    assert "athlete@example.com: sync failed: database error (ConnectionFailure, SQLSTATE 08006)" in err


def test_any_other_failure_still_says_what_it_was(monkeypatch, capsys):
    def failing_pull(days=None):
        raise KeyError("activityId")

    monkeypatch.setattr(context, "use_athlete", lambda athlete_id: nullcontext())
    monkeypatch.setattr(service, "sync_current_athlete", failing_pull)

    assert sync_command._sync_one("athlete@example.com", uuid.uuid4(), None) is None
    assert "athlete@example.com: sync failed: 'activityId'" in capsys.readouterr().err
