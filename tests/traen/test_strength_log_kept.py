"""WP9: un-ticking keeps the strength set log (WORKLOG D23).

The un-tick still deletes the manual activity (the owner's "untoggle = delete"), so load and stats
follow. The payload the athlete's sets live in stays, verbatim, in a row of its own that no read
reaches. A tick of the same planned session brings the sets and the duration back through the capture
route; a tick that carries sets wins per set and kept sets fill the rest; a recording that is the session
carries the sets from its first transform and keeps them on a retransform. A log that no longer fits the
plan comes back nowhere and refuses nothing. Nothing here is deleted.

Fixtures follow ``tests/traen/test_session_report_detach.py``: Garmin listing rows with their real keys,
the dashboard's REST calls, the clock at Copenhagen midday on Wednesday 14 October 2026. The form's half
is ``web/src/lib/strength.test.js`` and ``tests/traen/e2e/test_unticking_keeps_the_sets.py``.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import json
import threading
from zoneinfo import ZoneInfo

import pytest
import time_machine
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from structlog.testing import capture_logs
from typer.testing import CliRunner

from tests.traen.activity_fixtures import garmin_listing, sync_listing
from tests.traen.lock_wait import blocked_on_a_lock
from tests.traen.plan_seed import seed_week
from traen.app import tools
from traen.app.server import build_app
from traen.app.surface import use_tool_caller
from traen.cli import app as cli_app
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity, WithdrawnActivity
from traen.db.scoped import newest_withdrawn_log, withdrawn_log_sessions
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user, use_subject
from traen.enums import LoadBasis
from traen.interactions.session_report import get_session_report
from traen.interactions.session_report_write import put_session_report
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.session_report import SessionReportPatch
from traen.schemas.strength import StrengthCompletionLog, StrengthSetActual
from traen.schemas.swim_report import SwimReport, SwimSet
from traen.sync import manual, session_reports
from traen.sync.manual import (
    ManualLogError,
    delete_manual_activity,
    log_manual_activity,
    materialize_completion,
    remove_completion,
)
from traen.sync.service import SyncService

pytestmark = pytest.mark.fail_closed  # tests the server (tests/traen/conftest.py, runs_fail_closed)

SUBJECT = "wp9@example.invalid"
OTHER_SUBJECT = "wp9-other@example.invalid"
#: Wednesday 14 October 2026, midday on the athlete's clock (ISO week 2026-W42).
NOW = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen"))

STRENGTH = "s_str0000042"  # Monday, 10 minutes: squat × 2, thrust × 1
TUESDAY_STRENGTH = "s_str0000041"  # Tuesday, 10 minutes
BIKE = "s_bike000042"  # Wednesday, 90 minutes
SWIM = "s_swim000042"  # Monday, 60 minutes
MONDAY = "2026-10-12 08:00:00"
TUESDAY = "2026-10-13 08:00:00"

_COMPLETION = f"/api/sessions/{STRENGTH}/completion"
#: Made up, as every word in this file is.
_WORDS = "made-up words about a made-up session"


def _strength(
    session_id: str, day: str, *, title: str = "Lower strength", squat: tuple[str, str, str] | None = None,
    squat_sets: int = 2,
) -> str:
    squat_title, exercise_id, prescription_id = squat or ("Back squat", "back-squat", "lower-a-squat")
    return f"""\
  - id: {session_id}
    day: {day}
    sport: strength
    title: {title}
    purpose: maintain force capacity
    export_to_garmin: false
    prescription:
      description: restrained lower-body dose
      general_info:
        title: {title}
        purpose: maintain force capacity
        workout_type: lower
        estimated_duration_minutes: 10.0
        equipment_needed: [barbell]
        difficulty: 5
      blocks:
        - block_type: main
          title: Main lift
          format: {{kind: straight_sets}}
          items:
            - type: exercise
              title: {squat_title}
              program_exercise_id: {exercise_id}
              prescription_id: {prescription_id}
              priority: must_do
              dose: {{mode: reps, sets: {squat_sets}, reps: {{min: 5, max: 6}}, side: bilateral}}
              load_prescription: {{mode: kg, min: 80, max: 85}}
              effort_target: {{mode: rir, min: 2, max: 2}}
            - type: exercise
              title: Hip thrust
              program_exercise_id: hip-thrust
              prescription_id: lower-a-thrust
              priority: must_do
              dose: {{mode: reps, sets: 1, reps: {{min: 8, max: 10}}, side: bilateral}}
              load_prescription: {{mode: kg, min: 60, max: 70}}
              effort_target: {{mode: rir, min: 2, max: 2}}
"""


def _ride(session_id: str, day: str, title: str) -> str:
    return f"""\
  - id: {session_id}
    day: {day}
    sport: bike
    title: {title}
    purpose: aerobic base
    prescription:
      description: Long aerobic ride.
      general_info:
        title: {title}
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


_SWIM = f"""\
  - id: {SWIM}
    day: mon
    sport: swim
    title: CSS sets
    purpose: aerobic sets
    export_to_garmin: false
    prescription:
      description: aerobic swim
      general_info: {{title: CSS sets, purpose: aerobic, workout_type: aerobic_endurance,
        estimated_duration_minutes: 60.0, estimated_distance_meters: 1400.0,
        pool_length: "25m", difficulty: 4}}
      session_structure:
        - {{type: segment, name: Warm-up, intent: warmup, activity: easy_swim,
           prescription: {{mode: distance, distance_meters: 400.0}},
           targets: {{rpe: {{min: 2, max: 3}}}}}}
        - type: repeat
          name: Main
          intent: work
          repeat: {{count: 8, label: "8 × 100"}}
          children:
            - {{type: segment, name: 100 swim, activity: swim, intent: work,
               prescription: {{mode: distance, distance_meters: 100.0}},
               targets: {{rpe: {{min: 3, max: 4}}}}}}
            - {{type: segment, name: Rest, activity: rest, intent: recovery,
               recovery: {{style: wall_rest, guidance: 15 s}},
               prescription: {{mode: time, time_seconds: 15.0}}}}
"""


def _week(monday_strength: str | None = None) -> str:
    return (
        'iso_week: "2026-W42"\nsessions:\n'
        + (monday_strength or _strength(STRENGTH, "mon"))
        + _strength(TUESDAY_STRENGTH, "tue", title="Tuesday strength")
        + _ride(BIKE, "wed", "Z2 Endurance Ride")
        + _SWIM
    )


@pytest.fixture(autouse=True)
def _copenhagen_midday():
    with time_machine.travel(NOW, tick=False), use_tool_caller("mcp"):
        yield


@pytest.fixture(autouse=True)
def pick_up_errors(monkeypatch):
    """A pick-up that raises is swallowed, on purpose (the activity must persist), and leaves the row
    waiting, which is what several tests below assert: green for the wrong reason, unless a swallowed
    failure fails the test. The one test that means it empties the list."""
    errors: list[Exception] = []
    original = session_reports._attach_waiting_report

    def recording(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except Exception as exc:
            errors.append(exc)
            raise

    monkeypatch.setattr(session_reports, "_attach_waiting_report", recording)
    yield errors
    assert not errors, f"a pick-up failed and was swallowed: {errors}"


def _provision(subject: str):
    athlete_id = provision_user(subject)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    with use_subject(subject):
        seed_week(_week(), base_revision="new", reason="the week of the ticks")
    return athlete_id


@pytest.fixture
def athlete():
    return _provision(SUBJECT)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as c:
        yield c


# ── the sets, as the form sends them ────────────────────────────────────────


def _squat(set_index: int, *, reps: int = 5, load: float = 82.5, **extra) -> dict:
    return {
        "block_index": 0, "item_index": 0, "set_index": set_index, "title": "Back squat",
        "program_exercise_id": "back-squat", "prescription_id": "lower-a-squat", "mode": "reps", "actual_reps": reps,
        "actual_load": load, "load_unit": "kg", "load_semantics": "external", "side": "bilateral", "status": "done",
        **extra,
    }


def _thrust() -> dict:
    return {
        "block_index": 0, "item_index": 1, "set_index": 1, "title": "Hip thrust",
        "program_exercise_id": "hip-thrust", "prescription_id": "lower-a-thrust", "mode": "reps",
        "load_unit": "kg", "load_semantics": "external", "side": "bilateral", "status": "as_prescribed",
    }


def _stored(*sets: dict) -> list[dict]:
    """The sets as a payload and an answer hold them, every field present."""
    return [StrengthSetActual(**s).model_dump(mode="json") for s in sets]


def _capture(*sets: dict, **fields) -> StrengthCompletionLog:
    return StrengthCompletionLog(sets=list(sets), **fields)


_LOG = (_squat(1), _squat(2, reps=6, load=80.0), _thrust())


# ── the verbs ───────────────────────────────────────────────────────────────


def _tick(athlete_id, session_id: str = STRENGTH, **captures):
    with use_athlete(athlete_id), open_session() as s:
        return materialize_completion(s, session_id, **captures)


def _untick(athlete_id, session_id: str = STRENGTH):
    with use_athlete(athlete_id), open_session() as s:
        return remove_completion(s, session_id)


def _save(client, strength: dict) -> dict:
    """One save of the strength form: its answer's activity."""
    response = client.put(_COMPLETION, json={"completed": True, "strength": strength})
    assert response.status_code == 200, response.text
    return response.json()["activity"]


def _taken_back(client) -> dict:
    response = client.put(_COMPLETION, json={"completed": False})
    assert response.status_code == 200, response.text
    return response.json()["removed"]


def _logged_and_taken_back(client, *sets: dict, duration: int = 33, **words) -> dict:
    """A session logged through the form and un-ticked: the answer's echo."""
    _save(client, {"duration_minutes": duration, "sets": list(sets or _LOG), **words})
    return _taken_back(client)


def _plain_tick(client) -> dict:
    response = client.put(_COMPLETION, json={"completed": True})
    assert response.status_code == 200, response.text
    return response.json()["activity"]


def _report(athlete_id, key: str, *, source: str = "dashboard", **fields) -> None:
    with use_athlete(athlete_id), open_session() as s:
        put_session_report(s, key, SessionReportPatch(**fields), source=source)


# ── the rows ────────────────────────────────────────────────────────────────


def _kept(athlete_id) -> list[dict]:
    """Every kept row as its columns, the latest taken back first."""
    with use_athlete(athlete_id), open_session() as s:
        rows = s.execute(
            select(WithdrawnActivity).order_by(WithdrawnActivity.withdrawn_at.desc(), WithdrawnActivity.id.desc())
        ).scalars().all()
        return [{c.key: getattr(r, c.key) for c in WithdrawnActivity.__table__.columns} for r in rows]


def _plant(athlete_id, *, sets: list[dict] | None = None, session_id: str | None = STRENGTH,
           key: str = "man_0000planted", duration: int = 33, raw_data: dict | None = None, **columns) -> None:
    """A kept row as an un-tick leaves one, where a test needs its timing or its neighbours to be what no
    sequence of verbs reaches on its own, or a payload no write would leave."""
    payload = raw_data
    if payload is None:
        with use_athlete(athlete_id):
            payload = ManualActivityLog(
                sport="strength", title="Lower strength", date=dt.date(2026, 10, 12), duration_minutes=duration,
                load_score=30.0, load_basis="planned_session", strength_sets=sets if sets is not None else list(_LOG),
                source="dashboard",
            ).model_dump(mode="json")
    set_count = columns.pop("set_count", len(payload.get("strength_sets") or []))
    with use_athlete(athlete_id), open_session() as s:
        s.add(WithdrawnActivity(activity_key=key, session_id=session_id, set_count=set_count, raw_data=payload,
                                **columns))


def _raw_id(athlete_id, key: str):
    with use_athlete(athlete_id), open_session() as s:
        return s.execute(select(RawActivity.id).where(RawActivity.provider_activity_id == key)).scalar_one()


def _result(athlete_id, key: str) -> ActivityResult:
    with use_athlete(athlete_id), open_session() as s:
        result = s.execute(
            select(ActivityResult)
            .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == key)
        ).scalar_one()
        s.expunge(result)
        return result


def _reports(athlete_id) -> list[dict]:
    with use_athlete(athlete_id), open_session() as s:
        rows = s.execute(select(SessionReport)).scalars().all()
        return [{c.key: getattr(r, c.key) for c in SessionReport.__table__.columns} for r in rows]


#: What a read says of an activity, apart from the keys and stamps a new activity mints.
_COLUMNS = (
    "sport_type", "title", "started_at", "duration_minutes", "load_score", "load_basis", "rpe", "feel",
    "athlete_notes", "strength_sets", "planned_session_id", "generated_by", "data_tier",
)


def _columns(result: ActivityResult) -> dict:
    return {name: getattr(result, name) for name in _COLUMNS}


def _session_read(client, key: str | None) -> dict:
    """The session's screen, the new activity's key read as the old one's."""
    read = client.get(f"/api/plan/sessions/{STRENGTH}")
    assert read.status_code == 200, read.text
    body = json.dumps(read.json())
    return json.loads(body.replace(key, "THE-KEY")) if key else json.loads(body)


# ── Garmin listings ─────────────────────────────────────────────────────────


def _recording(activity_id: int, start_gmt: str = MONDAY, seconds: float = 600.0) -> dict:
    """A 10-minute strength recording, which the matcher links to the day's session and the band accepts."""
    return garmin_listing(activity_id, start_gmt, type_key="strength_training", seconds=seconds, name="Strength",
                          avg_hr=110.0)


def _short_recording(activity_id: int, start_gmt: str = MONDAY) -> dict:
    """Two minutes of strength, BH-04's commute in this sport: the matcher links it on the calendar alone."""
    return _recording(activity_id, start_gmt, seconds=120.0)


def _run(activity_id: int, start_gmt: str = MONDAY) -> dict:
    return garmin_listing(activity_id, start_gmt, type_key="running", seconds=2400.0, name="Copenhagen Running",
                          distance_m=7000.0, avg_hr=146.0)


def _retransform(athlete_id, key: str) -> None:
    with use_athlete(athlete_id), open_session() as s:
        raw = s.execute(select(RawActivity).where(RawActivity.provider_activity_id == key)).scalar_one()
        raw.processed = False
        SyncService(s, match_plan=True).transform_one(raw)


def _swim_report() -> SwimReport:
    return SwimReport.model_validate(dict(
        text="30 min\n400 warm up\n8x100 on 1:40, holding 1:25\n200 down",
        total_minutes=30, pool_length_m=25, css_seconds_per_100m=85.0, confirmed=True,
        sets=[
            SwimSet(order=1, label="400 warm up", intent="warmup", reps=1, rep_distance_m=400, rep_seconds=480,
                    stated=["rep_distance_m"]),
            SwimSet(order=2, label="8x100 on 1:40, holding 1:25", intent="work", reps=8, rep_distance_m=100,
                    rep_seconds=85, send_off_seconds=100, stated=["rep_distance_m", "rep_seconds", "send_off_seconds"]),
            SwimSet(order=3, label="200 down", intent="cooldown", reps=1, rep_distance_m=200, rep_seconds=240,
                    stated=["rep_distance_m"]),
        ],
    ))


def _concurrently(work) -> threading.Thread:
    return threading.Thread(target=contextvars.copy_context().run, args=(work,), daemon=True)


# ── the un-tick keeps the payload ───────────────────────────────────────────


def test_an_untick_keeps_the_payload_verbatim_and_says_how_many_sets(athlete, client):
    activity = _save(client, {"duration_minutes": 33, "sets": list(_LOG), "rpe": 7, "feel": 4, "notes": _WORDS})
    key = activity["activity_key"]
    raw_id = _raw_id(athlete, key)
    with use_athlete(athlete), open_session() as s:
        payload, as_text = s.execute(
            text("SELECT raw_data, raw_data::text FROM raw_activities WHERE id = :id"), {"id": raw_id}
        ).one()

    removed = _taken_back(client)

    assert removed["activity_key"] == key
    assert removed["kept_strength_sets"] == 3
    [row] = _kept(athlete)
    assert row["activity_key"] == key
    assert row["session_id"] == STRENGTH
    assert row["set_count"] == 3
    assert row["raw_data"] == payload
    assert (row["restored_to"], row["restored_at"]) == (None, None)
    assert row["withdrawn_at"] is not None
    with use_athlete(athlete), open_session() as s:
        kept_text = s.execute(text("SELECT raw_data::text FROM withdrawn_activities")).scalar_one()
        # The activity is gone, and load and stats with it: the raw and every row derived from it.
        assert s.execute(select(RawActivity)).scalars().all() == []
        assert s.execute(select(ActivityResult)).scalars().all() == []
    assert kept_text == as_text  # to the byte


def test_the_column_is_the_raw_payload_s_own_type(athlete):
    """The payload is kept as it is stored: ``json``, which keeps its text, as ``raw_activities`` holds it."""
    with use_athlete(athlete), open_session() as s:
        types = s.execute(text(
            "SELECT table_name, data_type FROM information_schema.columns WHERE column_name = 'raw_data' "
            "AND table_name IN ('raw_activities', 'withdrawn_activities')"
        )).all()
    assert sorted(tuple(row) for row in types) == [("raw_activities", "json"), ("withdrawn_activities", "json")]


def test_a_plain_tick_taken_back_is_kept_too_and_the_echo_says_nothing_of_it(athlete):
    """Every self-report the path deletes leaves its payload. No sets: nothing to come back, and no word on it."""
    first = _tick(athlete)
    removed = _untick(athlete)

    assert "kept_strength_sets" not in removed
    [row] = _kept(athlete)
    assert (row["activity_key"], row["session_id"], row["set_count"]) == (first.activity_key, STRENGTH, 0)
    assert row["raw_data"]["strength_sets"] is None

    again = _tick(athlete)  # nothing to bring back, and the row is not the tick's to take
    assert again.restored_sets is None
    assert _kept(athlete)[0]["restored_at"] is None


def test_a_tick_with_no_kept_log_is_what_it_was(athlete):
    """The other branch: no row at all, and a capture's sets are the capture's."""
    plain = _tick(athlete)
    with use_athlete(athlete), open_session() as s:
        payload = s.execute(select(RawActivity.raw_data)).scalar_one()
    assert plain.restored_sets is None and plain.report_reattached is None
    assert payload["strength_sets"] is None and payload["load_basis"] == "planned_session"
    assert plain.load_basis == "planned"
    assert _kept(athlete) == []

    captured = _tick(athlete, TUESDAY_STRENGTH, strength=_capture(duration_minutes=33))
    assert captured.restored_sets is None and captured.duration_minutes == 33
    assert _kept(athlete) == []


def test_an_untick_waits_out_a_save_in_flight_and_keeps_what_it_wrote(athlete):
    """The form's save holds the raw while it rebuilds the activity, with no report to hold it by. The
    un-tick waits for it and keeps that payload: one read before the wait would keep the log as it was,
    the sets the athlete just saved lost, and name a result that is gone."""
    _tick(athlete, strength=_capture(_squat(1)))
    outcome: list = []

    def untick() -> None:
        try:
            outcome.append(_untick(athlete))
        except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
            outcome.append(exc)

    taking_it_back = _concurrently(untick)
    with use_athlete(athlete), open_session() as s:
        materialize_completion(s, STRENGTH, strength=_capture(_squat(1), _squat(2, reps=6)))
        taking_it_back.start()
        assert blocked_on_a_lock(lambda: not taking_it_back.is_alive()), "the un-tick did not wait for the save"
    taking_it_back.join(timeout=60)

    assert not taking_it_back.is_alive() and not isinstance(outcome[0], BaseException), outcome
    [row] = _kept(athlete)
    assert row["raw_data"]["strength_sets"] == _stored(_squat(1), _squat(2, reps=6))
    assert row["set_count"] == 2
    assert outcome[0]["kept_strength_sets"] == 2
    with use_athlete(athlete), open_session() as s:
        assert s.execute(select(ActivityResult)).scalars().all() == []


def test_two_unticks_at_once_keep_one_row(athlete):
    """A double-click on the way out. Both read the raw; the second waits for it, finds it gone and keeps nothing."""
    _tick(athlete, strength=_capture(*_LOG))
    barrier = threading.Barrier(2)
    outcome: list = []

    def request() -> None:
        try:
            with use_athlete(athlete), open_session() as s:
                raw = s.execute(select(RawActivity)).scalar_one()
                barrier.wait(timeout=30)
                outcome.append(manual._delete_rows_for_raw(s, raw))
        except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
            outcome.append(exc)

    threads = [_concurrently(request) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not any(isinstance(result, BaseException) for result in outcome), outcome
    assert sorted(len(result["deleted"]) for result in outcome) == [0, 1]
    assert sorted(result.get("kept_strength_sets", 0) for result in outcome) == [0, 3]
    assert len(_kept(athlete)) == 1


def test_an_untick_and_a_form_save_with_words_never_deadlock(athlete, monkeypatch):
    """The form's save on a ticked session (``complete_session``) holds the session's week and the raw it
    rewrites, then writes the record; the un-tick held the record (``_delete_rows_for_raw``) and then waited
    for the raw, so the two waited on each other and Postgres killed one (40P01). Forced here in that order:
    the save stops after its raw, the un-tick starts and waits, then the save writes its words. Each takes the
    self-report's week first now (``traen.db.locks``): the un-tick waits there holding nothing, and keeps the
    record as the save left it."""
    from traen.interactions import completion

    with use_athlete(athlete), open_session() as s:
        completion.complete_session(s, STRENGTH, strength=_capture(_squat(1), rpe=6))
    raw_held, go = threading.Event(), threading.Event()
    real = completion.put_session_report

    def write_words_later(*args, **kwargs):
        raw_held.set()
        go.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(completion, "put_session_report", write_words_later)
    outcome: dict = {}

    def run(name, work) -> threading.Thread:
        def call() -> None:
            try:
                with use_athlete(athlete), open_session() as s:
                    outcome[name] = work(s)
            except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
                outcome[name] = exc
        thread = _concurrently(call)
        thread.start()
        return thread

    saving = run("save", lambda s: completion.complete_session(s, STRENGTH, strength=_capture(_squat(1), rpe=8)))
    assert raw_held.wait(30)
    taking_back = run("untick", lambda s: remove_completion(s, STRENGTH))
    try:
        assert blocked_on_a_lock(lambda: not taking_back.is_alive()), "the un-tick did not wait for the save"
    finally:
        go.set()
        saving.join(timeout=60)
        taking_back.join(timeout=60)

    assert not any(isinstance(result, BaseException) for result in outcome.values()), outcome
    assert outcome["untick"]["detached_session_report"]["session_rpe"] == 8
    assert [(r["raw_activity_id"], r["session_rpe"]) for r in _reports(athlete)] == [(None, 8)]


# ── a plain tick brings the log back ────────────────────────────────────────


@pytest.mark.parametrize(
    "words",
    [{}, {"rpe": 7}, {"rpe": 7, "feel": 4, "notes": _WORDS}, {"notes": _WORDS}],
    ids=["no-words", "an-rpe", "all-the-words", "words-and-no-rpe"],
)
def test_a_plain_re_tick_restores_the_sets_and_the_duration_and_reads_as_it_did(athlete, client, words):
    """Load included, on either rung: an RPE reads the capture's RPE ladder, no RPE the plan's estimate."""
    first = _save(client, {"duration_minutes": 33, "sets": list(_LOG), **words})
    before = _columns(_result(athlete, first["activity_key"]))
    read_before = _session_read(client, first["activity_key"])
    assert before["load_basis"] == (LoadBasis.RPE if "rpe" in words else LoadBasis.PLANNED)
    assert read_before["execution"]["strength"]["logged_set_count"] == 3
    _taken_back(client)
    assert _session_read(client, None)["activity_key"] is None

    again = _plain_tick(client)

    assert again["activity_key"] != first["activity_key"]
    assert again["restored_sets"] == _stored(*_LOG)
    assert again["strength_sets_count"] == 3
    assert again["duration_minutes"] == 33
    assert again["report_reattached"] is (True if words else None)
    assert _columns(_result(athlete, again["activity_key"])) == before
    assert _session_read(client, again["activity_key"]) == {**read_before, "activity_key": "THE-KEY"}

    _retransform(athlete, again["activity_key"])  # the payload holds it: a replay brings it back
    assert _columns(_result(athlete, again["activity_key"])) == before


def test_the_row_stays_as_history_naming_what_took_it_back(athlete, client):
    _logged_and_taken_back(client)
    [waiting] = _kept(athlete)

    again = _plain_tick(client)

    [row] = _kept(athlete)
    assert row["restored_to"] == again["activity_key"]
    assert row["restored_at"] is not None
    moved = {"restored_to", "restored_at"}
    assert {k: v for k, v in row.items() if k not in moved} == {k: v for k, v in waiting.items() if k not in moved}


def test_an_rpe_only_the_report_holds_takes_the_restored_log_to_the_capture_s_ladder(athlete, client):
    """The route the brief names: as if a capture had come, so the load follows the capture's ladder. A tick
    freezes the plan's load and an RPE mirrored afterwards now replaces it (this pinned the plan on purpose
    until the finish list, D106; science pre-review R1 item 3: a reported RPE outranks the plan's estimate
    whichever path delivered it); the restored log reads that RPE as a capture would, on the save that would
    have upgraded the same row."""
    first = _save(client, {"duration_minutes": 33, "sets": list(_LOG)})
    with use_subject(SUBJECT):
        tools.record_session_report(first["activity_key"], {"session_rpe": 6})
    assert _result(athlete, first["activity_key"]).load_basis == LoadBasis.RPE
    _taken_back(client)

    again = _plain_tick(client)

    assert again["report_reattached"] is True
    result = _result(athlete, again["activity_key"])
    assert (result.rpe, result.load_basis) == (6, LoadBasis.RPE)


def test_a_repeat_tick_restores_nothing_twice(athlete, client):
    _logged_and_taken_back(client)
    again = _plain_tick(client)
    rows = _kept(athlete)

    second = _plain_tick(client)

    assert second["activity_key"] == again["activity_key"]
    assert second["restored_sets"] is None
    assert _kept(athlete) == rows
    assert _result(athlete, again["activity_key"]).strength_sets == _stored(*_LOG)


def test_a_repeat_save_upgrades_the_row_and_restores_nothing(athlete, client):
    """The found-existing path: a capture there is the capture, as it always was."""
    _logged_and_taken_back(client)
    _plain_tick(client)
    rows = _kept(athlete)

    second = _save(client, {"duration_minutes": 33, "sets": [_squat(1)]})

    assert second["restored_sets"] is None
    assert second["strength_sets_count"] == 1
    assert _kept(athlete) == rows


def test_tick_and_untick_over_and_over_keep_a_row_each_and_the_latest_comes_back(athlete, client):
    _logged_and_taken_back(client)
    first_back = _plain_tick(client)
    _taken_back(client)
    second_back = _plain_tick(client)

    newest, oldest = _kept(athlete)
    assert newest["activity_key"] == first_back["activity_key"]
    assert newest["restored_to"] == second_back["activity_key"]
    assert oldest["restored_to"] == first_back["activity_key"]
    assert second_back["restored_sets"] == _stored(*_LOG)


# ── a tick that carries sets ────────────────────────────────────────────────


def test_a_capture_tick_wins_per_set_and_kept_sets_fill_the_rest(athlete, client):
    _logged_and_taken_back(client)
    capture = _squat(2, reps=4, load=75.0)

    activity = _save(client, {"duration_minutes": 28, "sets": [capture]})

    assert activity["restored_sets"] == _stored(_squat(1), _thrust())  # only those that came from the row
    assert activity["strength_sets_count"] == 3
    assert activity["duration_minutes"] == 28  # the capture's
    result = _result(athlete, activity["activity_key"])
    assert result.strength_sets == _stored(_squat(1), capture, _thrust())  # sorted by coordinate
    assert result.duration_minutes == 28
    [row] = _kept(athlete)
    assert row["restored_to"] == activity["activity_key"]

    replaced = _save(client, {"duration_minutes": 28, "sets": [capture]})  # the next save is a whole log again

    assert replaced["activity_key"] == activity["activity_key"]
    assert replaced["restored_sets"] is None
    assert _result(athlete, activity["activity_key"]).strength_sets == _stored(capture)
    assert _kept(athlete) == [row]


def test_a_capture_with_no_duration_takes_the_kept_one(athlete, client):
    _logged_and_taken_back(client, duration=37)
    activity = _save(client, {"sets": [_squat(1, reps=6)]})
    assert activity["duration_minutes"] == 37
    assert _result(athlete, activity["activity_key"]).duration_minutes == 37


def test_a_capture_with_no_duration_leaves_an_existing_completion_s_own(athlete, client):
    """The form says a duration only once it holds one (``serializeStrengthDraft``), so a save from a form that never
    did keeps what is there, where the plan's default used to overwrite it."""
    first = _save(client, {"duration_minutes": 28, "sets": [_squat(1)]})

    again = _save(client, {"sets": [_squat(1), _squat(2)]})

    assert again["activity_key"] == first["activity_key"]
    assert again["duration_minutes"] == 28
    assert _result(athlete, first["activity_key"]).duration_minutes == 28


def test_log_all_s_two_saves_end_where_its_one_save_did_with_no_kept_log(athlete):
    """WORKLOG D25: "Log all sets" on a fresh session saves what is stated, then confirms the rest. With nothing kept
    that costs one extra write and changes nothing: the same sets, the plan's duration, the same load."""
    twin = _provision(OTHER_SUBJECT)
    confirmed = [
        {**_squat(number), "status": "as_prescribed", "actual_reps": None, "actual_load": None} for number in (1, 2)
    ] + [_thrust()]

    one = _tick(athlete, strength=_capture(*confirmed, duration_minutes=10))
    _tick(twin, strength=_capture())
    two = _tick(twin, strength=_capture(*confirmed))

    assert _columns(_result(twin, two.activity_key)) == _columns(_result(athlete, one.activity_key))
    assert _result(twin, two.activity_key).duration_minutes == 10


def test_a_capture_of_no_sets_restores_everything(athlete, client):
    """The form's first save on a blank log with only a word in it, and the first of "Log all sets"'s two saves."""
    _logged_and_taken_back(client)

    activity = _save(client, {"sets": []})

    assert activity["restored_sets"] == _stored(*_LOG)
    assert activity["duration_minutes"] == 33
    assert _result(athlete, activity["activity_key"]).strength_sets == _stored(*_LOG)


def test_a_capture_that_states_every_kept_set_answers_that_nothing_came_back(athlete, client):
    """Its log is the whole log, so no set came from the row, and the row is spent: a later un-tick keeps this log,
    and the older one must not come back behind it."""
    _logged_and_taken_back(client)
    capture = (_squat(1, reps=4), _squat(2, reps=4), _thrust())

    activity = _save(client, {"duration_minutes": 28, "sets": list(capture)})

    assert activity["restored_sets"] is None
    assert _result(athlete, activity["activity_key"]).strength_sets == _stored(*capture)
    [row] = _kept(athlete)
    assert row["restored_to"] == activity["activity_key"]


def test_a_capture_s_words_behave_as_they_did_and_the_report_is_its_own(athlete, client):
    """The report's rule: a value wins its field, a blank does not clear. The kept payload's own words stay
    in the row: the report is where they come back from."""
    _logged_and_taken_back(client, rpe=6, feel=4, notes=_WORDS)
    assert _kept(athlete)[0]["raw_data"]["rpe"] == 6

    activity = _save(client, {"sets": [_squat(1, reps=6)], "rpe": 8, "notes": None})

    assert activity["report_reattached"] is True
    report = client.get(f"/api/activities/{activity['activity_key']}/report").json()["report"]
    assert (report["session_rpe"], report["feel"], report["notes"]) == (8, 4, _WORDS)
    result = _result(athlete, activity["activity_key"])
    assert (result.rpe, result.athlete_notes, result.load_basis) == (8, _WORDS, LoadBasis.RPE)


def test_a_plain_tick_brings_back_no_word_the_report_does_not_hold(athlete):
    """A payload's words with no report row behind them (planted: an import, an older log) stay in the row."""
    payload = ManualActivityLog(
        sport="strength", title="Lower strength", date=dt.date(2026, 10, 12), duration_minutes=33, rpe=9, notes=_WORDS,
        strength_sets=list(_LOG), source="dashboard", timezone="Europe/Copenhagen",
    ).model_dump(mode="json")
    _plant(athlete, raw_data=payload)

    again = _tick(athlete)

    assert again.restored_sets is not None and again.rpe is None
    result = _result(athlete, again.activity_key)
    assert (result.rpe, result.athlete_notes, result.load_basis) == (None, None, LoadBasis.PLANNED)


def test_the_capture_s_own_refusals_stand_and_the_row_waits(athlete, client):
    _logged_and_taken_back(client)
    rows = _kept(athlete)

    refused = client.put(_COMPLETION, json={"completed": True, "strength": {"sets": [_squat(1, title="Front squat")]}})
    assert refused.status_code == 409
    assert "do not match the plan" in refused.json()["detail"]

    unknown = client.put(_COMPLETION, json={"completed": True, "strength": {"sets": [_squat(1, item_index=7)]}})
    assert unknown.status_code == 409
    assert _kept(athlete) == rows


def test_a_capture_may_still_log_a_set_beyond_the_prescription(athlete, client):
    """Its lookup is by exercise, not by set, and the shared helper leaves it so: the extra set stands beside
    what the row fills."""
    _logged_and_taken_back(client)
    extra = _squat(3, reps=3)
    activity = _save(client, {"sets": [extra]})
    assert _result(athlete, activity["activity_key"]).strength_sets == _stored(_squat(1), _squat(2, reps=6, load=80.0),
                                                                                extra, _thrust())


# ── a log that no longer fits ───────────────────────────────────────────────


def _reseed(week: str) -> None:
    with use_subject(SUBJECT):
        seed_week(week, reason="the plan changed")


@pytest.mark.parametrize("changed", [
    _strength(STRENGTH, "mon", squat=("Front squat", "front-squat", "lower-a-front")),
    _strength(STRENGTH, "mon", squat=("Front squat", "back-squat", "lower-a-squat")),
    _strength(STRENGTH, "mon", squat=("Back squat", "front-squat", "lower-a-squat")),
    _strength(STRENGTH, "mon", squat=("Back squat", "back-squat", "lower-a-front")),
    _strength(STRENGTH, "mon", squat_sets=1),
    _ride(STRENGTH, "mon", "Now a ride"),
], ids=["exercise-swapped", "title-changed", "exercise-id-changed", "prescription-id-changed", "set-count-lowered",
        "sport-changed"])
def test_a_plan_that_changed_restores_nothing_refuses_nothing_and_the_row_waits(athlete, client, changed):
    _logged_and_taken_back(client)
    rows = _kept(athlete)
    _reseed(_week(changed))

    activity = _plain_tick(client)

    assert activity["restored_sets"] is None
    assert activity["strength_sets_count"] == 0
    assert _result(athlete, activity["activity_key"]).strength_sets is None
    assert _kept(athlete) == rows


def test_a_plan_that_changed_elsewhere_still_restores(athlete, client):
    """The other branch: more sets planned, every kept set still where it was. The new one stays to log."""
    _logged_and_taken_back(client)
    _reseed(_week(_strength(STRENGTH, "mon", squat_sets=3)))

    activity = _plain_tick(client)

    assert activity["restored_sets"] == _stored(*_LOG)


def test_a_capture_on_a_changed_plan_is_the_capture_alone(athlete, client):
    _logged_and_taken_back(client)
    rows = _kept(athlete)
    _reseed(_week(_strength(STRENGTH, "mon", squat_sets=1)))

    activity = _save(client, {"sets": [_squat(1)]})

    assert activity["restored_sets"] is None
    assert _result(athlete, activity["activity_key"]).strength_sets == _stored(_squat(1))
    assert _kept(athlete) == rows


def test_a_set_beyond_the_plan_in_the_kept_log_is_a_set_that_does_not_fit(athlete, client):
    """The fit check is by the full coordinate, where the capture's is by the exercise."""
    _logged_and_taken_back(client, _squat(1), _squat(3))
    rows = _kept(athlete)

    assert _plain_tick(client)["restored_sets"] is None
    assert _kept(athlete) == rows


@pytest.mark.parametrize("payload", [
    {"sport": "strength", "strength_sets": [{"nonsense": True}], "notes": _WORDS},
    {"strength_sets": [_squat(1)], "notes": _WORDS},
    {"sport": "bike", "title": "Lower strength", "date": "2026-10-12", "duration_minutes": 33, "source": "dashboard",
     "strength_sets": [_squat(1)], "notes": _WORDS},
], ids=["sets-that-no-longer-validate", "no-log-at-all", "sets-on-another-sport"])
def test_a_payload_that_no_longer_validates_refuses_nothing_and_says_nothing_of_the_athlete(athlete, client, payload):
    _plant(athlete, raw_data=payload, set_count=1)
    rows = _kept(athlete)

    with capture_logs() as logs:
        activity = _plain_tick(client)

    assert activity["restored_sets"] is None
    assert _kept(athlete) == rows
    said = [entry for entry in logs if "kept" in str(entry.get("event"))]
    assert said, logs  # it does say so
    assert _WORDS not in str(logs) and "nonsense" not in str(logs)
    assert rows[0]["activity_key"] in str(said)


def test_a_set_that_does_not_fit_is_logged_as_ids_and_counts_only(athlete, client):
    _logged_and_taken_back(client, _squat(1, notes=_WORDS), _squat(3))

    with capture_logs() as logs:
        _plain_tick(client)

    said = [entry for entry in logs if "kept" in str(entry.get("event"))]
    assert said, logs
    assert _WORDS not in str(logs) and "Back squat" not in str(logs)


# ── several rows, and two ticks ─────────────────────────────────────────────


def test_the_newest_kept_row_wins_and_the_older_ones_stay(athlete, client):
    _logged_and_taken_back(client, _squat(1, reps=5))
    with use_subject(SUBJECT):
        logged = tools.log_activity("strength", "Lower strength", "2026-10-12", 10,
                                    strength_sets=_stored(_squat(1, reps=6)))
        assert tools.delete_logged_activity(logged["activity_key"])["kept_strength_sets"] == 1
    newer, older = _kept(athlete)
    assert newer["activity_key"] == logged["activity_key"]

    activity = _plain_tick(client)

    assert activity["restored_sets"] == _stored(_squat(1, reps=6))
    newer, older = _kept(athlete)
    assert newer["restored_to"] == activity["activity_key"]
    assert (older["restored_to"], older["restored_at"]) == (None, None)


def test_a_newest_row_that_does_not_fit_leaves_every_row_waiting(athlete, client):
    """The newest is the athlete's latest account. An older log does not come back in its place."""
    _plant(athlete, sets=[_squat(1)], key="man_00000older")
    _plant(athlete, sets=[_squat(9)], key="man_00000newer")
    rows = _kept(athlete)

    assert _plain_tick(client)["restored_sets"] is None
    assert _kept(athlete) == rows


def test_a_row_of_another_session_is_not_the_newest_of_this_one(athlete, client):
    _logged_and_taken_back(client)
    _plant(athlete, session_id=TUESDAY_STRENGTH, key="man_0000tuesday")

    assert _plain_tick(client)["restored_sets"] == _stored(*_LOG)
    assert [row["restored_at"] is None for row in _kept(athlete)].count(True) == 1
    with use_athlete(athlete), open_session() as s:
        assert withdrawn_log_sessions(s) == {TUESDAY_STRENGTH}


def test_the_finders_read_only_rows_that_can_come_back(athlete):
    _plant(athlete, sets=[], session_id=BIKE, key="man_000000none")  # nothing to come back
    _plant(athlete, session_id=None, key="man_00nosession")  # nowhere to come back to
    _plant(athlete, session_id=TUESDAY_STRENGTH, key="man_0000000back", restored_to="man_1", restored_at=func.now())
    _plant(athlete, session_id=STRENGTH, key="man_00000waiting")

    with use_athlete(athlete), open_session() as s:
        assert withdrawn_log_sessions(s) == {STRENGTH}
        assert newest_withdrawn_log(s, STRENGTH).activity_key == "man_00000waiting"
        assert newest_withdrawn_log(s, BIKE) is None
        assert newest_withdrawn_log(s, TUESDAY_STRENGTH) is None


@pytest.mark.parametrize("older", [False, True], ids=["one-row", "an-older-row-too"])
def test_two_ticks_at_once_restore_once(athlete, client, older):
    """A double-click. Both are past the look for an existing completion when they reach the row: the second
    waits on its lock and finds it spent, loses the claim, and answers with the winner's activity. It may have
    locked an older row by then, and touches it no more than the claim it lost."""
    _save(client, {"duration_minutes": 33, "sets": list(_LOG)})
    if older:  # taken back before this one: a first save would have taken a row already there
        _plant(athlete, sets=[_squat(1, reps=6)], key="man_00000older")
    _taken_back(client)

    barrier = threading.Barrier(2)
    original = manual.newest_withdrawn_log
    out: dict = {}

    def barriered(*args, **kwargs):
        barrier.wait(timeout=30)
        return original(*args, **kwargs)

    def request(name: str) -> None:
        try:
            with use_athlete(athlete), open_session() as s:
                out[name] = materialize_completion(s, STRENGTH)
        except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
            out[name] = exc

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(manual, "newest_withdrawn_log", barriered)
        # The tick's week lock queues the two before either looks (`plan_match.lock_plan_week`);
        # lifted, so that they do race to the row.
        patch.setattr(manual, "lock_plan_week", lambda _db, _day: True)
        threads = [_concurrently(lambda n=name: request(n)) for name in ("a", "b")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

    assert not any(isinstance(result, BaseException) for result in out.values()), out
    assert out["a"].activity_key == out["b"].activity_key
    assert sorted(bool(result.restored_sets) for result in out.values()) == [False, True]
    with use_athlete(athlete), open_session() as s:
        assert len(s.execute(select(RawActivity)).scalars().all()) == 1
    assert _result(athlete, out["a"].activity_key).strength_sets == _stored(*_LOG)
    restored = [row for row in _kept(athlete) if row["restored_at"] is not None]
    assert [row["restored_to"] for row in restored] == [out["a"].activity_key]
    if older:
        assert [row["activity_key"] for row in _kept(athlete) if row["restored_at"] is None] == ["man_00000older"]


def test_a_recording_arriving_while_a_tick_holds_the_row_leaves_it_to_the_tick(athlete, client):
    """The claim serializes two ticks, and the session's week lock a tick and a recording
    (``plan_match.lock_plan_week``): the tick takes it first, and the recording's match before it looks for the
    log, so the recording waits and then finds the log taken rather than both holding it. The kept row's own
    lock stands behind the week's."""
    _logged_and_taken_back(client)
    outcome: list = []

    def sync() -> None:
        try:
            outcome.append(sync_listing(athlete, _recording(21500000401)))
        except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
            outcome.append(exc)

    recording = _concurrently(sync)
    with use_athlete(athlete), open_session() as s:
        tick = materialize_completion(s, STRENGTH)  # holds the week and the row until this transaction commits
        recording.start()
        assert blocked_on_a_lock(lambda: not recording.is_alive()), "the recording did not wait for the tick"
    recording.join(timeout=60)

    assert not recording.is_alive() and not isinstance(outcome[0], BaseException), outcome
    [row] = _kept(athlete)
    assert row["restored_to"] == tick.activity_key
    assert _result(athlete, outcome[0]).strength_sets is None


# ── a tick refused ──────────────────────────────────────────────────────────


def test_a_re_tick_refused_as_a_day_ahead_leaves_the_row(athlete, client):
    """The refusal comes before anything moves: the row waits, unchanged."""
    _logged_and_taken_back(client)
    rows = _kept(athlete)
    with time_machine.travel(NOW - dt.timedelta(days=5), tick=False):
        with pytest.raises(ManualLogError, match="after today"):
            _tick(athlete)
    assert _kept(athlete) == rows


def test_a_re_tick_refused_by_a_recording_leaves_the_row(athlete, client):
    """The device lock answers the tick. A short recording, linked and not the session, is one that holds the lock
    without taking the log."""
    _logged_and_taken_back(client)
    sync_listing(athlete, _short_recording(21500000402))
    rows = _kept(athlete)
    with pytest.raises(ManualLogError, match="already recorded by a synced activity"):
        _tick(athlete)
    assert _kept(athlete) == rows


# ── delete by key ───────────────────────────────────────────────────────────


def test_deleting_a_tick_by_key_keeps_the_payload_and_a_tick_brings_it_back(athlete, client):
    activity = _save(client, {"duration_minutes": 33, "sets": list(_LOG)})
    with use_athlete(athlete), open_session() as s:
        summary = delete_manual_activity(s, activity["activity_key"])

    assert summary["kept_strength_sets"] == 3
    [row] = _kept(athlete)
    assert (row["activity_key"], row["session_id"]) == (activity["activity_key"], STRENGTH)

    assert _plain_tick(client)["restored_sets"] == _stored(*_LOG)


def test_deleting_a_logged_activity_that_matched_a_session_remembers_the_session(athlete, client):
    """``delete_logged_activity``, the tool behind the verb: a log the matcher linked to a session it would be
    taken for came from that session."""
    with use_subject(SUBJECT):
        logged = tools.log_activity("strength", "Lower strength", "2026-10-12", 10, strength_sets=_stored(_squat(1)))
        summary = tools.delete_logged_activity(logged["activity_key"])
    assert summary["kept_strength_sets"] == 1
    assert _kept(athlete)[0]["session_id"] == STRENGTH

    assert _plain_tick(client)["restored_sets"] == _stored(_squat(1))


def test_a_self_report_with_no_plan_session_stays_with_nothing_to_return_to(athlete, client):
    with use_subject(SUBJECT):
        logged = tools.log_activity("strength", "Home strength", "2026-10-11", 30, strength_sets=_stored(_squat(1)))
        summary = tools.delete_logged_activity(logged["activity_key"])

    assert summary["kept_strength_sets"] == 1
    [row] = _kept(athlete)
    assert (row["activity_key"], row["session_id"]) == (logged["activity_key"], None)

    assert _plain_tick(client)["restored_sets"] is None
    assert _kept(athlete)[0]["restored_at"] is None
    with use_athlete(athlete), open_session() as s:
        assert withdrawn_log_sessions(s) == set()


def test_a_short_log_on_the_session_s_day_does_not_leave_its_sets_for_the_session(athlete, client):
    """BH-04 from the other side, as the report has it. The matcher links a short log to the day's session on the
    calendar alone; it is not the session, so its payload remembers none, and a tick of the session takes nothing."""
    with use_subject(SUBJECT):
        logged = tools.log_activity("strength", "A few squats", "2026-10-12", 2, strength_sets=_stored(_squat(1)))
    assert _result(athlete, logged["activity_key"]).planned_session_id is not None  # linked
    with use_subject(SUBJECT):
        tools.delete_logged_activity(logged["activity_key"])

    assert _kept(athlete)[0]["session_id"] is None
    assert _plain_tick(client)["restored_sets"] is None


def test_a_superseded_self_report_is_still_refused_on_delete_and_nothing_is_kept(athlete):
    with use_subject(SUBJECT):
        logged = tools.log_activity("strength", "Lower strength", "2026-10-12", 10, strength_sets=_stored(_squat(1)))
    recording = sync_listing(athlete, _recording(21500000403))
    with use_athlete(athlete), open_session() as s:
        assert s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == logged["activity_key"])
        ).scalar_one() == recording

    with use_athlete(athlete), open_session() as s:
        with pytest.raises(ManualLogError, match="nothing to delete"):
            delete_manual_activity(s, logged["activity_key"])

    assert _kept(athlete) == []
    assert _result(athlete, recording).strength_sets == _stored(_squat(1))


# ── no swim report comes back ───────────────────────────────────────────────


def test_a_swim_report_is_kept_and_does_not_come_back(athlete):
    """Owner's D23: only the set log and its duration come back. The swim's words and its parse survive in
    ``swim_parse_jobs``, which can write the report again, and a tick that re-wrote it from here would claim
    the athlete confirmed it a second time; the payload is kept so nothing is lost meanwhile."""
    swim = _tick(athlete, SWIM, swim_report=_swim_report())
    with use_athlete(athlete), open_session() as s:
        payload = s.execute(select(RawActivity.raw_data)).scalar_one()

    removed = _untick(athlete, SWIM)

    assert "kept_strength_sets" not in removed
    [row] = _kept(athlete)
    assert (row["activity_key"], row["session_id"], row["set_count"]) == (swim.activity_key, SWIM, 0)
    assert row["raw_data"] == payload
    assert row["raw_data"]["swim_report"]["sets"]

    again = _tick(athlete, SWIM)

    assert again.swim_sets_count == 0 and again.restored_sets is None
    with use_athlete(athlete), open_session() as s:
        current = s.execute(
            select(RawActivity.raw_data).where(RawActivity.provider_activity_id == again.activity_key)
        ).scalar_one()
    assert current["swim_report"] is None
    assert _kept(athlete)[0]["restored_at"] is None


# ── a recording ─────────────────────────────────────────────────────────────


def test_a_recording_after_an_untick_carries_the_sets_and_a_retransform_keeps_them(athlete, client):
    """Sets only: the watch's measurements stay the watch's, and the kept payload's words do not ride along."""
    _logged_and_taken_back(client)
    twin_listing = _recording(21500000410)

    recording = sync_listing(athlete, twin_listing)

    result = _result(athlete, recording)
    assert result.strength_sets == _stored(*_LOG)
    assert result.duration_minutes == 10  # the recording's, never the log's 33
    assert result.planned_session_id is not None
    assert (result.rpe, result.feel, result.athlete_notes) == (None, None, None)
    [row] = _kept(athlete)
    assert row["restored_to"] == recording
    assert row["restored_at"] is not None
    with use_subject(SUBJECT):
        assert tools.activity_detail(recording)["strength_sets"] == _stored(*_LOG)

    rows = _kept(athlete)
    _retransform(athlete, recording)

    assert _result(athlete, recording).strength_sets == _stored(*_LOG)
    assert _kept(athlete) == rows  # a replay moves no row


def test_the_kept_payload_s_words_do_not_ride_on_the_recording(athlete):
    payload = ManualActivityLog(
        sport="strength", title="Lower strength", date=dt.date(2026, 10, 12), duration_minutes=33, rpe=9, feel=2,
        notes=_WORDS, strength_sets=list(_LOG), source="dashboard", timezone="Europe/Copenhagen",
    ).model_dump(mode="json")
    _plant(athlete, raw_data=payload)

    recording = sync_listing(athlete, _recording(21500000411))

    result = _result(athlete, recording)
    assert result.strength_sets == _stored(*_LOG)
    assert (result.rpe, result.feel, result.athlete_notes) == (None, None, None)

    _retransform(athlete, recording)
    result = _result(athlete, recording)
    assert (result.rpe, result.feel, result.athlete_notes) == (None, None, None)


def test_what_the_recording_measured_is_the_same_with_a_log_waiting_or_without(athlete):
    """The device write path's output, but for the sets: a twin athlete, the same listing, no kept row."""
    twin = _provision(OTHER_SUBJECT)
    _plant(athlete)

    listing = _recording(21500000412)
    mine, theirs = sync_listing(athlete, listing), sync_listing(twin, listing)

    moved = {"id", "raw_activity_id", "athlete_id", "created_at", "updated_at", "strength_sets"}
    columns = [c.key for c in ActivityResult.__mapper__.columns if c.key not in moved]
    a, b = _result(athlete, mine), _result(twin, theirs)
    assert {name: getattr(a, name) for name in columns} == {name: getattr(b, name) for name in columns}
    assert a.strength_sets == _stored(*_LOG) and b.strength_sets is None


def test_a_short_recording_on_the_day_does_not_take_the_log_and_the_session_itself_then_does(athlete, client):
    """BH-04's commute: the matcher links it on the calendar alone, and the rule keeps it out."""
    _logged_and_taken_back(client)

    short = sync_listing(athlete, _short_recording(21500000413))

    result = _result(athlete, short)
    assert result.planned_session_id is not None  # linked, and not taken
    assert result.strength_sets is None
    assert _kept(athlete)[0]["restored_at"] is None

    recording = sync_listing(athlete, _recording(21500000414, start_gmt="2026-10-12 16:00:00"))
    assert _result(athlete, recording).strength_sets == _stored(*_LOG)


def test_a_recording_of_another_session_leaves_the_log_waiting(athlete, client):
    _logged_and_taken_back(client)

    tuesday = sync_listing(athlete, _recording(21500000415, start_gmt=TUESDAY))

    result = _result(athlete, tuesday)
    assert result.planned_session_id is not None
    assert result.strength_sets is None
    assert _kept(athlete)[0]["restored_at"] is None


def test_a_recording_with_no_plan_link_leaves_the_log_waiting(athlete, client):
    _logged_and_taken_back(client)

    run = sync_listing(athlete, _run(21500000416))

    assert _result(athlete, run).planned_session_id is None
    assert _kept(athlete)[0]["restored_at"] is None


def test_a_pass_without_plan_matching_takes_nothing(athlete, client):
    """No link to go by: the plain transform, which also corroborates no tick."""
    _logged_and_taken_back(client)
    with use_athlete(athlete), open_session() as s:
        listing = _recording(21500000417)
        raw = RawActivity(provider="garmin", provider_activity_id=str(listing["activityId"]), raw_data=listing,
                          generated_by="sync", processed=False)
        s.add(raw)
        s.flush()
        SyncService(s).transform_one(raw)
    assert _result(athlete, "21500000417").strength_sets is None
    assert _kept(athlete)[0]["restored_at"] is None


def test_a_recording_that_already_holds_sets_does_not_take_the_log(athlete, client):
    """A live self-report it superseded brought its own, and those are the account of this session."""
    _logged_and_taken_back(client)
    with use_subject(SUBJECT):
        logged = tools.log_activity("strength", "Lower strength", "2026-10-12", 10,
                                    strength_sets=_stored(_squat(1, reps=6)))

    recording = sync_listing(athlete, _recording(21500000418))

    with use_athlete(athlete), open_session() as s:
        assert s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == logged["activity_key"])
        ).scalar_one() == recording
    assert _result(athlete, recording).strength_sets == _stored(_squat(1, reps=6))
    assert _kept(athlete)[0]["restored_at"] is None

    _retransform(athlete, recording)
    assert _result(athlete, recording).strength_sets == _stored(_squat(1, reps=6))
    assert _kept(athlete)[0]["restored_at"] is None


def test_a_superseded_log_with_no_sets_leaves_the_sets_to_the_row_on_a_retransform(athlete, client):
    """The two sources of a retransform: a superseded self-report that supplied none does not cost the row's."""
    _logged_and_taken_back(client)
    with use_subject(SUBJECT):
        logged = tools.log_activity("strength", "Lower strength", "2026-10-12", 10)

    recording = sync_listing(athlete, _recording(21500000419))

    with use_athlete(athlete), open_session() as s:
        assert s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == logged["activity_key"])
        ).scalar_one() == recording
    assert _result(athlete, recording).strength_sets == _stored(*_LOG)
    _retransform(athlete, recording)
    assert _result(athlete, recording).strength_sets == _stored(*_LOG)


@pytest.mark.parametrize("changed", [
    _strength(STRENGTH, "mon", squat=("Front squat", "front-squat", "lower-a-front")),
    _strength(STRENGTH, "mon", squat_sets=1),
], ids=["exercise-swapped", "set-count-lowered"])
def test_a_recording_on_a_changed_plan_takes_nothing_and_the_row_waits(athlete, client, changed):
    _logged_and_taken_back(client)
    rows = _kept(athlete)
    _reseed(_week(changed))

    recording = sync_listing(athlete, _recording(21500000420))

    assert _result(athlete, recording).strength_sets is None
    assert _kept(athlete) == rows


def test_a_corrupt_payload_costs_the_recording_nothing(athlete):
    _plant(athlete, raw_data={"sport": "strength", "strength_sets": [{"nonsense": True}]}, set_count=1)
    rows = _kept(athlete)

    recording = sync_listing(athlete, _recording(21500000421))

    assert _result(athlete, recording).strength_sets is None
    assert _kept(athlete) == rows


def test_a_recording_of_another_sport_cannot_take_the_log(athlete):
    """A row naming a session that became a ride: the ride's recording is the session, and sets on it mean nothing."""
    _plant(athlete, session_id=BIKE)

    ride = sync_listing(athlete, garmin_listing(21500000422, "2026-10-14 08:00:00", type_key="road_biking",
                                                seconds=5100.0, name="Z2 Endurance", distance_m=44000.0, avg_hr=131.0))

    result = _result(athlete, ride)
    assert result.planned_session_id is not None and result.strength_sets is None
    assert _kept(athlete)[0]["restored_at"] is None


def test_only_a_recording_s_first_transform_picks_up_and_a_retransform_never_does(athlete):
    """A replay stays a replay. Both branches, on one session: the recording already there takes nothing it did
    not have; the next one to arrive takes the row."""
    existing = sync_listing(athlete, _recording(21500000423))
    assert _result(athlete, existing).planned_session_id is not None
    _plant(athlete)

    _retransform(athlete, existing)
    assert _result(athlete, existing).strength_sets is None
    assert _kept(athlete)[0]["restored_at"] is None

    arriving = sync_listing(athlete, _recording(21500000424, start_gmt="2026-10-12 16:00:00"))
    assert _result(athlete, arriving).strength_sets == _stored(*_LOG)
    assert _kept(athlete)[0]["restored_to"] == arriving


def test_a_failed_pick_up_never_costs_the_activity(athlete, monkeypatch, pick_up_errors):
    """Enrichment, like the plan match it follows: the activity persists, the row waits, and the next look can
    still find it."""
    import traen.db.scoped as scoped

    _plant(athlete)

    def broken(*args, **kwargs):
        raise RuntimeError("the read failed")

    monkeypatch.setattr(scoped, "newest_withdrawn_log", broken)
    recording = sync_listing(athlete, _recording(21500000425))

    assert [str(error) for error in pick_up_errors] == ["the read failed"]
    pick_up_errors.clear()
    result = _result(athlete, recording)
    assert result.load_score is not None and result.strength_sets is None
    assert _kept(athlete)[0]["restored_at"] is None


def test_a_failure_after_the_sets_went_on_costs_only_the_pick_up(athlete, monkeypatch, pick_up_errors):
    """The savepoint is the whole pick-up: nothing half done, on the row or on the activity."""
    _plant(athlete)
    original = session_reports.apply_strength_capture

    def applied_then_failed(activity, payload, *, words=True):
        original(activity, payload, words=words)
        raise RuntimeError("after the sets")

    monkeypatch.setattr(session_reports, "apply_strength_capture", applied_then_failed)
    recording = sync_listing(athlete, _recording(21500000426))

    assert [str(error) for error in pick_up_errors] == ["after the sets"]
    pick_up_errors.clear()
    assert _result(athlete, recording).strength_sets is None
    assert _kept(athlete)[0]["restored_at"] is None


# ── retransform ─────────────────────────────────────────────────────────────


def test_db_retransform_with_rows_present_replays_and_moves_nothing(athlete, client):
    """``traen db retransform``, the command. One row a recording took, one a tick took, one a recording of its very
    session arrived too late for, and every live row comes back as it was."""
    _plant(athlete, session_id=TUESDAY_STRENGTH, key="man_0000tuesday")
    taken = sync_listing(athlete, _recording(21500000430, start_gmt=TUESDAY))
    _logged_and_taken_back(client)
    tick = _plain_tick(client)
    arriving_first = sync_listing(athlete, garmin_listing(21500000431, "2026-10-14 08:00:00", type_key="road_biking",
                                                          seconds=5100.0, name="Z2 Endurance", distance_m=44000.0,
                                                          avg_hr=131.0))
    _plant(athlete, session_id=BIKE, key="man_00000waiting")
    rows = sorted(_kept(athlete), key=lambda row: row["activity_key"])
    assert [row["restored_at"] is None for row in rows].count(True) == 1

    def live() -> dict:
        return {key: _columns(_result(athlete, key)) for key in (taken, tick["activity_key"], arriving_first)}

    before = live()
    assert before[taken]["strength_sets"] == _stored(*_LOG)
    outcome = CliRunner().invoke(cli_app, ["db", "retransform", "--all-history", "--athlete", SUBJECT])

    assert outcome.exit_code == 0, outcome.output
    assert "marked 3; retransformed 3 ok, 0 failed" in outcome.output
    assert live() == before
    assert sorted(_kept(athlete), key=lambda row: row["activity_key"]) == rows


# ── the report and the sets are two things ──────────────────────────────────


@pytest.mark.parametrize("sets", [True, False], ids=["sets", "no-sets"])
@pytest.mark.parametrize("words", [True, False], ids=["report", "no-report"])
def test_a_tick_brings_back_each_of_them_on_its_own(athlete, client, sets, words):
    activity = _save(client, {"duration_minutes": 33, "sets": list(_LOG) if sets else []})
    if words:
        _report(athlete, activity["activity_key"], session_rpe=6, notes=_WORDS)
    removed = _taken_back(client)
    assert ("detached_session_report" in removed) is words
    assert ("kept_strength_sets" in removed) is sets

    again = _plain_tick(client)

    assert again["report_reattached"] is (True if words else None)
    assert again["restored_sets"] == (_stored(*_LOG) if sets else None)
    report = client.get(f"/api/activities/{again['activity_key']}/report").json()["report"]
    assert (report["notes"] if report else None) == (_WORDS if words else None)
    assert _result(athlete, again["activity_key"]).strength_sets == (_stored(*_LOG) if sets else None)


@pytest.mark.parametrize("sets", [True, False], ids=["sets", "no-sets"])
@pytest.mark.parametrize("words", [True, False], ids=["report", "no-report"])
def test_a_recording_picks_up_each_of_them_on_its_own(athlete, client, sets, words):
    activity = _save(client, {"duration_minutes": 33, "sets": list(_LOG) if sets else []})
    if words:
        _report(athlete, activity["activity_key"], session_rpe=6, notes=_WORDS)
    _taken_back(client)

    recording = sync_listing(athlete, _recording(21500000440))

    result = _result(athlete, recording)
    assert result.strength_sets == (_stored(*_LOG) if sets else None)
    with use_athlete(athlete), open_session() as s:
        view = get_session_report(s, recording)
    assert (view.notes if view else None) == (_WORDS if words else None)
    assert (_kept(athlete)[0]["restored_to"] == recording) is sets


def test_a_record_already_on_the_recording_keeps_the_report_out_and_not_the_sets(athlete, client):
    """The report's early return is the report's. A live self-report the recording supersedes brings its own record,
    and the sets still have their own gate: that self-report held none."""
    activity = _save(client, {"duration_minutes": 33, "sets": list(_LOG)})
    _report(athlete, activity["activity_key"], notes="the older words")
    _taken_back(client)
    with use_subject(SUBJECT):
        logged = tools.log_activity("strength", "Lower strength", "2026-10-12", 10, notes="the logged words")

    recording = sync_listing(athlete, _recording(21500000441))

    with use_athlete(athlete), open_session() as s:
        assert s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == logged["activity_key"])
        ).scalar_one() == recording
        assert get_session_report(s, recording).notes == "the logged words"
    assert _result(athlete, recording).strength_sets == _stored(*_LOG)
    detached = [row for row in _reports(athlete) if row["raw_activity_id"] is None]
    assert [row["notes"] for row in detached] == ["the older words"]


def test_words_the_recording_carried_keep_the_report_out_and_not_the_sets(athlete, client):
    """A log with no record leaves its words on the recording's columns: the report's second early return."""
    activity = _save(client, {"duration_minutes": 33, "sets": list(_LOG)})
    _report(athlete, activity["activity_key"], notes="the older words")
    _taken_back(client)
    with use_athlete(athlete), open_session() as s:
        log_manual_activity(s, ManualActivityLog(
            sport="strength", title="Lower strength", date=dt.date(2026, 10, 12), duration_minutes=10, rpe=5,
            source="mcp",
        ), match_plan=True)

    recording = sync_listing(athlete, _recording(21500000442))

    result = _result(athlete, recording)
    assert result.rpe == 5  # carried
    assert result.strength_sets == _stored(*_LOG)
    assert [row["raw_activity_id"] for row in _reports(athlete)] == [None]


def test_a_recording_holding_sets_still_picks_up_the_report(athlete, client):
    """The sets' gate is the sets': the other way round."""
    activity = _save(client, {"duration_minutes": 33, "sets": list(_LOG)})
    _report(athlete, activity["activity_key"], notes="the older words")
    _taken_back(client)
    with use_athlete(athlete), open_session() as s:
        log_manual_activity(s, ManualActivityLog(
            sport="strength", title="Lower strength", date=dt.date(2026, 10, 12), duration_minutes=10,
            strength_sets=_stored(_squat(1, reps=6)), source="mcp",
        ), match_plan=True)

    recording = sync_listing(athlete, _recording(21500000443))

    assert _result(athlete, recording).strength_sets == _stored(_squat(1, reps=6))
    assert _kept(athlete)[0]["restored_at"] is None
    with use_athlete(athlete), open_session() as s:
        assert get_session_report(s, recording).notes == "the older words"


# ── no read reaches a kept row ──────────────────────────────────────────────


def _every_read(client, live_key: str) -> dict:
    """What the dashboard and the athlete's Claude read about the athlete: the session's and the activity's screens,
    the lists, the week and the load, the measured brief."""
    paths = (
        "/api/today", "/api/snapshot", "/api/plan/weeks", f"/api/plan/sessions/{STRENGTH}", "/api/state",
        "/api/activities", f"/api/activity/{live_key}", f"/api/activities/{live_key}/report",
    )
    reads: dict = {}
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, path
        reads[path] = response.json()
    with use_subject(SUBJECT):
        reads |= {
            "athlete_overview": tools.athlete_overview(sections=["all"]),
            "recent_activities": tools.recent_activities(),
            "activity_detail": tools.activity_detail(live_key),
            "week_review": tools.week_review("2026-W42", detail=True),
            "training_load": tools.training_load(days=30, granularity="day"),
            "zone_distribution": tools.zone_distribution(),
            "list_interactions": tools.list_interactions(since="2026-10-01"),
            "session_context": tools.session_context(live_key),
            "plan_week": tools.plan_week(start=dt.date(2026, 10, 12)),
            "plan_session": tools.plan_session(STRENGTH),
            "sync_status": tools.sync_status(),
        }
    return reads


def test_a_session_logged_and_unticked_reads_as_if_it_never_happened(athlete, client):
    """Every read, byte for byte, against the same world before the tick. Nothing the row holds reaches any of them,
    and neither does anything of the activity it came from: load and stats for everything but the un-ticked session
    are what they were.

    The negative control is the last paragraph: the same reads show the same sets once they come back, so "not shown"
    is not the reads failing to look."""
    live = _tick(athlete, TUESDAY_STRENGTH)
    before = _every_read(client, live.activity_key)

    marked = _save(client, {"duration_minutes": 33, "sets": [_squat(1, reps=6, load=83.25, notes=_WORDS), _thrust()]})
    during = _every_read(client, live.activity_key)
    assert _WORDS in json.dumps(during[f"/api/plan/sessions/{STRENGTH}"])  # the words are there to be seen
    assert during[f"/api/plan/sessions/{STRENGTH}"]["activity_key"] == marked["activity_key"]
    assert client.get(f"/api/activity/{marked['activity_key']}").json()["strength_sets"]
    _taken_back(client)
    assert _kept(athlete)[0]["set_count"] == 2

    after = _every_read(client, live.activity_key)

    assert after == before
    assert _WORDS not in json.dumps(after) and "83.25" not in json.dumps(after)
    assert marked["activity_key"] not in json.dumps(after)

    assert client.get(f"/api/activity/{marked['activity_key']}").status_code == 404
    assert client.get(f"/api/activities/{marked['activity_key']}/report").status_code == 404
    with use_subject(SUBJECT), pytest.raises(Exception, match="no activity with key"):
        tools.record_session_report(marked["activity_key"], {"notes": "a late correction"})

    _plain_tick(client)
    back = _every_read(client, live.activity_key)
    assert _WORDS in json.dumps(back[f"/api/plan/sessions/{STRENGTH}"])
    assert "83.25" in json.dumps(back[f"/api/plan/sessions/{STRENGTH}"])


# ── row-level security ──────────────────────────────────────────────────────


def test_a_kept_row_is_only_its_own_athletes(athlete, client):
    """The same session id on two athletes' plans (the key is per athlete). Neither a finder, nor a tick, nor a
    recording of the other athlete's session, nor a direct statement crosses over."""
    other = _provision(OTHER_SUBJECT)
    _logged_and_taken_back(client)
    mine = _kept(athlete)

    with use_athlete(other), open_session() as s:
        assert s.execute(select(WithdrawnActivity)).scalars().all() == []
        assert withdrawn_log_sessions(s) == set() and newest_withdrawn_log(s, STRENGTH) is None
        assert s.execute(text("SELECT count(*) FROM withdrawn_activities")).scalar_one() == 0
    assert _tick(other).restored_sets is None
    _untick(other)
    assert [row["set_count"] for row in _kept(other)] == [0]
    recording = sync_listing(other, _recording(21500000450))
    assert _result(other, recording).strength_sets is None

    with use_athlete(other), open_session() as s:
        updated = s.execute(text("UPDATE withdrawn_activities SET restored_to = 'theirs', restored_at = now()"))
        assert updated.rowcount == 1  # their own, of the tick above
        s.rollback()
    with use_athlete(other), open_session() as s:
        deleted = s.execute(text("DELETE FROM withdrawn_activities WHERE activity_key = :key"),
                            {"key": mine[0]["activity_key"]})
        assert deleted.rowcount == 0
    with use_athlete(other), pytest.raises(DBAPIError, match="row-level security"), open_session() as s:
        s.execute(
            text(
                "INSERT INTO withdrawn_activities (id, athlete_id, activity_key, set_count, raw_data) "
                "VALUES (gen_random_uuid(), :mine, 'man_x', 1, '{}')"
            ),
            {"mine": athlete},
        )

    assert _kept(athlete) == mine
    with use_athlete(athlete), open_session() as s:
        assert withdrawn_log_sessions(s) == {STRENGTH}
        assert newest_withdrawn_log(s, STRENGTH).activity_key == mine[0]["activity_key"]


# ── the database says what a row may be ─────────────────────────────────────


@pytest.mark.parametrize("columns", [
    {"restored_to": "man_x"},
    {"restored_at": func.now()},
], ids=["a-key-and-no-stamp", "a-stamp-and-no-key"])
def test_a_row_is_restored_with_both_columns_or_with_neither(athlete, columns):
    with pytest.raises(IntegrityError, match="ck_withdrawn_activity_restored"):
        _plant(athlete, **columns)


def test_a_row_needs_a_key_a_count_and_a_payload(athlete):
    for missing in ("activity_key", "set_count"):
        values = {"activity_key": "man_x", "set_count": 0, "raw_data": {}}
        del values[missing]
        with pytest.raises(IntegrityError, match=missing):
            with use_athlete(athlete), open_session() as s:
                s.add(WithdrawnActivity(**values))
    with pytest.raises(IntegrityError, match="raw_data"):
        with use_athlete(athlete), open_session() as s:
            s.execute(text("INSERT INTO withdrawn_activities (id, activity_key, set_count) "
                           "VALUES (gen_random_uuid(), 'man_x', 0)"))


def test_a_later_supersession_does_not_flip_the_kept_sets_on_retransform(athlete, client):
    """F66: a recording took a kept log, and a self-report with sets of its own, kept beside it, is
    corroborated on a later pass. That pass leaves the kept sets on (the recording holds some), so a replay
    must too: ``traen db retransform`` replays rows identically (``AGENTS.md``). The self-report is written
    through the write verb's own overlap bypass: the tools refuse the overlap or mark it a separate session."""
    _logged_and_taken_back(client)
    recording = sync_listing(athlete, _recording(21500000431))
    assert _result(athlete, recording).strength_sets == _stored(*_LOG)
    with use_athlete(athlete), open_session() as s:
        beside = log_manual_activity(s, ManualActivityLog(
            sport="strength", title="Lower strength", date=dt.date(2026, 10, 12), duration_minutes=10,
            strength_sets=_stored(_squat(1, reps=6)), source="import",
        ), match_plan=True, allow_duplicate=True)

    _retransform(athlete, recording)  # the pass that corroborates it

    with use_athlete(athlete), open_session() as s:
        assert s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == beside.activity_key)
        ).scalar_one() == recording
    assert _result(athlete, recording).strength_sets == _stored(*_LOG)

    _retransform(athlete, recording)  # a replay of that pass
    assert _result(athlete, recording).strength_sets == _stored(*_LOG)
