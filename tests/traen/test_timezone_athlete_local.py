"""A stored instant prints on the athlete's clock whatever zone the process runs in.

Stored datetimes read back naive UTC. ``astimezone`` on a naive value reads it as the
process's local time, so under a Copenhagen-zoned process — the laptop runner, the
deployment — it converted nothing and every printed start time was two hours early in
summer, while a UTC test runner saw nothing wrong. This test pins the process to
Copenhagen so the difference shows.
"""

from __future__ import annotations

import datetime as dt
import time
from zoneinfo import ZoneInfo

import pytest

from traen.timezone import athlete_local

COPENHAGEN = ZoneInfo("Europe/Copenhagen")


@pytest.fixture
def copenhagen_process(monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("the process zone cannot be set on this platform")
    monkeypatch.setenv("TZ", "Europe/Copenhagen")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_a_naive_stored_instant_prints_on_the_athletes_clock(copenhagen_process):
    stored = dt.datetime(2026, 9, 21, 5, 56)  # naive UTC, as UTCDateTime reads it back
    assert athlete_local(stored, COPENHAGEN).strftime("%H:%M") == "07:56"
    # The pattern it replaces: read as process-local, nothing converted.
    assert stored.astimezone(COPENHAGEN).strftime("%H:%M") == "05:56"


def test_an_aware_instant_is_converted_as_it_is():
    stored = dt.datetime(2026, 9, 21, 5, 56, tzinfo=dt.timezone.utc)
    assert athlete_local(stored, COPENHAGEN).strftime("%H:%M") == "07:56"
