"""The athlete's effort, feel, words and title on the activity reads (bug hunt WP3).

Driven through the handler ``/mcp`` runs (``build_specs(subject, caller="mcp")``), on a
Copenhagen-zoned clock, with device payloads in the production census's shapes: the watch's
post-activity prompt arrives in the detail payload as ``directWorkoutRpe`` in steps of 10
(CR10 x 10) and ``directWorkoutFeel`` in steps of 25, and a device row's own ``rpe`` column
is empty. The rating resolves once, in ``efficiency.resolve_effort`` (OD-1): the athlete's
post-session record, then a self-reported row's own log, then the watch.

- BH-09: neither the watch's RPE nor the athlete's own reached ``recent_activities`` or
  ``activity_detail`` on a synced session — they read a column no device row fills.
- BH-10: ``has_notes`` ignored the notes the athlete wrote in the record.
- BH-11 (read side): a rating carried onto a device row from a superseded self-report came
  back after the athlete cleared it. It is the athlete's log only while the raw holds no
  record (OD-1's rung 2, as the orchestrator refined it).
- BH-14: no read published the title, so two ``other`` sessions were indistinguishable.
- BH-42: the raw device encodings (RPE 10-100, feel 0-100) sat beside a 1-10 RPE and a
  1-5 feel, unlabelled.
"""

from __future__ import annotations

import datetime as dt
import json
from zoneinfo import ZoneInfo

import anyio
import pytest
import time_machine
from sqlalchemy import Engine, event, select

from tests.traen.activity_fixtures import add_raw
from traen.app.mcp.toolspec import build_specs
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.schemas.manual_activity import ManualActivityLog
from traen.sync.manual import log_manual_activity
from traen.sync.service import SyncService

SUBJECT = "effort-reads@example.invalid"
#: Wednesday 2026-10-14, midday in Copenhagen — the zone production runs in.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen"))
RUN_KEY = "21000000101"


def _listing(key: str, *, start_gmt: str = "2026-10-14 06:00:00", name: str = "Copenhagen Running") -> dict:
    """A Garmin activity listing in the census's key set: a 50-min, 10-km run with HR."""
    return {
        "activityId": int(key),
        "activityName": name,
        "activityType": {"typeId": 1, "typeKey": "running", "parentTypeId": 17},
        "eventType": {"typeId": 9, "typeKey": "uncategorized"},
        "startTimeGMT": start_gmt,
        "duration": 3000.0,
        "elapsedDuration": 3060.0,
        "movingDuration": 2985.0,
        "distance": 10000.0,
        "averageHR": 148.0,
        "maxHR": 166.0,
        "averageSpeed": 3.333,
        "calories": 640.0,
        "steps": 8400,
    }


def _seed_garmin_run(athlete_id, key: str = RUN_KEY, *, detail: dict | None = None, **listing) -> None:
    """One synced run, through the real transform: the listing and the detail payload as the
    sync stores them, then `SyncService.retransform` derives the row the reads serve."""
    with use_athlete(athlete_id), open_session() as s:
        add_raw(s, key=key, raw_data=_listing(key, **listing), detail_data=detail if detail is not None else {},
                weather_data={}, processed=False)
        s.commit()
        with time_machine.travel(CLOCK, tick=False):
            SyncService(s).retransform()
        s.commit()


def _stored(athlete_id, key: str = RUN_KEY) -> ActivityResult:
    with use_athlete(athlete_id), open_session() as s:
        row = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == key)
        ).scalar_one()
        s.expunge(row)
        return row


class ToolError(Exception):
    pass


def _mcp(name: str, **args) -> dict:
    """One tool call exactly as ``/mcp`` makes it, on the Copenhagen clock."""
    (spec,) = build_specs(SUBJECT, caller="mcp", allow={name})
    with time_machine.travel(CLOCK, tick=False):
        result = anyio.run(spec.handler, args)
    if result.is_error:
        raise ToolError(result.output)
    return json.loads(result.output)


def _rows(payload: dict) -> list[dict]:
    """The TSV block back as dicts — a model reads it column by header name."""
    lines = payload["activities"].splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"), strict=True)) for line in lines[1:]]


def _row(key: str) -> dict:
    return next(row for row in _rows(_mcp("recent_activities")) if row["activity_key"] == key)


def _report(key: str, **fields) -> dict:
    return _mcp("record_session_report", activity_key=key, report=fields)


def _named(payload, word: str, path: str = "") -> list[tuple[str, float]]:
    """Every numeric value anywhere in ``payload`` whose key names ``word``."""
    found: list[tuple[str, float]] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            here = f"{path}.{key}" if path else key
            if word in key and isinstance(value, (int, float)) and not isinstance(value, bool):
                found.append((here, value))
            found += _named(value, word, here)
    elif isinstance(payload, list):
        for i, value in enumerate(payload):
            found += _named(value, word, f"{path}[{i}]")
    return found


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


# ── BH-09 / BH-42: the watch's own rating ────────────────────────────────────


def test_the_watchs_rating_reaches_the_list_and_the_detail_on_the_athletes_scales(athlete):
    _seed_garmin_run(athlete, detail={"summaryDTO": {"directWorkoutRpe": 30, "directWorkoutFeel": 50}})
    stored = _stored(athlete)
    # The census's stored shape: the watch's copy ×10, the 0-100 feel, the row's own rpe empty.
    assert (stored.rpe, stored.workout_rpe, stored.feel) == (None, 30, 50) and stored.data_tier != "manual"

    row = _row(RUN_KEY)
    assert (row["rpe"], row["rpe_source"]) == ("3", "watch")

    detail = _mcp("activity_detail", activity_key=RUN_KEY)
    assert (detail["rpe"], detail["rpe_source"]) == (3.0, "watch")
    assert (detail["feel"], detail["feel_source"]) == (3, "watch")  # 50 on the 0-100 grid is 3 of 5
    assert "watch_rpe" not in detail  # it IS the rpe: nothing differs
    assert "workout_rpe" not in detail  # the raw ×10 encoding is not served
    assert detail["efficiency"]["rpe_source"] == "watch"
    assert detail["internal_load"]["session_rpe"] == 3.0 and detail["internal_load"]["rpe_source"] == "watch"
    # No RPE-named value off the 1-10 scale, no feel-named value off 1-5 — anywhere. The
    # session-RPE load is RPE x minutes, a load in arbitrary units its statement names.
    rpes = [(k, v) for k, v in _named(detail, "rpe") if not k.endswith("_load")]
    assert rpes and all(v <= 10 for _k, v in rpes), rpes
    feels = _named(detail, "feel")
    assert feels and all(1 <= v <= 5 for _k, v in feels), feels


def test_the_athletes_record_wins_the_number_and_the_watch_stays_beside_it(athlete):
    _seed_garmin_run(athlete, detail={"summaryDTO": {"directWorkoutRpe": 30, "directWorkoutFeel": 50}})
    assert _report(RUN_KEY, session_rpe=2, notes="legs heavy from the stairs")["recorded"] is True

    row = _row(RUN_KEY)
    assert (row["rpe"], row["rpe_source"], row["has_notes"]) == ("2", "athlete", "true")

    detail = _mcp("activity_detail", activity_key=RUN_KEY)
    assert (detail["rpe"], detail["rpe_source"], detail["watch_rpe"]) == (2.0, "athlete", 3.0)
    assert (detail["feel"], detail["feel_source"]) == (3, "watch")  # the record holds no feel
    assert detail["session_report"]["notes"] == "legs heavy from the stairs"
    assert detail["efficiency"]["rpe_reported"] == 2.0 and detail["efficiency"]["rpe_source"] == "athlete"


def test_an_athletes_rating_the_watch_agrees_with_carries_no_watch_rpe(athlete):
    _seed_garmin_run(athlete, detail={"summaryDTO": {"directWorkoutRpe": 40, "directWorkoutFeel": 75}})
    _report(RUN_KEY, session_rpe=4, feel=2)
    detail = _mcp("activity_detail", activity_key=RUN_KEY)
    assert (detail["rpe"], detail["rpe_source"]) == (4.0, "athlete") and "watch_rpe" not in detail
    assert (detail["feel"], detail["feel_source"]) == (2, "athlete")


# ── BH-10: the notes marker ──────────────────────────────────────────────────


def test_notes_in_the_record_set_the_list_marker_on_a_device_session(athlete):
    _seed_garmin_run(athlete)
    assert _row(RUN_KEY)["has_notes"] == ""
    _report(RUN_KEY, notes="calf tight after 5 km")
    row = _row(RUN_KEY)
    assert row["has_notes"] == "true"
    assert row["rpe"] == "" and row["rpe_source"] == ""  # notes alone are not a rating


# ── BH-11, read side: a carried rating ───────────────────────────────────────


def test_a_rating_carried_onto_a_device_row_is_never_read_back(athlete):
    """A sync that supersedes a self-report copies its RPE onto the device row
    (``traen.sync.strength_capture.apply_strength_capture``) and re-points the record there. Once the athlete
    clears the record, the carried copy is all that is left, and it is stale: no read may
    serve it, and no internal load may rest on it."""
    _seed_garmin_run(athlete)  # no rating on the watch
    _report(RUN_KEY, session_rpe=5)
    with use_athlete(athlete), open_session() as s:
        row = s.execute(select(ActivityResult)).scalar_one()
        row.rpe = 5  # the copy the supersession carried, as `apply_strength_capture` writes it
        s.commit()
    assert _report(RUN_KEY, session_rpe=None)["recorded"] is True  # the athlete clears it

    row = _row(RUN_KEY)
    assert (row["rpe"], row["rpe_source"]) == ("", "")
    detail = _mcp("activity_detail", activity_key=RUN_KEY)
    for gone in ("rpe", "rpe_source", "watch_rpe", "internal_load"):
        assert gone not in detail, gone
    assert "rpe_reported" not in detail.get("efficiency", {})


def test_a_logged_rating_carried_onto_the_recording_reads_while_no_record_exists(athlete):
    """OD-1's rung 2 as the orchestrator refined it. A self-report with no record (an import,
    a log written without one) hands its rating to the recording that supersedes it
    (``traen.sync.strength_capture.apply_strength_capture``), and with no record anywhere that copy is the
    athlete's only rating: it reads as theirs, beside the watch's. Once a record is written it
    is their account, and clearing it leaves the watch's rating, never the copy."""
    _seed_garmin_run(athlete, detail={"summaryDTO": {"directWorkoutRpe": 40}})
    with use_athlete(athlete), open_session() as s:
        s.execute(select(ActivityResult)).scalar_one().rpe = 6  # the carried log, as the sync writes it
        s.commit()

    row = _row(RUN_KEY)
    assert (row["rpe"], row["rpe_source"]) == ("6", "athlete_log")
    detail = _mcp("activity_detail", activity_key=RUN_KEY)
    assert (detail["rpe"], detail["rpe_source"], detail["watch_rpe"]) == (6.0, "athlete_log", 4.0)
    assert detail["internal_load"]["session_rpe"] == 6.0

    _report(RUN_KEY, session_rpe=8)
    detail = _mcp("activity_detail", activity_key=RUN_KEY)
    assert (detail["rpe"], detail["rpe_source"], detail["watch_rpe"]) == (8.0, "athlete", 4.0)

    _report(RUN_KEY, session_rpe=None)  # the record stays, its rating cleared
    row = _row(RUN_KEY)
    assert (row["rpe"], row["rpe_source"]) == ("4", "watch")
    detail = _mcp("activity_detail", activity_key=RUN_KEY)
    assert (detail["rpe"], detail["rpe_source"]) == (4.0, "watch") and "watch_rpe" not in detail
    assert detail["internal_load"]["rpe_source"] == "watch"


# ── the self-reported row's own log ──────────────────────────────────────────


def test_an_imported_self_report_without_a_record_reads_its_own_log(athlete):
    """The 2016-19 sheet import shape: a manual row whose log carries the rating, no record."""
    with time_machine.travel(CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        result = log_manual_activity(s, ManualActivityLog(
            sport="run", title="Long run", date=dt.date(2026, 10, 11), duration_minutes=95, distance_km=18.0,
            rpe=6, feel=4, notes="windy on the coast", source="import",
        ))
        s.commit()
    row = _row(result.activity_key)
    assert (row["rpe"], row["rpe_source"], row["has_notes"]) == ("6", "athlete_log", "true")
    detail = _mcp("activity_detail", activity_key=result.activity_key)
    assert (detail["rpe"], detail["rpe_source"]) == (6.0, "athlete_log")
    assert (detail["feel"], detail["feel_source"]) == (4, "athlete_log")
    assert "session_report" not in detail


def test_a_logged_session_reads_the_athletes_record(athlete):
    out = _mcp("log_activity", sport="run", title="Treadmill run", date="2026-10-13", duration_minutes=40, rpe=5)
    row = _row(out["activity_key"])
    assert (row["rpe"], row["rpe_source"]) == ("5", "athlete")  # log_activity writes the record too


# ── BH-14: the title ─────────────────────────────────────────────────────────


def test_the_title_names_an_other_session_on_every_activity_read(athlete):
    first = _mcp("log_activity", sport="other", title="Paddle match", date="2026-10-13", duration_minutes=60)
    second = _mcp("log_activity", sport="other", title="Yoga class", date="2026-10-13", duration_minutes=45,
                  allow_duplicate=True)
    titles = {row["activity_key"]: row["title"] for row in _rows(_mcp("recent_activities"))}
    assert titles[first["activity_key"]] == "Paddle match" and titles[second["activity_key"]] == "Yoga class"
    assert _mcp("activity_detail", activity_key=first["activity_key"])["title"] == "Paddle match"
    week = _mcp("week_review", iso_week="2026-W42")
    tuesday = next(day for day in week["days"] if day["date"] == "2026-10-13")
    assert {a["activity_key"]: a["title"] for a in tuesday["activities"]} == {
        first["activity_key"]: "Paddle match", second["activity_key"]: "Yoga class",
    }


def test_a_synced_session_carries_garmins_title(athlete):
    _seed_garmin_run(athlete, name="Morning Run")
    assert _row(RUN_KEY)["title"] == "Morning Run"


# ── the page's records in one read ───────────────────────────────────────────


def test_the_list_reads_its_records_in_one_query_whatever_the_page_size(athlete):
    """A read per row recreates the launch slowness of #154."""
    for i in range(6):
        _seed_garmin_run(athlete, key=f"2100000020{i}", start_gmt=f"2026-10-{8 + i:02d} 06:00:00")
        _report(f"2100000020{i}", session_rpe=4, notes="steady")

    def statements(limit: int) -> int:
        seen: list[str] = []

        def record(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
            seen.append(statement)

        event.listen(Engine, "before_cursor_execute", record)
        try:
            rows = _rows(_mcp("recent_activities", limit=limit))
        finally:
            event.remove(Engine, "before_cursor_execute", record)
        assert len(rows) == limit and all(row["rpe_source"] == "athlete" for row in rows)
        return len(seen)

    assert statements(2) == statements(6)
