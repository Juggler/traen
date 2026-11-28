"""Shared fixtures for the page cache's tests (``traen.pages.cache``)."""

from __future__ import annotations

import uuid

import pytest
import structlog
from sqlalchemy import text

from traen.db.context import use_athlete
from traen.db.session import open_session

#: The build a test turns the cache on with (``BUILD_COMMIT``); unset, the cache is off.
BUILD = "wp21-test-build"


@pytest.fixture
def cache_on(monkeypatch):
    """The cache on, as in a deployed image: a build is named."""
    monkeypatch.setenv("BUILD_COMMIT", BUILD)
    return BUILD


@pytest.fixture
def events():
    """Every structlog event, captured instead of printed (the request line among them)."""
    captured: list[dict] = []

    def processor(_logger, name, event_dict):
        captured.append({**event_dict, "method_name": name})
        raise structlog.DropEvent

    structlog.configure(processors=[structlog.contextvars.merge_contextvars, processor])
    try:
        yield captured
    finally:
        structlog.reset_defaults()


def data_version(athlete_id: uuid.UUID) -> int:
    """The athlete's data version as the cache reads it: no row is 0."""
    with use_athlete(athlete_id), open_session() as s:
        return s.execute(text(
            "SELECT coalesce((SELECT version FROM athlete_data_versions "
            "WHERE athlete_id = current_setting('app.athlete_id')::uuid), 0)"
        )).scalar_one()


def stored_pages(athlete_id: uuid.UUID) -> list[tuple[str, str, int, str]]:
    """The athlete's stored pages: (page, params, data_version, build), in key order."""
    with use_athlete(athlete_id), open_session() as s:
        return [tuple(row) for row in s.execute(text(
            "SELECT page, params, data_version, build FROM page_cache ORDER BY page, params"
        ))]
