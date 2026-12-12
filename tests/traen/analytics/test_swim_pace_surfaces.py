"""A swim's average pace is one reading on every surface (WORKLOG D264): the stored ``avg_pace``, over the time
the swim was swum (``traen.analytics.swim_pace``).

The overview's recent table, its test rows and its yearly swim table, and the training query's
``pace_s_per_100m``, recomputed a swim's pace from its moving (else recorded) time, while the activity screen
showed the stored one: a parsed report's rests read into its pace there, and an open-water swim's unchecked GPS
moving time. Four swims through their write paths: a pool swim and an open-water swim of 2 000 m with a 2 400 s
timer and 2 000 s moving time (Garmin listings through the sync), a parsed report of 2 x 100 m at 1:40 off 20 s
(the example in ``swim_report.timed_swim``) and a log of 2 km with no report (both ``log_manual_activity``).
A swim's load is its flat rate on its clock and is read nowhere here: each surface serves it unchanged.
Made-up swims, Copenhagen midday.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
import uuid

import pytest
from sqlalchemy import select

from tests.traen.activity_fixtures import sync_listing
from traen.analytics.overview.collect import collect
from traen.analytics.overview.models import OverviewDepth
from traen.analytics.overview.prepare import prepare
from traen.analytics.overview.sections_context import test_session_lines as overview_test_lines
from traen.analytics.overview.sections_recent import recent_activities
from traen.analytics.overview.sections_training import performance
from traen.analytics.swim_pace import SWIM_PACE_BASIS
from traen.analytics.training_query import snapshot
from traen.analytics.training_query.dictionary import RULES, table
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.pages.dashboard.activity_detail import build_activity_detail_payload
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.swim_report import SwimReport, SwimSet
from traen.sync.manual import log_manual_activity

pytestmark = pytest.mark.usefixtures("copenhagen_midday")

POOL, OPEN_WATER, REPORT, PLAIN = "Pool test", "Lake test", "Club test", "Logged test"

#: Each swim's pace per 100 m on every surface, None where it has none, and its load at the published 50 an hour
#: on its clock, the longer of a recording's timer and elapsed time or a log's minutes: 2 460 s is 34.2, 2 400 s
#: 33.3 and 240 s 3.3.
PACE = {POOL: 100.0, OPEN_WATER: 120.0, REPORT: 100.0, PLAIN: None}
LOAD = {POOL: 34.2, OPEN_WATER: 34.2, REPORT: 3.3, PLAIN: 33.3}


def _listing(activity_id: int, start_gmt: str, type_key: str, name: str) -> dict:
    """2 000 m on a 2 400 s timer, 2 000 s of it moving, 2 460 s elapsed; no heart rate, no FIT."""
    return {
        "activityId": activity_id,
        "activityName": name,
        "startTimeGMT": start_gmt,
        "activityType": {"typeKey": type_key},
        "duration": 2400.0,
        "elapsedDuration": 2460.0,
        "movingDuration": 2000.0,
        "distance": 2000.0,
        "manualActivity": False,
    }


def _report() -> SwimReport:
    """2 x 100 m at 1:40 off 20 s at the wall: 200 m in 200 s of swimming, in a stated 4 minutes."""
    return SwimReport(
        text="2x100 @1:40 20 sec rest",
        total_minutes=4,
        pool_length_m=25,
        confirmed=True,
        sets=[SwimSet(order=1, label="2x100 @1:40 20 sec rest", intent="work", reps=2, rep_distance_m=100,
                      rep_seconds=100, rest_seconds=20, stated=["rep_distance_m", "rep_seconds", "rest_seconds"])],
    )


@pytest.fixture(autouse=True)
def _fresh_cache():
    snapshot.clear_cache()
    yield
    snapshot.clear_cache()


@pytest.fixture
def swims() -> tuple[uuid.UUID, dict[str, str]]:
    """The athlete and each swim's activity_key by title, each on a day of its own."""
    athlete = provision_user(f"swim-pace-{uuid.uuid4().hex[:8]}@example.invalid")
    keys = {
        POOL: sync_listing(athlete, _listing(21500000311, "2026-10-12 05:30:00", "lap_swimming", POOL)),
        OPEN_WATER: sync_listing(athlete, _listing(21500000312, "2026-10-13 05:30:00", "open_water_swimming",
                                                   OPEN_WATER)),
    }
    with use_athlete(athlete), open_session() as s:
        keys[REPORT] = log_manual_activity(s, ManualActivityLog(
            sport="swim", title=REPORT, date=dt.date(2026, 10, 10), duration_minutes=4, swim_report=_report(),
            source="dashboard",
        )).activity_key
        keys[PLAIN] = log_manual_activity(s, ManualActivityLog(
            sport="swim", title=PLAIN, date=dt.date(2026, 10, 11), duration_minutes=40, distance_km=2.0,
            source="dashboard",
        )).activity_key
    return athlete, keys


def _clock(seconds: float | None) -> str:
    """A pace per 100 m as the overview prints it; the empty cell for none."""
    return "" if seconds is None else f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def _table(lines: list[str]) -> list[dict[str, str]]:
    """A TSV block's rows as dicts by its header."""
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"), strict=True)) for line in lines[1:]]


def _overview(athlete: uuid.UUID):
    with use_athlete(athlete), open_session() as s:
        data = collect(s, curves=False)
        prep = prepare(data)
        depth = OverviewDepth()
        return (recent_activities(data, prep, depth).body, overview_test_lines(data, prep),
                performance(data, prep, depth).body)


def test_every_overview_table_prints_the_stored_pace_and_the_stored_load(swims):
    athlete, _keys = swims
    recent, tests, performance_body = _overview(athlete)

    recent_lines = recent.splitlines()
    assert f"swim min/100 m = {SWIM_PACE_BASIS}" in recent_lines[0]
    rows = {row["title"]: row for row in _table(recent_lines[1:])}
    assert {title: rows[title]["pace"] for title in PACE} == {title: _clock(p) for title, p in PACE.items()}
    assert {title: rows[title]["load"] for title in PACE} == {title: str(round(load)) for title, load in LOAD.items()}

    legend, table = tests
    assert f"a swim's {SWIM_PACE_BASIS}" in legend
    rows = {row["title"]: row for row in _table(table.splitlines())}
    assert {title: rows[title]["pace"] for title in PACE} == {title: _clock(p) for title, p in PACE.items()}

    lines = performance_body.splitlines()
    (at,) = [i for i, line in enumerate(lines) if line.startswith("swims per year and source")]
    assert SWIM_PACE_BASIS in lines[at]
    yearly = {row["source"]: row for row in _table(lines[at + 1:at + 5])}
    # The log with no report counts in n and km, and sets no pace: the report's 1:40 alone.
    assert {source: (row["n"], row["km"], row["best_avg"], row["median_avg"]) for source, row in yearly.items()} == {
        "pool": ("1", "2", "1:40", "1:40"),
        "open water": ("1", "2", "2:00", "2:00"),
        "hand-logged": ("2", "2.2", "1:40", "1:40"),
    }


def test_the_query_serves_the_stored_pace_and_the_stored_load(swims):
    athlete, keys = swims
    with use_athlete(athlete), open_session() as s:
        data = snapshot.current_snapshot(s).data
    conn = sqlite3.connect(":memory:")
    conn.deserialize(data)
    served = {key: (pace, load) for key, pace, load in conn.execute(
        "SELECT activity_key, pace_s_per_100m, load FROM activities WHERE sport = 'swim'"
    )}
    assert {title: served[key][0] for title, key in keys.items()} == PACE
    assert {title: served[key][1] for title, key in keys.items()} == LOAD
    # The dictionary says what the column holds, and its recipe for a pace over many swims is their swum time
    # over their distance: 2 000 + 2 400 + 200 s over 4 200 m.
    (column,) = [c for c in table("activities").columns if c.name == "pace_s_per_100m"]
    assert column.meaning.startswith(f"Swims only: {SWIM_PACE_BASIS};")
    recipe = "sum(pace_s_per_100m * distance_km) / sum(distance_km)"
    assert recipe in dict(RULES)["weighted_pace"]
    (weighted,) = conn.execute(f"SELECT {recipe} FROM activities WHERE pace_s_per_100m IS NOT NULL").fetchone()
    assert weighted == pytest.approx(4600 / 42)


def test_the_activity_screen_shows_the_same_pace_and_load(swims):
    athlete, keys = swims
    with use_athlete(athlete), open_session() as s:
        by_key = dict(s.execute(
            select(RawActivity.provider_activity_id, ActivityResult)
            .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        ).all())
        headlines = {
            title: build_activity_detail_payload(by_key[key], key=key, stream_row=None, peaks=[], report=None).headline
            for title, key in keys.items()
        }
    assert {title: h.avg_pace for title, h in headlines.items()} == {
        title: _clock(p) or None for title, p in PACE.items()
    }
    assert {title: h.load_score for title, h in headlines.items()} == LOAD


def test_the_yearly_legend_and_the_dictionary_both_say_a_timer_keeps_its_rest(swims):
    """The served text names the clock by kind (E-S175): a basis that said "rest excluded" sat beside the yearly
    legend's typed-in entry, wall rest included, on the timer it describes."""
    athlete, _keys = swims
    _recent, _tests, performance_body = _overview(athlete)
    yearly = next(line for line in performance_body.splitlines() if line.startswith("swims per year and source"))
    (column,) = [c for c in table("activities").columns if c.name == "pace_s_per_100m"]
    timer = "else the recorded timer, rest and stops in (open water, typed-in)"
    assert timer in yearly and timer in column.meaning
    assert "one duration (wall rest included)" in yearly
    assert "rest excluded" not in yearly and "rest excluded" not in column.meaning


@pytest.mark.parametrize(
    "moving", [{"movingDuration": 2500.0}, {"movingDuration": 0.0}, {}],
    ids=["moving above timer", "moving zero", "no moving time"],
)
def test_a_pool_swim_with_no_shorter_moving_time_serves_its_timer_pace(moving):
    """The E-S175 boundary where it is served: a pool recording whose moving time is not between zero and its
    timer reads its 2 400 s timer over 2 000 m, 2:00 per 100 m, on the overview, the query and the screen (a
    2 500 s moving time would read 2:05)."""
    athlete = provision_user(f"swim-timer-{uuid.uuid4().hex[:8]}@example.invalid")
    listing = _listing(21500000321, "2026-10-12 05:30:00", "lap_swimming", POOL)
    del listing["movingDuration"]
    key = sync_listing(athlete, listing | moving)

    recent, _tests, _performance = _overview(athlete)
    (row,) = _table(recent.splitlines()[1:])
    assert row["pace"] == "2:00"
    with use_athlete(athlete), open_session() as s:
        conn = sqlite3.connect(":memory:")
        conn.deserialize(snapshot.current_snapshot(s).data)
        activity = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        ).scalar_one()
        headline = build_activity_detail_payload(activity, key=key, stream_row=None, peaks=[], report=None).headline
    assert conn.execute("SELECT pace_s_per_100m FROM activities").fetchall() == [(120.0,)]
    assert headline.avg_pace == "2:00"
