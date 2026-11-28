"""Stats leaves a recording flagged as a glitch out of its efforts (WP34 PR 2, WORKLOG D63).

The efficiency card, the VO2max readings, the farthest-session record and the Best-efforts card, each with a
flagged recording that would otherwise win; the Best-efforts card counts the flagged recordings, and only when
there is one. An unflag puts every card back exactly. Read on Tue 2026-09-29, as the other Stats tests are.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.dashboard_plots import trend_points
from tests.traen.pages.dashboard.stats_seed import CLOCK, CPH, STEADY, add_activity, option, snapshot
from traen.db.models import ATHLETE_FLAGGED, ActivityResult, PeakEffort, RawActivity
from traen.db.session import open_session
from traen.enums import SportType


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(CLOCK, tick=False):
        yield


def _set_flag(key: str, on: bool) -> None:
    with open_session() as s:
        row = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == key)
        ).scalar_one()
        row.anomalies = [ATHLETE_FLAGGED] if on else None


def _cards(snap) -> dict:
    return {
        name: snap.views[name].model_dump(mode="json")
        for name in ("perf.efficiency", "perf.aerobic", "tbl.bests", "perf.best_efforts")
    }


@pytest.fixture
def seeded():
    with open_session() as s:
        day = dt.date(2026, 9, 22)
        add_activity(s, day, sport=SportType.BIKE, minutes=60, km=40.0, avg_hr=150, weighted_power=210.0,
                     vo2max=52.0, key="honest-ride", **STEADY)
        glitch = add_activity(s, day, sport=SportType.BIKE, minutes=60, km=180.0, avg_hr=60, weighted_power=210.0,
                              vo2max=71.0, hour=15, key="glitch-ride", **STEADY)
        when = dt.datetime.combine(day, dt.time(15, 0), tzinfo=CPH)
        s.add(PeakEffort(activity_result_id=glitch.id, sport_type=SportType.BIKE, effort_type="power",
                         duration_seconds=1200, value=600.0, recorded_at=when))
        honest = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == "honest-ride")
        ).scalar_one()
        s.add(PeakEffort(activity_result_id=honest.id, sport_type=SportType.BIKE, effort_type="power",
                         duration_seconds=1200, value=280.0, recorded_at=when - dt.timedelta(hours=6)))
    return snapshot()


def test_the_stats_cards_leave_a_flagged_ride_out(seeded):
    efficiency = option(seeded, "perf.efficiency", "bike")
    assert efficiency.plot is not None
    vo2 = option(seeded, "perf.aerobic", "vo2_bike")
    assert vo2.value == "71"
    bests = option(seeded, "tbl.bests", "bike")
    assert any(row.metric == "Farthest" and row.activity_key == "glitch-ride" for row in bests.plot.rows) or any(
        row.activity_key == "glitch-ride" for row in bests.plot.rows
    )
    best_efforts = option(seeded, "perf.best_efforts", "bike")
    assert best_efforts.value == "600" and "flagged" not in (best_efforts.takeaway or "")

    _set_flag("glitch-ride", True)
    flagged = snapshot()
    by_day = {p.date: p.value for p in trend_points(option(flagged, "perf.efficiency", "bike").plot)}
    assert by_day[dt.date(2026, 9, 21)] == 1.4  # 210 W / 150 bpm alone; the glitch read 3.5
    assert option(flagged, "perf.aerobic", "vo2_bike").value == "52"
    assert all(row.activity_key != "glitch-ride" for row in option(flagged, "tbl.bests", "bike").plot.rows)
    card = option(flagged, "perf.best_efforts", "bike")
    assert card.value == "280"
    assert card.takeaway.endswith(
        " 1 recording flagged as a glitch (all time) left out; its time, distance and load still count."
    )

    _set_flag("glitch-ride", False)
    assert _cards(snapshot()) == _cards(seeded)
