"""Shared fixtures for the app's tests: the dashboard's REST routes, ``/mcp`` and the server.

Every test here runs fail-closed, as the server does in production (``FAIL_CLOSED_DIRS``,
``tests/traen/conftest.py``): a request runs as the athlete its sign-in resolves, and a test's own
seeding and reads name theirs with ``use_athlete``.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.traen.swim_report_fixtures import SWIM_WEEK_YAML, _seed_week
from traen.app.server import build_app
from traen.db.tenancy import provision_user


@pytest.fixture
def client():
    """The app, entered, so its lifespan runs as at boot, in dev auth mode: a request runs as
    ``DEV_SUBJECT``, which a test sets (``monkeypatch.setenv``) after ``provision_user``. A module
    that needs another client (its own base URL, server exceptions returned as 500s) defines its
    own ``client``, which wins over this one."""
    with TestClient(build_app()) as c:
        yield c


@pytest.fixture
def swim_athlete(monkeypatch):
    """The dashboard's athlete, signed in, with the swim week (``swim_report_fixtures``) planned."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _seed_week(aid, SWIM_WEEK_YAML)
    return aid


@pytest.fixture
def alice(monkeypatch):
    """The shoe routes' athlete, signed in."""
    aid = provision_user("alice-shoes@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "alice-shoes@example.com")
    return aid
