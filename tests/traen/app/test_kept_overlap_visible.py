"""A self-report kept beside a device recording is visible where Claude reads (the bug hunt's
integration fixes).

WP8's supersession rule keeps a self-report beside a recording of its sport when nothing says
they are one session — a 90-minute trainer ride and a 20-minute watch commute — and the
recording carries ``manual_overlap_kept``. Both rows count in load. Only ``activity_detail``'s
anomalies showed it, on the recording alone, and the code goes stale: it names no report, and it
is re-derived only when that recording is transformed. Now:

- ``sync_status`` re-checks the live pairs of the last two weeks and names each pair's day and
  both activity keys (MANUAL_OVERLAP_KEPT, information: the mirror is complete, and such a pair
  is often two real sessions), under ``adherence`` since the toolkit evaluation's #10, so
  Claude can ask the athlete;
- ``recent_activities`` marks both rows with the other's key (``may_double_count``).

Fixtures in the read-only census's shapes, as ``tests/traen/test_manual_supersession.py`` builds
them: Garmin listing rows with their real type keys, ``log_activity``'s self-report with and
without a start time, and the dashboard tick. The athlete's calendar is Copenhagen, at midday.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.activity_fixtures import garmin_listing, sync_listing
from tests.traen.plan_seed import seed_week
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.sync.manual import materialize_completion

SUBJECT = "kept-overlap@example.invalid"
CPH = ZoneInfo("Europe/Copenhagen")
#: Wednesday 14 October 2026, midday on the athlete's clock (ISO week 2026-W42).
NOW = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)
KEPT = "manual_overlap_kept"

#: The week the ticked ride is planned in: a 90-minute Z2 ride on Wednesday the 14th.
_WEEK = """\
iso_week: "2026-W42"
sessions:
  - id: s_bike000042
    day: wed
    sport: bike
    title: Z2 Endurance Ride
    purpose: aerobic base
    prescription:
      description: Long aerobic ride.
      general_info:
        title: Z2 Ride
        purpose: aerobic base
        workout_type: endurance
        estimated_duration_minutes: 90.0
        difficulty: 4
      session_structure:
        - type: segment
          name: Steady Z2
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 80.0
          targets:
            intensity:
              percent: 65.0
              of: ftp
"""


@pytest.fixture(autouse=True)
def _copenhagen_midday():
    with time_machine.travel(NOW, tick=False), use_tool_caller("chat"):
        yield


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    return athlete_id


def _commute(activity_id: int, start_gmt: str, seconds: float = 1214.0) -> dict:
    """A watch-recorded bike commute: road_biking, no power meter, 15–25 minutes."""
    return garmin_listing(activity_id, start_gmt, type_key="road_biking", seconds=seconds, name="Copenhagen Cycling",
                          distance_m=seconds * 5.0, avg_hr=118.0)


def _walk(activity_id: int, start_gmt: str, seconds: float) -> dict:
    return garmin_listing(activity_id, start_gmt, type_key="walking", seconds=seconds, name="Copenhagen Walking",
                          distance_m=seconds * 1.3, avg_hr=95.0)


def _adherence(status: dict) -> dict[str, dict]:
    """The findings about the athlete's sessions, which sync_status lists apart from the sync's and
    never counts in ``ok`` (the toolkit evaluation's #10)."""
    return {f["code"]: f for f in status.get("adherence", [])}


def _rows(payload: dict) -> dict[str, dict]:
    lines = payload["activities"].splitlines()
    header = lines[0].split("\t")
    rows = [dict(zip(header, line.split("\t"), strict=True)) for line in lines[1:]]
    return {row["activity_key"]: row for row in rows}


def _read() -> tuple[dict, dict[str, dict]]:
    with use_subject(SUBJECT):
        return tools.sync_status(), _rows(tools.recent_activities())


def test_a_ride_kept_beside_a_commute_is_a_finding_and_marks_both_rows(athlete):
    """BH-04's pair: the trainer ride logged without a start time and the 20-minute watch commute
    that day both stand, so both count in load. sync_status names the pair, and keeps ``ok``:
    nothing is missing, and the two are often two real sessions."""
    with use_subject(SUBJECT):
        ride = tools.log_activity("bike", "Trainer intervals", "2026-10-13", 90, rpe=7)["activity_key"]
    commute = sync_listing(athlete, _commute(21500000901, "2026-10-13 15:00:00"))  # 17:00 local

    status, rows = _read()

    assert status["ok"] is True
    finding = _adherence(status)["MANUAL_OVERLAP_KEPT"]
    assert finding["severity"] == "info" and finding["dates"] == ["2026-10-13"]
    assert finding["detail"].startswith("1 kept pair (")
    assert ride in finding["detail"] and commute in finding["detail"]
    assert rows[ride]["may_double_count"] == commute
    assert rows[commute]["may_double_count"] == ride


def test_the_finding_follows_the_live_rows_not_the_recordings_stale_code(athlete):
    """A tick kept beside the morning commute, then superseded by the ride itself: the commute
    keeps ``manual_overlap_kept`` (the code names no report, and only the commute's own transform
    re-derives it), but the pair is gone, and so are the finding and the marks."""
    with use_subject(SUBJECT):
        seed_week(_WEEK, base_revision="new", reason="the week of the tick")
    with use_athlete(athlete), open_session() as s:
        tick = materialize_completion(s, "s_bike000042").activity_key
    commute = sync_listing(athlete, _commute(21500000902, "2026-10-14 05:30:00"))  # 07:30 local

    status, rows = _read()
    kept = _adherence(status)["MANUAL_OVERLAP_KEPT"]
    assert kept["dates"] == ["2026-10-14"] and tick in kept["detail"] and commute in kept["detail"]
    assert rows[tick]["may_double_count"] == commute

    ride = sync_listing(athlete, garmin_listing(21500000903, "2026-10-14 08:00:00", type_key="road_biking",
                                                seconds=5100.0, name="Z2 Endurance", distance_m=45000.0,
                                                avg_hr=131.0))  # 10:00 local, 85 min
    with use_athlete(athlete), open_session() as s:
        superseded_by = s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == tick)
        ).scalar_one()
        stale = s.execute(
            select(ActivityResult.anomalies)
            .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == commute)
        ).scalar_one()
    assert superseded_by == ride
    assert KEPT in (stale or [])

    status, rows = _read()
    assert "MANUAL_OVERLAP_KEPT" not in _adherence(status)
    assert tick not in rows
    assert rows[commute]["may_double_count"] == "" and rows[ride]["may_double_count"] == ""


def test_a_session_the_athlete_confirmed_as_separate_is_no_finding(athlete):
    """``log_activity(allow_duplicate=true)`` is the athlete saying it was another session: the
    rule never judges such a report, and nothing asks about it again."""
    commute = sync_listing(athlete, _commute(21500000904, "2026-10-13 05:30:00"))
    with use_subject(SUBJECT):
        ride = tools.log_activity("bike", "Trainer intervals", "2026-10-13", 90, allow_duplicate=True)["activity_key"]

    status, rows = _read()

    assert "MANUAL_OVERLAP_KEPT" not in _adherence(status)
    assert rows[ride]["may_double_count"] == "" and rows[commute]["may_double_count"] == ""


def test_a_timed_report_pairs_only_with_the_recording_inside_its_window(athlete):
    """A stated start time makes the overlap a wall-clock one, as the rule reads it: the walk
    during the paddle match is kept beside it (an ``other`` report that names another kind), the
    morning walk is no candidate at all."""
    with use_subject(SUBJECT):
        paddle = tools.log_activity("other", "Paddle match", "2026-10-13", 60, start_time="17:00")["activity_key"]
    during = sync_listing(athlete, _walk(21500000906, "2026-10-13 15:15:00", seconds=900.0))  # 17:15 local
    morning = sync_listing(athlete, _walk(21500000907, "2026-10-13 05:00:00", seconds=1200.0))  # 07:00 local

    status, rows = _read()

    finding = _adherence(status)["MANUAL_OVERLAP_KEPT"]
    assert paddle in finding["detail"] and during in finding["detail"] and morning not in finding["detail"]
    assert rows[paddle]["may_double_count"] == during
    assert rows[during]["may_double_count"] == paddle and rows[morning]["may_double_count"] == ""


def test_two_sports_on_one_day_are_no_pair(athlete):
    """A hint, so it stays quiet on what is clearly two sessions: a run logged without a start time
    and the watch's bike commute that day are of different sports, and the rule never pairs them."""
    with use_subject(SUBJECT):
        run = tools.log_activity("run", "Easy run", "2026-10-13", 40, rpe=3)["activity_key"]
    commute = sync_listing(athlete, _commute(21500000908, "2026-10-13 15:00:00"))

    status, rows = _read()

    assert "MANUAL_OVERLAP_KEPT" not in _adherence(status)
    assert rows[run]["may_double_count"] == "" and rows[commute]["may_double_count"] == ""


def test_a_report_kept_beside_two_recordings_names_both(athlete):
    """The trainer ride logged without a start time, and two watch commutes that day, neither of
    which it is: two pairs, the ride's row naming both commutes and each commute the ride."""
    with use_subject(SUBJECT):
        ride = tools.log_activity("bike", "Trainer intervals", "2026-10-13", 90, rpe=7)["activity_key"]
    morning = sync_listing(athlete, _commute(21500000909, "2026-10-13 05:40:00"))
    evening = sync_listing(athlete, _commute(21500000910, "2026-10-13 15:10:00"))

    status, rows = _read()

    finding = _adherence(status)["MANUAL_OVERLAP_KEPT"]
    assert finding["dates"] == ["2026-10-13"] and finding["detail"].startswith("2 kept pairs")  # one report
    assert rows[ride]["may_double_count"] == ",".join(sorted([morning, evening]))
    assert rows[morning]["may_double_count"] == ride and rows[evening]["may_double_count"] == ride


def test_the_rule_the_read_shares_stays_pure():
    """``sync_health`` (analytics) imports the candidate test from ``traen.sync.supersession``, the
    first analytics read of the sync package, which is safe while that module stays what its
    docstring says: no database, nothing of the sync service. Its imports are the bottom of the
    stack only (``traen.enums``, ``traen.timezone``, the matcher's band), and the package's
    ``__init__`` imports nothing, so the read cannot pull ``SyncService`` in."""
    import ast
    from pathlib import Path

    sync = Path(__file__).resolve().parents[3] / "traen" / "sync"
    imported = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(ast.parse((sync / "supersession.py").read_text(encoding="utf-8")))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert {name for name in imported if name.startswith("traen")} <= {
        "traen.enums", "traen.timezone", "traen.transformers.matching",
    }
    assert not {name for name in imported if name.split(".")[0] in ("sqlalchemy", "psycopg", "httpx")}
    assert (sync / "__init__.py").read_text(encoding="utf-8").strip() == ""


def test_a_pair_older_than_two_weeks_is_no_finding_but_its_rows_stay_marked(athlete):
    """The finding asks about the last two weeks, what the athlete can still say; the rows carry
    the mark whenever they are listed, since both still count in the load history."""
    with use_subject(SUBJECT):
        ride = tools.log_activity("bike", "Trainer intervals", "2026-09-23", 90)["activity_key"]
    commute = sync_listing(athlete, _commute(21500000905, "2026-09-23 15:00:00"))

    status, rows = _read()

    assert "MANUAL_OVERLAP_KEPT" not in _adherence(status)
    assert rows[ride]["may_double_count"] == commute and rows[commute]["may_double_count"] == ride
