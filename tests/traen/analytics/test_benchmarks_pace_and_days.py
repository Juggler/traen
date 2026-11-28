"""``benchmarks``' work pace is total time over total distance (BH-47).

A session's work pace was each lap's pace weighted by the lap's TIME. Pace is seconds per
km, so time weighting counts a slow lap more because it takes longer: 1 km in 4:00 and
1 km in 6:00 averaged 5:12, where the athlete ran 2 km in 10:00 — 5:00. Power and HR
beside it are rates per second and stay time-weighted.
"""

from __future__ import annotations

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import time_machine

from tests.traen.activity_fixtures import add_activity
from traen.analytics.benchmarks import _extract_work_metrics, get_benchmarks
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, ActivitySplit
from traen.db.session import open_session
from traen.db.tenancy import provision_user

CPH = ZoneInfo("Europe/Copenhagen")
#: Wednesday 2026-10-14 (2026-W42), midday in Copenhagen.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)


def _laps(*laps: tuple[int, float | None, str | None]) -> list[ActivitySplit]:
    return [
        ActivitySplit(split_order=i, split_type="work", duration_seconds=seconds, distance_meters=metres,
                      avg_pace=pace)
        for i, (seconds, metres, pace) in enumerate(laps)
    ]


def test_work_pace_is_total_time_over_total_distance():
    row = ActivityResult(avg_pace=None, splits=_laps((240, 1000.0, "4:00"), (360, 1000.0, "6:00")))
    _power, pace_s, _hr = _extract_work_metrics(row)
    assert pace_s == 300.0  # 2 km in 600 s, i.e. 5:00 per km


def test_a_lap_with_a_pace_and_no_distance_counts_the_distance_its_pace_implies():
    row = ActivityResult(avg_pace=None, splits=_laps((240, None, "4:00"), (360, 1000.0, "6:00")))
    _power, pace_s, _hr = _extract_work_metrics(row)
    assert pace_s == 300.0


def _athlete(subject: str, zone: ZoneInfo = CPH) -> uuid.UUID:
    athlete = provision_user(subject)
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, zone.key)
    return athlete


def _run(s, local_start: dt.datetime, *, minutes: int, intent: str = "threshold",
         splits: list[ActivitySplit] | None = None) -> None:
    row = add_activity(
        s, local_start.astimezone(dt.timezone.utc).replace(tzinfo=None), minutes=minutes,
        distance_km=minutes / 5.0, load_score=50.0, avg_hr=160, session_intent={"primary": intent},
    )
    for split in splits or []:
        split.activity_result_id = row.id
        s.add(split)


def test_the_published_benchmark_pace_reads_5_00_for_4_00_and_6_00_kilometres():
    athlete = _athlete("github|wp10-bench-pace")
    with use_athlete(athlete), open_session() as s:
        _run(s, dt.datetime(2026, 10, 12, 18, 0, tzinfo=CPH), minutes=30,
             splits=_laps((240, 1000.0, "4:00"), (360, 1000.0, "6:00")))
    with time_machine.travel(CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        result = get_benchmarks(s, sport="run")
    (row,) = result.rows
    assert row.intent == "threshold" and row.median_pace == "5:00"


def test_coverage_counts_the_iso_weeks_the_window_touches():
    """B-5: the 12-week window, today - 12 weeks .. today, touches 13 ISO weeks (W29 to W42
    here, the Wednesday to the Wednesday), but the coverage divided by 12: a run in each of
    the 13 read "13 sessions across 12 weeks" and one missed week read as full coverage. They
    are calendar weeks, and the coverage says so beside the window's "12 weeks"."""
    athlete = _athlete(f"github|bench-weeks-{uuid.uuid4().hex[:8]}")
    first = dt.datetime(2026, 7, 22, 18, 0, tzinfo=CPH)  # Wednesday, the window's first day
    with use_athlete(athlete), open_session() as s:
        for week in range(13):
            if week != 6:  # one week missed
                _run(s, first + dt.timedelta(weeks=week), minutes=30)
    with time_machine.travel(CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        result = get_benchmarks(s, sport="run")
    assert result.window == "12 weeks (2026-07-22 to 2026-10-14)"
    assert result.coverage == (
        "12 run sessions across 13 calendar weeks (2026-07-22 to 2026-10-14); 1/13 calendar weeks had no run "
        "sessions"
    )
