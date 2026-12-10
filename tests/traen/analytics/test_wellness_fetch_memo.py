"""The batch wellness read under a request memo is bounded, not whole-table.

`fetch_wellness_observations` serves every window of a request from one load.
That load used to be the entire `wellness_observations` table — 37 070 rows per
athlete, 9 050 of them all-missing rows from 2016 that no baseline can use
(pipeline audit §2.15). It now starts at the earliest date asked for, which
every caller has already pushed back by the chronic/HRV context its baselines
need, and extends only when a later caller asks for something earlier.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Engine, event

from traen.analytics.wellness_view import fetch_wellness_observations
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import (
    METRIC_ATTRIBUTES,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import get_engine, session_scope
from traen.memo import analytics_memo

END = dt.date(2026, 8, 6)
# Sparse on purpose: each row stands for a stretch of history, so which rows a
# call returns says exactly how far back it loaded.
SEEDED = [END - dt.timedelta(days=back) for back in (500, 200, 60, 10, 0)]


def _row(day: dt.date) -> WellnessObservation:
    unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[WellnessMetric.RESTING_HR]
    return WellnessObservation(
        date=day,
        metric=WellnessMetric.RESTING_HR,
        value=50.0,
        unit=unit,
        status=WellnessStatus.OBSERVED,
        source_kind=source_kind,
        evidence_tier=evidence_tier,
        quality={"confidence": "high"},
        source_endpoint="test",
    )


def test_timeline_builds_one_history_point_per_day_instead_of_per_window(monkeypatch):
    from traen.analytics import wellness_view as view

    rows = [_row(END - dt.timedelta(days=back)) for back in range(128)]
    monkeypatch.setattr(view, "fetch_wellness_observations", lambda *args, **kwargs: rows)
    original = view.HistoryPoint
    built = 0

    def point(**kwargs):
        nonlocal built
        built += 1
        return original(**kwargs)

    monkeypatch.setattr(view, "HistoryPoint", point)
    result = view.get_wellness_view(None, days=100, end_date=END, metrics=["resting_hr"])
    assert result is not None and len(result.days) == 100
    # One point per day of the window and its context (old implementation: 2,800 overlapping points).
    assert built <= 100 + view.context_days(["resting_hr"], ill=False)
    assert all(day.baselines["resting_hr"].chronic_n == 28 for day in result.days)
    assert all(day.baselines["resting_hr"].chronic_median == 50 for day in result.days)


def test_memo_load_starts_at_the_earliest_start_asked_and_extends_on_demand():
    engine = get_engine()
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        for day in SEEDED:
            s.add(_row(day))

    loads: list[str] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        if "FROM wellness_observations" in statement:
            loads.append(statement)

    event.listen(Engine, "before_cursor_execute", _capture)
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s, analytics_memo():
            def dates(start: dt.date) -> list[dt.date]:
                return [r.date for r in fetch_wellness_observations(s, start, END)]

            # First caller: one load, bounded below by ITS start — the row 200
            # days back is not in the answer, and was never fetched.
            assert dates(END - dt.timedelta(days=70)) == SEEDED[2:]
            assert len(loads) == 1 and "wellness_observations.date >=" in loads[0]
            # A narrower window is an in-memory filter of that load.
            assert dates(END - dt.timedelta(days=20)) == SEEDED[3:]
            assert len(loads) == 1
            # An EARLIER start extends the load from its own date: correct in
            # any call order, one more statement, still not the whole table.
            assert dates(END - dt.timedelta(days=250)) == SEEDED[1:]
            assert len(loads) == 2
            assert dates(END - dt.timedelta(days=600)) == SEEDED
            assert len(loads) == 3
            # And back inside the floor nothing reloads.
            assert dates(END - dt.timedelta(days=70)) == SEEDED[2:]
            assert len(loads) == 3
    finally:
        event.remove(Engine, "before_cursor_execute", _capture)
