"""The dashboard keys days and prints times on the ATHLETE'S clock (BH-61).

``ActivityResult.started_at`` reads back as naive UTC. Until this, the Stats views bucketed it on
its UTC clock face: the weeks, the days, the year and the activity list dated a session after local
midnight on the day before. West of UTC the date moves every evening, and the snapshot's own upper
bound (the end of ``as_of`` stamped UTC) cut a New York athlete's evening session off the day it
happened.

**The clock.** Each test travels to a ``ZoneInfo`` instant, which sets the PROCESS zone
too (a UTC-aware destination would set ``TZ=UTC`` and hide a process-zone defect —
fix-plan rule 3). The Copenhagen athlete runs where the deployment runs; the New York
athlete keeps the deployment's process zone and stores their own.
"""

from __future__ import annotations

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest
import time_machine
from fastapi.testclient import TestClient

from tests.traen.activity_fixtures import add_activity
from tests.traen.dashboard_plots import intensity_weeks, trend_points
from tests.traen.pages.dashboard.stats_seed import STEADY
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import (
    METRIC_ATTRIBUTES,
    ActivityResult,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.pages.dashboard import build_dashboard_snapshot

pytestmark = pytest.mark.fail_closed  # tests the server (tests/traen/conftest.py, runs_fail_closed)

CPH = ZoneInfo("Europe/Copenhagen")
NEW_YORK = ZoneInfo("America/New_York")
#: Wednesday 2026-10-14, midday in Copenhagen.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)
AS_OF = dt.date(2026, 10, 14)


def _athlete(subject: str, zone: ZoneInfo) -> uuid.UUID:
    athlete = provision_user(subject)
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, zone.key)
    return athlete


def _activity(s, local_start: dt.datetime, *, sport: SportType = SportType.RUN, minutes: int = 30,
              km: float | None = 5.0, load: float = 20.0, key: str | None = None, **fields) -> ActivityResult:
    """One synced activity, stored as the sync stores it: ``started_at`` naive UTC."""
    return add_activity(s, local_start.astimezone(dt.timezone.utc).replace(tzinfo=None), sport=sport,
                        minutes=minutes, key=key, distance_km=km, load_score=load, **fields)


def _snapshot(athlete: uuid.UUID, *, as_of: dt.date = AS_OF, clock: dt.datetime = CLOCK):
    with time_machine.travel(clock, tick=False), use_athlete(athlete), open_session() as s:
        return build_dashboard_snapshot(s, as_of=as_of, generated_at=clock.astimezone(dt.timezone.utc))


def _card(snap, view: str, key: str | None = None):
    options = snap.views[view].options
    return options[0] if key is None else next(o for o in options if o.key == key)


def _weeks(snap, view: str, key: str | None = None) -> dict[dt.date, object]:
    plot = _card(snap, view, key).plot
    return {w.start: w for w in (plot.bars() if plot.kind == "week_bars" else intensity_weeks(plot))}


@pytest.fixture
def after_midnight() -> uuid.UUID:
    """Sessions in the first local hour of a Monday, a 1st of the month and New Year's Day
    in Copenhagen — each the day BEFORE in UTC."""
    athlete = _athlete("github|wp10-dash-cph", CPH)
    with use_athlete(athlete), open_session() as s:
        # Monday 12 October 00:30 CEST = Sunday 11 October 22:30Z. The longest run on file.
        _activity(s, dt.datetime(2026, 10, 12, 0, 30, tzinfo=CPH), minutes=60, km=12.0, load=50.0,
                  key="9100000001", avg_hr=150, zone_distribution={"Z2": 60.0}, vo2max=52.0, **STEADY)
        # Thursday 1 October 00:30 CEST = Wednesday 30 September 22:30Z.
        _activity(s, dt.datetime(2026, 10, 1, 0, 30, tzinfo=CPH))
        # Thursday 1 January 2026 00:30 CET = Wednesday 31 December 2025 23:30Z.
        _activity(s, dt.datetime(2026, 1, 1, 0, 30, tzinfo=CPH))
        # One night's HRV, so the wellness charts are drawn at all.
        unit, source_kind, tier = METRIC_ATTRIBUTES[WellnessMetric.OVERNIGHT_HRV]
        s.add(WellnessObservation(
            date=dt.date(2026, 10, 13), metric=WellnessMetric.OVERNIGHT_HRV, value=60.0, unit=unit,
            status=WellnessStatus.OBSERVED, source_kind=source_kind, evidence_tier=tier, quality={},
            source_endpoint="test",
        ))
    return athlete


def test_the_heatmap_keys_each_session_on_the_athletes_day(after_midnight):
    cells = {c.date: c.value for c in _card(_snapshot(after_midnight), "cons.heatmap").plot.cells}
    assert cells["2026-10-12"] == 50.0 and cells["2026-10-11"] is None


def test_the_weekly_cards_count_a_session_in_its_own_week(after_midnight):
    snap = _snapshot(after_midnight)
    this_week, last_week = dt.date(2026, 10, 12), dt.date(2026, 10, 5)

    load = _weeks(snap, "load.weekly", "tss.all")
    assert load[this_week].done == 50.0 and load[last_week].done == 0.0
    hours = _weeks(snap, "load.weekly", "hours.run")
    assert hours[this_week].done == 1.0 and hours[last_week].done == 0.0
    longest = _weeks(snap, "vol.longest", "time.run")
    assert longest[this_week].done == 60.0 and longest[last_week].done == 0.0
    intensity = _weeks(snap, "int.weekly", "run")
    assert intensity[this_week].low == 60.0 and intensity[last_week].low == 0.0
    efficiency = {p.date: p.value for p in trend_points(_card(snap, "perf.efficiency", "run").plot)}
    assert efficiency[this_week] is not None and efficiency[last_week] is None


def test_the_cards_date_each_session_on_the_athletes_day(after_midnight):
    snap = _snapshot(after_midnight)
    rows = {r.metric: r for r in _card(snap, "tbl.bests", "run").plot.rows}
    assert rows["Farthest run"].date == dt.date(2026, 10, 12)
    assert [p.date for p in trend_points(_card(snap, "perf.aerobic", "vo2_run").plot)] == [dt.date(2026, 10, 12)]
    # New Year's Day 00:30 is in 2026, so 2025 has no line on the year's cards.
    years = _card(snap, "vol.year_over_year", "hours.run").plot.years
    assert [y.year for y in years] == [2026]
    assert years[0].cumulative[0] == 0.5


def test_a_new_york_evening_session_is_on_the_dashboard_the_day_it_happened():
    """21:00 in New York on 14 October is 01:00 on the 15th in UTC. The snapshot for the
    athlete's 14 October read activities up to the end of 14 October in UTC (20:00 in New
    York), so the evening's run was missing from its own day."""
    athlete = _athlete("github|wp10-dash-nyc", NEW_YORK)
    with use_athlete(athlete), open_session() as s:
        _activity(s, dt.datetime(2026, 10, 14, 21, 0, tzinfo=NEW_YORK), minutes=45, km=8.0, load=40.0)
    # 22:00 in New York: the athlete looks at the dashboard after the run (04:00 in Copenhagen).
    snap = _snapshot(athlete, clock=dt.datetime(2026, 10, 14, 22, 0, tzinfo=NEW_YORK).astimezone(CPH))

    assert {c.date: c.value for c in _card(snap, "cons.heatmap").plot.cells}["2026-10-14"] == 40.0
    assert _weeks(snap, "load.weekly", "tss.all")[dt.date(2026, 10, 12)].done == 40.0
    assert _weeks(snap, "vol.longest", "time.run")[dt.date(2026, 10, 12)].done == 45.0


def test_the_activity_list_publishes_the_athletes_date_and_clock(monkeypatch):
    """The SPA dated an activity by slicing ``started_at``, a naive UTC string. The index
    and the detail now carry the athlete-local ``date`` and a ``started_at`` on the
    athlete's clock with its offset — and the detail's stream start, beside it, the same
    convention: a naive UTC ``start_ts`` next to an offset-bearing ``started_at`` reads as
    a stream that began two and a half hours before its activity."""
    from traen.app.server import build_app
    from traen.db.models import ActivityStream
    from traen.schemas.streams import StreamPayload, encode_stream

    athlete = _athlete("dev-wp10@example.com", CPH)
    with use_athlete(athlete), open_session() as s:
        row = _activity(s, dt.datetime(2026, 10, 12, 0, 30, tzinfo=CPH), key="9100000002")
        s.add(ActivityStream(activity_result_id=row.id, step_s=5, start_ts=row.started_at, payload=encode_stream(
            StreamPayload(step_s=5, channels={"hr": [140.0, 141.0], "distance": [10.0, 20.0]}))))
    monkeypatch.setenv("DEV_SUBJECT", "dev-wp10@example.com")
    with time_machine.travel(CLOCK, tick=False), TestClient(build_app()) as client:
        (entry,) = client.get("/api/activities").json()["activities"]
        detail = client.get("/api/activity/9100000002").json()
    assert entry["date"] == "2026-10-12" and entry["started_at"] == "2026-10-12T00:30:00+02:00"
    assert detail["date"] == "2026-10-12" and detail["started_at"] == "2026-10-12T00:30:00+02:00"
    assert detail["streams"]["start_ts"] == "2026-10-12T00:30:00+02:00"
