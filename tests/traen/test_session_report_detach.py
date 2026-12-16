"""OD-8: un-ticking a session keeps its session report (WORKLOG D19).

The un-tick still deletes the manual activity (the owner's "untoggle = delete"), so load and stats
follow. The athlete's words stay, in a row linked to no activity that remembers which planned
session it came from. Only an attached report says anything about a session, so a detached row is
invisible to every reader; a new tick of the same session brings it back, a device recording that
IS the session picks it up, and neither ever overwrites a report already attached.

Fixtures follow ``tests/traen/test_manual_supersession.py``: Garmin listing rows with their real
keys, the dashboard's REST calls, the clock at Copenhagen midday on Wednesday 14 October 2026.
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
from typer.testing import CliRunner

from tests.traen.activity_fixtures import garmin_listing, sync_listing
from tests.traen.lock_wait import blocked_on_a_lock
from tests.traen.plan_seed import seed_week
from traen.analytics.week import get_week_summary
from traen.app import tools
from traen.app.server import build_app
from traen.app.surface import use_tool_caller
from traen.cli import app as cli_app
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity, WithdrawnActivity
from traen.db.scoped import detached_sessions, newest_detached_report, session_reports_by_raw_id
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user, use_subject
from traen.enums import LoadBasis, SportType
from traen.interactions.session_report import SessionReportError, get_session_report, reports_by_raw_id
from traen.interactions.session_report_write import put_session_report
from traen.memo import analytics_memo
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.session_report import SessionReportPatch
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

SUBJECT = "od8@example.invalid"
OTHER_SUBJECT = "od8-other@example.invalid"
#: Wednesday 14 October 2026, midday on the athlete's clock (ISO week 2026-W42).
NOW = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen"))

BIKE = "s_bike000042"  # Wednesday, 90 minutes
TUESDAY_BIKE = "s_bike000041"  # Tuesday, 90 minutes
STRENGTH = "s_str0000042"  # Monday
SWIM = "s_swim000042"  # Monday

_RIDE = """\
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

_WEEK = f"""\
iso_week: "2026-W42"
sessions:
  - id: {BIKE}
    day: wed
    sport: bike
    title: Z2 Endurance Ride
{_RIDE}\
  - id: {TUESDAY_BIKE}
    day: tue
    sport: bike
    title: Tuesday Endurance Ride
{_RIDE}\
  - id: {STRENGTH}
    day: mon
    sport: strength
    title: Lower strength
    purpose: maintain force capacity
    export_to_garmin: false
    prescription:
      description: restrained lower-body dose
      general_info:
        title: Lower strength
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
              title: Back squat
              program_exercise_id: back-squat
              prescription_id: lower-a-squat
              priority: must_do
              dose: {{mode: reps, sets: 1, reps: {{min: 5, max: 6}}, side: bilateral}}
              load_prescription: {{mode: kg, min: 80, max: 85}}
              effort_target: {{mode: rir, min: 2, max: 2}}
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

#: A report's content and bookkeeping, what a detach and a re-attach leave exactly as they were.
_KEPT = (
    "id", "athlete_id", "session_rpe", "feel", "notes", "carbs_g", "fluid_ml", "sodium_mg", "gi_severity", "gi_note",
    "fuelling_note", "source", "updated_by", "created_at", "updated_at",
)


@pytest.fixture(autouse=True)
def _copenhagen_midday():
    with time_machine.travel(NOW, tick=False), use_tool_caller("mcp"):
        yield


@pytest.fixture(autouse=True)
def pick_up_errors(monkeypatch):
    """A pick-up that raises is swallowed, on purpose (the activity must persist), and leaves the
    row detached, which is what several tests below assert: green for the wrong reason, unless a
    swallowed failure fails the test. The one test that means it empties the list."""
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
        seed_week(_WEEK, base_revision="new", reason="the week of the ticks")
    return athlete_id


@pytest.fixture
def athlete():
    return _provision(SUBJECT)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as c:
        yield c


def _tick(athlete_id, session_id: str, **captures):
    with use_athlete(athlete_id), open_session() as s:
        return materialize_completion(s, session_id, **captures)


def _untick(athlete_id, session_id: str):
    with use_athlete(athlete_id), open_session() as s:
        return remove_completion(s, session_id)


def _report(athlete_id, key: str, *, source: str = "dashboard", **fields) -> None:
    with use_athlete(athlete_id), open_session() as s:
        put_session_report(s, key, SessionReportPatch(**fields), source=source)


def _rows(athlete_id) -> list[dict]:
    """Every stored report as its columns, the athlete's latest write first."""
    with use_athlete(athlete_id), open_session() as s:
        rows = s.execute(
            select(SessionReport).order_by(SessionReport.updated_at.desc(), SessionReport.id.desc())
        ).scalars().all()
        return [{c.key: getattr(r, c.key) for c in SessionReport.__table__.columns} for r in rows]


def _kept(row: dict) -> dict:
    return {name: row[name] for name in _KEPT}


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


def _ride(activity_id: int, start_gmt: str = "2026-10-14 08:00:00", seconds: float = 5100.0) -> dict:
    """An 85-minute road ride, which the matcher links to the day's planned ride and the band accepts."""
    return garmin_listing(activity_id, start_gmt, type_key="road_biking", seconds=seconds, name="Z2 Endurance",
                          distance_m=seconds * 8.8, avg_hr=131.0)


def _commute(activity_id: int, start_gmt: str = "2026-10-14 05:30:00", seconds: float = 1214.0) -> dict:
    """A 20-minute watch commute: the matcher links it to the day's ride on the calendar alone."""
    return garmin_listing(activity_id, start_gmt, type_key="road_biking", seconds=seconds, name="Copenhagen Cycling",
                          distance_m=seconds * 5.0, avg_hr=118.0)


def _run(activity_id: int, start_gmt: str = "2026-10-14 06:00:00", seconds: float = 3600.0) -> dict:
    return garmin_listing(activity_id, start_gmt, type_key="running", seconds=seconds, name="Copenhagen Running",
                          distance_m=seconds * 2.9, avg_hr=146.0)


def _retransform(athlete_id, key: str) -> None:
    with use_athlete(athlete_id), open_session() as s:
        raw = s.execute(select(RawActivity).where(RawActivity.provider_activity_id == key)).scalar_one()
        raw.processed = False
        SyncService(s, match_plan=True).transform_one(raw)


def _plant_detached(athlete_id, *, session_id: str | None = BIKE, key: str = "man_0000planted", **fields) -> None:
    """A detached row as the un-tick leaves one, where a test needs its timing or its neighbours
    to be what no sequence of verbs reaches on its own."""
    with use_athlete(athlete_id), open_session() as s:
        s.add(SessionReport(raw_activity_id=None, detached_from_key=key, detached_from_session=session_id,
                            detached_at=func.now(), source="dashboard", updated_by="dashboard", **fields))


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


_COMPLETION = f"/api/sessions/{STRENGTH}/completion"
_SQUAT_SET = {
    "block_index": 0, "item_index": 0, "set_index": 1, "title": "Back squat",
    "program_exercise_id": "back-squat", "prescription_id": "lower-a-squat", "mode": "reps", "actual_reps": 5,
    "actual_load": 82.5, "load_unit": "kg", "load_semantics": "external", "side": "bilateral", "status": "done",
}


def _strength_report_then_untick(athlete_id, client) -> tuple[str, dict]:
    """A strength session marked done, reported through the athlete's Claude, and un-ticked."""
    key = client.put(_COMPLETION, json={"completed": True}).json()["activity"]["activity_key"]
    with use_subject(SUBJECT):
        recorded = tools.record_session_report(
            key, {"session_rpe": 6, "feel": 4, "notes": "squats felt sharp", "carbs_g": 30},
        )
    assert recorded["recorded"] is True
    [written] = _rows(athlete_id)
    assert written["source"] == "mcp"
    assert client.put(_COMPLETION, json={"completed": False}).json()["removed"]["activity_key"] == key
    return key, written


# ── 1. the un-tick keeps the row ────────────────────────────────────────────


def test_an_untick_deletes_the_activity_and_keeps_the_report_detached(athlete):
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, source="mcp", session_rpe=7, feel=4, notes="legs heavy", carbs_g=60)
    [before] = _rows(athlete)

    removed = _untick(athlete, BIKE)

    with use_athlete(athlete), open_session() as s:  # load and stats follow: nothing of the activity is left
        assert s.execute(select(RawActivity)).scalars().all() == []
        assert s.execute(select(ActivityResult)).scalars().all() == []
    [after] = _rows(athlete)
    assert after["raw_activity_id"] is None
    assert after["detached_from_key"] == first.activity_key
    assert after["detached_from_session"] == BIKE
    assert after["detached_at"] is not None
    assert _kept(after) == _kept(before)  # the words, who wrote them and when: a detach is not a write
    assert removed["activity_key"] == first.activity_key
    assert removed["deleted"][0]["title"] == "Z2 Endurance Ride"
    assert removed["detached_session_report"] == {
        "session_rpe": 7, "feel": 4, "had_notes": True, "had_fuelling": True, "session_id": BIKE,
    }
    assert "deleted_session_report" not in removed


def test_an_untick_waits_out_an_autosave_in_flight(athlete):
    """The card's save holds the row, and its RPE rebuilds the activity's result. The un-tick waits
    for it, keeps those words and that stamp, and deletes the result the save left: reading the
    result before the wait names one that is gone, and the raw's delete then fails on the other."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, session_rpe=5, notes="before the save")
    outcome: list = []

    def untick() -> None:
        try:
            outcome.append(_untick(athlete, BIKE))
        except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
            outcome.append(exc)

    taking_it_back = threading.Thread(target=contextvars.copy_context().run, args=(untick,), daemon=True)
    with use_athlete(athlete), open_session() as s:
        put_session_report(s, first.activity_key, SessionReportPatch(session_rpe=8, notes="the save"), source="mcp")
        taking_it_back.start()
        assert blocked_on_a_lock(lambda: not taking_it_back.is_alive()), "the un-tick did not wait for the save"
    taking_it_back.join(timeout=60)

    assert not taking_it_back.is_alive() and not isinstance(outcome[0], BaseException), outcome
    [row] = _rows(athlete)
    assert (row["raw_activity_id"], row["session_rpe"], row["notes"]) == (None, 8, "the save")
    assert row["updated_by"] == "mcp"
    with use_athlete(athlete), open_session() as s:
        assert s.execute(select(ActivityResult)).scalars().all() == []


def test_an_untick_with_no_report_detaches_nothing(athlete):
    """The other branch: marking a session done and taking it back mints no row."""
    _tick(athlete, BIKE)
    removed = _untick(athlete, BIKE)
    assert removed["deleted"] and "detached_session_report" not in removed
    assert _rows(athlete) == []


# ── 3. a re-tick re-attaches it ─────────────────────────────────────────────


def test_a_re_tick_re_attaches_the_report_and_it_says_what_it_said(athlete):
    first = _tick(athlete, BIKE)
    assert first.report_reattached is None  # nothing was detached: the tick says nothing about it
    _report(athlete, first.activity_key, source="mcp", session_rpe=7, feel=4, notes="legs heavy", carbs_g=60)
    [written] = _rows(athlete)
    _untick(athlete, BIKE)

    again = _tick(athlete, BIKE)

    assert again.activity_key != first.activity_key
    assert again.report_reattached is True
    [row] = _rows(athlete)
    assert row["raw_activity_id"] == _raw_id(athlete, again.activity_key)
    assert (row["detached_from_key"], row["detached_from_session"], row["detached_at"]) == (None, None, None)
    assert _kept(row) == _kept(written)  # who wrote it and when: the re-attach is not the athlete writing
    with use_athlete(athlete), open_session() as s:
        view = get_session_report(s, again.activity_key)
    assert (view.session_rpe, view.feel, view.notes, view.fuelling.carbs_g) == (7, 4, "legs heavy", 60)
    # The activity the record projects onto agrees, as it did before the un-tick. Its load is the
    # reported RPE's, not the plan's: this pinned the plan's estimate on purpose until the finish
    # list (D106; science pre-review R1 item 3, E-S40) ruled that an RPE the athlete reports
    # outranks the plan's estimate whichever path delivered it, a re-tick that re-attaches it too.
    result = _result(athlete, again.activity_key)
    assert (result.rpe, result.feel, result.athlete_notes) == (7, 75, "legs heavy")
    assert (result.load_score, result.load_basis) == (66.7, LoadBasis.RPE)

    _retransform(athlete, again.activity_key)  # and the payload holds it: a replay brings it back
    result = _result(athlete, again.activity_key)
    assert (result.rpe, result.feel, result.athlete_notes) == (7, 75, "legs heavy")
    assert (result.load_score, result.load_basis) == (66.7, LoadBasis.RPE)


def test_a_second_tick_of_the_re_ticked_session_changes_nothing(athlete):
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, notes="legs heavy")
    _untick(athlete, BIKE)
    again = _tick(athlete, BIKE)
    rows = _rows(athlete)

    second = _tick(athlete, BIKE)

    assert second.activity_key == again.activity_key
    assert second.report_reattached is None  # the first tick brought it back, not this one
    assert _rows(athlete) == rows


@pytest.mark.parametrize("form", [{"rpe": 8}, {"rpe": 8, "feel": None, "notes": None}],
                         ids=["blanks-left-out", "blanks-as-nulls"])
def test_a_value_sent_with_the_re_tick_wins_its_field_and_only_its_field(athlete, client, form):
    """The strength form's RPE, feel and notes, per field. A blank on the re-tick is not a clear,
    in either wire shape: the form opened empty and never showed the report it is bringing back."""
    _key, written = _strength_report_then_untick(athlete, client)

    again = client.put(_COMPLETION, json={"completed": True, "strength": {"duration_minutes": 42, **form}})

    assert again.status_code == 200
    activity = again.json()["activity"]
    assert activity["report_reattached"] is True
    report = client.get(f"/api/activities/{activity['activity_key']}/report").json()["report"]
    assert (report["session_rpe"], report["feel"], report["notes"]) == (8, 4, "squats felt sharp")
    assert report["fuelling"]["carbs_g"] == 30  # the form does not own it
    assert report["source"] == "mcp"  # who entered the record: kept
    assert report["updated_by"] == "dashboard"  # who wrote last: the existing rule
    [row] = _rows(athlete)
    assert row["updated_at"] > written["updated_at"]  # this one IS a write
    result = _result(athlete, activity["activity_key"])
    assert (result.rpe, result.feel, result.athlete_notes) == (8, 75, "squats felt sharp")
    assert result.load_basis == LoadBasis.RPE  # the capture's rule: session RPE is the load input


def test_every_field_the_form_sends_on_the_re_tick_wins(athlete, client):
    _strength_report_then_untick(athlete, client)
    activity = client.put(_COMPLETION, json={"completed": True, "strength": {
        "rpe": 3, "feel": 2, "notes": "changed my mind",
    }}).json()["activity"]
    report = client.get(f"/api/activities/{activity['activity_key']}/report").json()["report"]
    assert (report["session_rpe"], report["feel"], report["notes"]) == (3, 2, "changed my mind")
    assert report["fuelling"]["carbs_g"] == 30


@pytest.mark.parametrize("form", [{}, {"rpe": None, "feel": None, "notes": None}],
                         ids=["blanks-left-out", "blanks-as-nulls"])
def test_a_blank_form_on_the_re_tick_is_no_write_at_all(athlete, client, form):
    _key, written = _strength_report_then_untick(athlete, client)

    activity = client.put(_COMPLETION, json={"completed": True, "strength": {"duration_minutes": 42, **form}}).json()[
        "activity"
    ]

    assert activity["report_reattached"] is True
    [row] = _rows(athlete)
    assert _kept(row) == _kept(written)
    result = _result(athlete, activity["activity_key"])
    assert (result.rpe, result.feel, result.athlete_notes) == (6, 75, "squats felt sharp")


def test_the_forms_next_autosave_keeps_what_the_re_tick_brought_back(athlete, client):
    """Set after set, the log saves itself. A form that opened empty leaves out what it never
    held, so the second save finds the report untouched; and what it did hold, and the athlete
    emptied, arrives as a null and still clears (``web/src/lib/strength.js``)."""
    _strength_report_then_untick(athlete, client)
    key = client.put(_COMPLETION, json={"completed": True, "strength": {"sets": [_SQUAT_SET]}}).json()["activity"][
        "activity_key"
    ]
    [brought_back] = _rows(athlete)

    second = client.put(_COMPLETION, json={"completed": True, "strength": {
        "duration_minutes": 42, "sets": [{**_SQUAT_SET, "actual_reps": 6}],
    }}).json()["activity"]

    assert second["activity_key"] == key and second["report_reattached"] is None
    [row] = _rows(athlete)
    assert _kept(row) == _kept(brought_back)
    result = _result(athlete, key)
    assert (result.rpe, result.feel, result.athlete_notes) == (6, 75, "squats felt sharp")
    assert result.strength_sets[0]["actual_reps"] == 6

    client.put(_COMPLETION, json={"completed": True, "strength": {"rpe": None}})

    [row] = _rows(athlete)
    assert (row["session_rpe"], row["feel"], row["notes"]) == (None, 4, "squats felt sharp")
    result = _result(athlete, key)
    assert (result.rpe, result.feel, result.athlete_notes) == (None, 75, "squats felt sharp")
    assert result.load_basis == LoadBasis.PLANNED  # the capture's rule: without an RPE, the plan's estimate


def test_a_form_that_never_held_a_word_mints_no_report(athlete, client):
    """Left out or null, a blank tail against no report is no report: the producer of production's
    phantom rows stays shut in the shape the form sends now."""
    activity = client.put(_COMPLETION, json={"completed": True, "strength": {"sets": [_SQUAT_SET]}}).json()["activity"]
    assert activity["report_reattached"] is None
    assert client.get(f"/api/activities/{activity['activity_key']}/report").json()["report"] is None
    assert _rows(athlete) == []


def test_a_swim_report_after_an_untick_is_a_re_tick_too(athlete):
    """The confirmed swim report writes the session's completion through the same verb."""
    first = _tick(athlete, SWIM)
    _report(athlete, first.activity_key, session_rpe=5, notes="the pool was cold")
    _untick(athlete, SWIM)

    again = _tick(athlete, SWIM, swim_report=_swim_report())

    assert again.report_reattached is True
    assert again.swim_sets_count == 3 and again.load_basis == "duration"
    with use_athlete(athlete), open_session() as s:
        view = get_session_report(s, again.activity_key)
    assert (view.session_rpe, view.notes) == (5, "the pool was cold")


def test_a_re_tick_refused_as_a_day_ahead_leaves_the_row(athlete):
    """The refusal comes before anything moves: the row waits, unchanged."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, notes="legs heavy")
    _untick(athlete, BIKE)
    rows = _rows(athlete)
    with time_machine.travel(NOW - dt.timedelta(days=2), tick=False):
        with pytest.raises(ManualLogError, match="after today"):
            _tick(athlete, BIKE)
    assert _rows(athlete) == rows


def test_two_re_ticks_at_once_make_one_activity_and_attach_the_report_once(athlete):
    """A double-click. Both are past the look for an existing completion when they reach the row:
    the second waits on its lock, finds it attached, loses the claim and answers with the winner's
    activity, as a double-click always did (#262). The tick's week lock, which queues the two before
    either looks (``plan_match.lock_plan_week``), is lifted so that they do race to the row."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, notes="legs heavy")
    _untick(athlete, BIKE)

    barrier = threading.Barrier(2)
    original = manual.newest_detached_report
    out: dict = {}

    def barriered(*args, **kwargs):
        barrier.wait(timeout=30)
        return original(*args, **kwargs)

    def request(name: str) -> None:
        try:
            with use_athlete(athlete), open_session() as s:
                out[name] = materialize_completion(s, BIKE)
        except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
            out[name] = exc

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(manual, "newest_detached_report", barriered)
        patch.setattr(manual, "lock_plan_week", lambda _db, _day: True)
        threads = [
            threading.Thread(target=contextvars.copy_context().run, args=(request, name), daemon=True)
            for name in ("a", "b")
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

    assert not any(isinstance(result, BaseException) for result in out.values()), out
    assert out["a"].activity_key == out["b"].activity_key
    assert sorted(str(result.report_reattached) for result in out.values()) == ["None", "True"]
    with use_athlete(athlete), open_session() as s:
        assert len(s.execute(select(RawActivity)).scalars().all()) == 1
    [row] = _rows(athlete)
    assert row["raw_activity_id"] == _raw_id(athlete, out["a"].activity_key)


def test_a_recording_arriving_while_a_tick_holds_the_row_takes_it_over_as_it_would_after(athlete):
    """The claim serializes two ticks; the session's week lock serializes a tick and a recording
    (``plan_match.lock_plan_week``). The recording waits for the tick's commit, then reads the tick's
    self-report as stored and supersedes it, the record moving onto the recording, as it does when the
    recording arrives after the tick: one record, never one the recording takes from under the tick,
    whose payload already holds its words."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, notes="legs heavy")
    _untick(athlete, BIKE)
    outcome: list = []

    def sync() -> None:
        try:
            outcome.append(sync_listing(athlete, _ride(21500000305)))
        except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
            outcome.append(exc)

    recording = threading.Thread(target=contextvars.copy_context().run, args=(sync,), daemon=True)
    with use_athlete(athlete), open_session() as s:
        tick = materialize_completion(s, BIKE)  # holds the row and the week until this transaction commits
        recording.start()
        assert blocked_on_a_lock(lambda: not recording.is_alive()), "the recording did not wait for the tick"
    recording.join(timeout=60)

    assert not recording.is_alive() and not isinstance(outcome[0], BaseException), outcome
    ride = outcome[0]
    [row] = _rows(athlete)
    assert row["raw_activity_id"] == _raw_id(athlete, ride)
    with use_athlete(athlete), open_session() as s:
        superseded = s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == tick.activity_key)
        ).scalar_one()
    assert superseded == ride


# ── 4. a report already attached is never overwritten ───────────────────────


def test_a_device_recording_with_its_own_report_refuses_the_tick_and_keeps_both(athlete):
    """The device lock answers the tick, and neither report moves. A commute the band keeps out
    is the recording the matcher links without taking the detached report."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, notes="the ticked words")
    _untick(athlete, BIKE)
    commute = sync_listing(athlete, _commute(21500000301))
    assert _result(athlete, commute).planned_session_id is not None  # the link the lock reads
    _report(athlete, commute, notes="the recording's words")
    rows = _rows(athlete)

    with pytest.raises(ManualLogError, match="already recorded by a synced activity"):
        _tick(athlete, BIKE)

    assert _rows(athlete) == rows
    with use_athlete(athlete), open_session() as s:
        assert get_session_report(s, commute).notes == "the recording's words"


def test_a_logged_activity_with_its_own_report_keeps_it_and_the_detached_one_stays(athlete):
    """A tick that finds the session already recorded answers with that row and writes nothing."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, session_rpe=9, notes="the ticked words")
    _untick(athlete, BIKE)
    with use_subject(SUBJECT):
        logged = tools.log_activity("bike", "Z2 ride", "2026-10-14", 90, rpe=5, notes="the logged words")
    assert _result(athlete, logged["activity_key"]).planned_session_id is not None
    rows = _rows(athlete)

    answer = _tick(athlete, BIKE)

    assert answer.activity_key == logged["activity_key"] and answer.report_reattached is None
    assert _rows(athlete) == rows
    with use_athlete(athlete), open_session() as s:
        view = get_session_report(s, logged["activity_key"])
    assert (view.session_rpe, view.notes) == (5, "the logged words")


# ── 5. delete by key ────────────────────────────────────────────────────────


def test_deleting_a_tick_by_key_detaches_the_same_way_and_a_tick_brings_it_back(athlete):
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, session_rpe=7, notes="legs heavy")
    [written] = _rows(athlete)

    with use_athlete(athlete), open_session() as s:
        summary = delete_manual_activity(s, first.activity_key)

    assert summary["detached_session_report"]["session_id"] == BIKE
    assert "deleted_session_report" not in summary
    [row] = _rows(athlete)
    assert (row["raw_activity_id"], row["detached_from_key"], row["detached_from_session"]) == (
        None, first.activity_key, BIKE,
    )
    assert _kept(row) == _kept(written)

    again = _tick(athlete, BIKE)
    assert again.report_reattached is True
    assert _rows(athlete)[0]["raw_activity_id"] == _raw_id(athlete, again.activity_key)


def test_a_tick_is_the_session_it_named_whatever_its_minutes(athlete, client):
    """The rule's minutes judge only the matcher's link. A session the athlete named is that session:
    42 minutes logged against the plan's 10 (outside the band) still remembers it, and comes back."""
    key = client.put(_COMPLETION, json={"completed": True, "strength": {
        "duration_minutes": 42, "notes": "a long one",
    }}).json()["activity"]["activity_key"]
    assert _result(athlete, key).duration_minutes == 42
    with use_athlete(athlete), open_session() as s:
        summary = delete_manual_activity(s, key)

    assert summary["detached_session_report"]["session_id"] == STRENGTH
    assert _rows(athlete)[0]["detached_from_session"] == STRENGTH


def test_deleting_a_logged_activity_that_matched_a_session_remembers_the_session(athlete):
    """``delete_logged_activity``, the tool behind the verb: a self-report the matcher linked to
    a planned session came from that session, so a tick of it brings the report back."""
    with use_subject(SUBJECT):
        logged = tools.log_activity("bike", "Z2 ride", "2026-10-14", 90, rpe=5, notes="the logged words")
        summary = tools.delete_logged_activity(logged["activity_key"])

    assert summary["detached_session_report"] == {
        "session_rpe": 5, "feel": None, "had_notes": True, "had_fuelling": False, "session_id": BIKE,
    }
    [row] = _rows(athlete)
    assert (row["raw_activity_id"], row["detached_from_session"]) == (None, BIKE)

    assert _tick(athlete, BIKE).report_reattached is True


def test_deleting_a_self_report_with_no_plan_session_keeps_it_with_nothing_to_return_to(athlete):
    with use_subject(SUBJECT):
        logged = tools.log_activity("other", "Paddle match", "2026-10-13", 60, rpe=6, notes="tough match")
        summary = tools.delete_logged_activity(logged["activity_key"])

    assert summary["detached_session_report"]["session_id"] is None
    [row] = _rows(athlete)
    assert row["raw_activity_id"] is None
    assert (row["detached_from_key"], row["detached_from_session"]) == (logged["activity_key"], None)
    assert (row["session_rpe"], row["notes"]) == (6, "tough match")

    for session_id in (BIKE, TUESDAY_BIKE):  # no tick and no recording finds it
        assert _tick(athlete, session_id).report_reattached is None
    assert _rows(athlete)[0]["raw_activity_id"] is None


def test_a_commute_logged_on_the_ride_s_day_does_not_leave_its_words_for_the_ride(athlete):
    """BH-04 from the other side. The matcher links a logged commute to the day's ride on the
    calendar alone; it is not the ride, so its report remembers no session, and neither the tick
    of the ride nor the recording of it takes the words about the commute."""
    with use_subject(SUBJECT):
        logged = tools.log_activity("bike", "Commute", "2026-10-14", 20, rpe=2, notes="the commute's words")
    assert _result(athlete, logged["activity_key"]).planned_session_id is not None  # linked
    with use_subject(SUBJECT):
        summary = tools.delete_logged_activity(logged["activity_key"])

    assert summary["detached_session_report"]["session_id"] is None
    assert _rows(athlete)[0]["detached_from_session"] is None
    ride = sync_listing(athlete, _ride(21500000309))
    assert _result(athlete, ride).planned_session_id is not None
    assert _rows(athlete)[0]["raw_activity_id"] is None


def test_deleting_a_self_report_with_no_report_detaches_nothing(athlete):
    with use_athlete(athlete), open_session() as s:
        logged = log_manual_activity(s, ManualActivityLog(
            sport="other", title="Paddle match", date=dt.date(2026, 10, 13), duration_minutes=60, source="mcp",
        ))
    with use_athlete(athlete), open_session() as s:
        summary = delete_manual_activity(s, logged.activity_key)
    assert "detached_session_report" not in summary and _rows(athlete) == []


# ── 6. a device recording that IS the session picks it up ───────────────────


def test_a_recording_of_the_session_picks_up_the_report_after_an_untick(athlete):
    """What supersession would have moved, had the athlete not un-ticked first. The move is not
    the athlete writing: the stamp and the writer stay. The record is the rating; the watch's
    columns stay the watch's."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, source="mcp", session_rpe=7, feel=4, notes="legs heavy", carbs_g=60)
    [written] = _rows(athlete)
    _untick(athlete, BIKE)

    ride = sync_listing(athlete, _ride(21500000310))

    [row] = _rows(athlete)
    assert row["raw_activity_id"] == _raw_id(athlete, ride)
    assert (row["detached_from_key"], row["detached_from_session"], row["detached_at"]) == (None, None, None)
    assert _kept(row) == _kept(written)
    recording = _result(athlete, ride)
    assert (recording.rpe, recording.feel, recording.athlete_notes) == (None, None, None)
    with use_subject(SUBJECT):
        detail = tools.activity_detail(ride)
    assert detail["session_report"]["session_rpe"] == 7 and detail["session_report"]["notes"] == "legs heavy"

    _retransform(athlete, ride)  # a replay leaves it where it is
    assert _rows(athlete)[0]["raw_activity_id"] == _raw_id(athlete, ride)


def test_what_the_recording_measured_is_the_same_with_a_report_waiting_or_without(athlete):
    """The device write path's output: a twin athlete, the same listing, no detached row."""
    twin = _provision(OTHER_SUBJECT)
    _plant_detached(athlete, session_rpe=7, notes="legs heavy")

    listing = _ride(21500000311)
    mine, theirs = sync_listing(athlete, listing), sync_listing(twin, listing)

    assert _rows(athlete)[0]["raw_activity_id"] == _raw_id(athlete, mine)  # the row is being picked up
    assert _rows(twin) == []
    moved = {"id", "raw_activity_id", "athlete_id", "created_at", "updated_at"}
    columns = [c.key for c in ActivityResult.__mapper__.columns if c.key not in moved]
    a, b = _result(athlete, mine), _result(twin, theirs)
    assert {name: getattr(a, name) for name in columns} == {name: getattr(b, name) for name in columns}


def test_a_commute_on_the_tick_s_day_does_not_take_the_ride_s_report(athlete):
    """BH-04's commute: the matcher links it to the ride on the calendar alone, and a report on it
    would wear the ride's words. Supersession's own rule keeps it out; the ride itself then
    picks the report up."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, session_rpe=7, notes="legs heavy")
    _untick(athlete, BIKE)

    commute = sync_listing(athlete, _commute(21500000312))
    assert _result(athlete, commute).planned_session_id is not None  # linked, and not taken
    assert _rows(athlete)[0]["raw_activity_id"] is None

    ride = sync_listing(athlete, _ride(21500000313))
    assert _rows(athlete)[0]["raw_activity_id"] == _raw_id(athlete, ride)


def test_a_recording_of_another_session_leaves_the_report_detached(athlete):
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, notes="legs heavy")
    _untick(athlete, BIKE)

    tuesday = sync_listing(athlete, _ride(21500000314, start_gmt="2026-10-13 08:00:00"))

    assert _result(athlete, tuesday).planned_session_id is not None
    assert _rows(athlete)[0]["raw_activity_id"] is None
    assert _rows(athlete)[0]["detached_from_session"] == BIKE


def test_a_recording_with_no_plan_link_leaves_the_report_detached(athlete):
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, notes="legs heavy")
    _untick(athlete, BIKE)

    run = sync_listing(athlete, _run(21500000315))  # no run planned that day

    assert _result(athlete, run).planned_session_id is None
    assert _rows(athlete)[0]["raw_activity_id"] is None


def test_a_pass_without_plan_matching_picks_up_nothing(athlete):
    """No link to go by: the plain transform, which also corroborates no tick."""
    _plant_detached(athlete, notes="legs heavy")
    with use_athlete(athlete), open_session() as s:
        listing = _ride(21500000316)
        raw = RawActivity(provider="garmin", provider_activity_id=str(listing["activityId"]), raw_data=listing,
                          generated_by="sync", processed=False)
        s.add(raw)
        s.flush()
        SyncService(s).transform_one(raw)
    assert _rows(athlete)[0]["raw_activity_id"] is None


def test_a_record_the_recording_took_over_from_a_live_self_report_wins(athlete):
    """Attached, so never overwritten: the self-report the ride supersedes brings its own record,
    the older detached row stays out of it, and no merge folds the two together."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, session_rpe=9, notes="the ticked words", carbs_g=40)
    _untick(athlete, BIKE)
    with use_subject(SUBJECT):
        logged = tools.log_activity("bike", "Z2 ride", "2026-10-14", 85, rpe=5)

    ride = sync_listing(athlete, _ride(21500000317))

    with use_athlete(athlete), open_session() as s:
        superseded = s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == logged["activity_key"])
        ).scalar_one()
        view = get_session_report(s, ride)
    assert superseded == ride
    assert (view.session_rpe, view.notes, view.fuelling) == (5, None, None)
    detached = [row for row in _rows(athlete) if row["raw_activity_id"] is None]
    assert [(row["session_rpe"], row["notes"]) for row in detached] == [(9, "the ticked words")]


def test_words_the_recording_carried_from_a_self_report_keep_the_report_out(athlete):
    """A log with no record (an import, a direct log) leaves its words on the recording's columns,
    the only home they have, and they are the account of this session: a detached report would end
    them (a record row ends the carry)."""
    _plant_detached(athlete, session_rpe=9, notes="the ticked words")
    with use_athlete(athlete), open_session() as s:
        logged = log_manual_activity(s, ManualActivityLog(
            sport="bike", title="Z2 ride", date=dt.date(2026, 10, 14), duration_minutes=85, rpe=5, source="mcp",
        ), match_plan=True)

    ride = sync_listing(athlete, _ride(21500000318))

    with use_athlete(athlete), open_session() as s:
        superseded = s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == logged.activity_key)
        ).scalar_one()
    assert superseded == ride
    assert _result(athlete, ride).rpe == 5  # carried
    assert [row["raw_activity_id"] for row in _rows(athlete)] == [None]


def test_only_a_recording_s_first_transform_picks_up_a_retransform_never_does(athlete):
    """A replay stays a replay: it moves no report. Both branches, on one session: the recording
    already there keeps nothing it did not have; the next one to arrive takes the row."""
    existing = sync_listing(athlete, _ride(21500000319))
    assert _result(athlete, existing).planned_session_id is not None
    _plant_detached(athlete, notes="legs heavy")

    _retransform(athlete, existing)
    assert _rows(athlete)[0]["raw_activity_id"] is None

    arriving = sync_listing(athlete, _ride(21500000320, start_gmt="2026-10-14 11:00:00"))
    assert _rows(athlete)[0]["raw_activity_id"] == _raw_id(athlete, arriving)


def test_a_failed_pick_up_never_costs_the_activity(athlete, monkeypatch, pick_up_errors):
    """Enrichment, like the plan match it follows: the activity persists, the row stays detached,
    and the next look can still find it."""
    import traen.db.scoped as scoped

    _plant_detached(athlete, notes="legs heavy")

    def broken(*args, **kwargs):
        raise RuntimeError("the read failed")

    monkeypatch.setattr(scoped, "detached_sessions", broken)
    ride = sync_listing(athlete, _ride(21500000321))

    assert [str(error) for error in pick_up_errors] == ["the read failed"]
    pick_up_errors.clear()
    assert _result(athlete, ride).load_score is not None
    assert _rows(athlete)[0]["raw_activity_id"] is None


# ── 7. several detached rows ────────────────────────────────────────────────


def test_tick_report_untick_twice_is_one_row_holding_the_latest_words(athlete):
    """The re-tick re-attaches, so the second report writes into the same row: no words are lost,
    and there is no second row to choose between."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, session_rpe=7, notes="first words")
    _untick(athlete, BIKE)
    second = _tick(athlete, BIKE)
    _report(athlete, second.activity_key, notes="second words")
    _untick(athlete, BIKE)

    [row] = _rows(athlete)
    assert (row["session_rpe"], row["notes"]) == (7, "second words")
    assert row["detached_from_key"] == second.activity_key
    assert _tick(athlete, BIKE).report_reattached is True


def test_several_detached_rows_are_all_kept_and_the_newest_comes_back(athlete):
    """Two self-reports of one session, each reported and deleted: a tick brings the newest back,
    and the older stays. Taken back again, both wait, and the same one comes back."""
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, notes="older words")
    _untick(athlete, BIKE)
    with use_subject(SUBJECT):
        logged = tools.log_activity("bike", "Z2 ride", "2026-10-14", 90, notes="newer words")
        tools.delete_logged_activity(logged["activity_key"])
    assert [row["notes"] for row in _rows(athlete)] == ["newer words", "older words"]
    assert {row["raw_activity_id"] for row in _rows(athlete)} == {None}

    tick = _tick(athlete, BIKE)

    assert tick.report_reattached is True
    newer, older = _rows(athlete)
    assert (newer["notes"], newer["raw_activity_id"]) == ("newer words", _raw_id(athlete, tick.activity_key))
    assert (older["notes"], older["raw_activity_id"], older["detached_from_session"]) == ("older words", None, BIKE)

    _untick(athlete, BIKE)
    assert {row["raw_activity_id"] for row in _rows(athlete)} == {None}
    assert len(_rows(athlete)) == 2

    tick = _tick(athlete, BIKE)
    with use_athlete(athlete), open_session() as s:
        assert get_session_report(s, tick.activity_key).notes == "newer words"


def test_a_row_of_another_session_is_not_the_newest_of_this_one(athlete):
    """The look-up is by the session. A later report of Tuesday's ride stays out of Wednesday's."""
    wednesday = _tick(athlete, BIKE)
    _report(athlete, wednesday.activity_key, notes="wednesday's words")
    _untick(athlete, BIKE)
    tuesday = _tick(athlete, TUESDAY_BIKE)
    _report(athlete, tuesday.activity_key, notes="tuesday's words")
    _untick(athlete, TUESDAY_BIKE)

    tick = _tick(athlete, BIKE)

    with use_athlete(athlete), open_session() as s:
        assert get_session_report(s, tick.activity_key).notes == "wednesday's words"
    assert [row["notes"] for row in _rows(athlete) if row["raw_activity_id"] is None] == ["tuesday's words"]


# ── retransform ─────────────────────────────────────────────────────────────


def test_db_retransform_with_a_detached_row_present_replays_and_moves_nothing(athlete):
    """``traen db retransform``, the command: the rows stay as they are and the live rows come back
    as they were. The ride records the very session one row waits for, and the rule would take it
    for that session; a replay still moves no report. (That row is planted: a recording already
    there refuses the tick that would have made one. The other is an un-tick's.)"""
    tick = _tick(athlete, TUESDAY_BIKE)
    _report(athlete, tick.activity_key, session_rpe=6, notes="the live words")
    gone = _tick(athlete, SWIM)
    _report(athlete, gone.activity_key, session_rpe=9, notes="the hidden words")
    _untick(athlete, SWIM)
    ride = sync_listing(athlete, _ride(21500000331))
    assert _result(athlete, ride).planned_session_id is not None
    _plant_detached(athlete, session_rpe=8, notes="the planted words")
    rows = _rows(athlete)
    assert sum(row["raw_activity_id"] is None for row in rows) == 2

    def live() -> dict:
        columns = ("sport_type", "started_at", "duration_minutes", "load_score", "load_basis", "rpe", "feel",
                   "athlete_notes", "planned_session_id")
        return {
            key: {name: getattr(_result(athlete, key), name) for name in columns}
            for key in (tick.activity_key, ride)
        }

    before = live()
    outcome = CliRunner().invoke(cli_app, ["db", "retransform", "--all-history", "--athlete", SUBJECT])

    assert outcome.exit_code == 0, outcome.output
    assert "marked 2; retransformed 2 ok, 0 failed" in outcome.output
    assert live() == before
    assert _rows(athlete) == rows


# ── 2. a detached row is invisible to every reader ──────────────────────────


def _every_read(client, live_key: str, with_tools: bool = True) -> dict:
    """What the dashboard and the athlete's Claude read about the athlete: the session's and the
    activity's screens, the lists, the week and the load, the measured brief."""
    paths = (
        "/api/today", "/api/snapshot", "/api/plan/weeks", f"/api/plan/sessions/{BIKE}", "/api/state",
        "/api/activities", f"/api/activity/{live_key}", f"/api/activities/{live_key}/report",
    )
    reads: dict = {}
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, path
        reads[path] = response.json()
    if with_tools:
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
                "plan_session": tools.plan_session(BIKE),
                "sync_status": tools.sync_status(),
            }
    return reads


def test_a_session_ticked_reported_and_unticked_reads_as_if_it_never_happened(athlete, client):
    """Every read, byte for byte, against the same world before the tick. Nothing the row holds
    reaches any of them, and neither does anything of the activity it came from: load and stats
    for everything but the un-ticked session are what they were.

    The negative control is the last paragraph: the same reads show the same words once the row
    is attached, so "not shown" is not the reads failing to look."""
    live = _tick(athlete, TUESDAY_BIKE)
    _report(athlete, live.activity_key, session_rpe=6, notes="the attached words", carbs_g=20)
    before = _every_read(client, live.activity_key)

    gone = _tick(athlete, BIKE)
    _report(athlete, gone.activity_key, session_rpe=9, feel=1, notes="the hidden words", carbs_g=77)
    during = _every_read(client, live.activity_key)
    assert "the hidden words" in json.dumps(during["list_interactions"])  # the words are there to be seen
    assert during[f"/api/plan/sessions/{BIKE}"]["activity_key"] == gone.activity_key  # the session's read
    assert client.get(f"/api/activity/{gone.activity_key}").json()["session_report"]["notes"] == "the hidden words"
    _untick(athlete, BIKE)
    assert sum(row["raw_activity_id"] is None for row in _rows(athlete)) == 1

    after = _every_read(client, live.activity_key)

    assert after == before
    assert "the hidden words" not in json.dumps(after)
    assert "the attached words" in json.dumps(after["list_interactions"])

    tick = _tick(athlete, BIKE)
    back = _every_read(client, live.activity_key)
    assert "the hidden words" in json.dumps(back["list_interactions"])
    with use_subject(SUBJECT):
        assert tools.activity_detail(tick.activity_key)["session_report"]["notes"] == "the hidden words"


def test_the_activity_it_came_from_is_gone_from_every_route_and_a_write_does_not_reach_the_row(athlete, client):
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, notes="the hidden words")
    _untick(athlete, BIKE)
    rows = _rows(athlete)
    route = f"/api/activities/{first.activity_key}/report"

    assert client.get(route).status_code == 404
    assert client.put(route, json={"notes": "a late autosave"}).status_code == 404
    assert client.get(f"/api/activity/{first.activity_key}").status_code == 404
    with use_subject(SUBJECT), pytest.raises(SessionReportError, match="no activity with key"):
        tools.record_session_report(first.activity_key, {"notes": "a late correction"})
    with use_athlete(athlete), open_session() as s:
        with pytest.raises(SessionReportError, match="no activity with key"):
            get_session_report(s, first.activity_key)

    assert _rows(athlete) == rows


def test_the_bulk_read_holds_no_detached_row_whichever_way_it_loads(athlete):
    """The aggregate surfaces' read, in its three shapes: the request memo's whole-table load is
    the one that reads every row of the table, so it is the one a detached row could reach. A None
    key is what a reader holding no raw would ask for, and it finds nothing."""
    live = _tick(athlete, TUESDAY_BIKE)
    _report(athlete, live.activity_key, notes="the attached words")
    _plant_detached(athlete, notes="the hidden words")
    raw = _raw_id(athlete, live.activity_key)

    with use_athlete(athlete), open_session() as s:
        assert [r.notes for r in session_reports_by_raw_id(s, [raw, None]).values()] == ["the attached words"]
        assert [r.notes for r in reports_by_raw_id(s, [raw]).values()] == ["the attached words"]  # no memo
    with use_athlete(athlete), analytics_memo(), open_session() as s:
        assert [r.notes for r in reports_by_raw_id(s, [raw, None]).values()] == ["the attached words"]  # bulk


@pytest.mark.parametrize("memo", [False, True], ids=["one-shot", "under-the-request-memo"])
def test_the_rpe_trend_reads_the_rating_of_an_attached_report_only(athlete, memo):
    """The stats read that resolves the rating (``reported_rpe``, the week's RPE-vs-output): a
    device ride the trend can read, a detached row naming its very session, and the trend empty
    until the athlete rates the ride itself."""

    def trend() -> dict:
        if memo:
            with use_athlete(athlete), analytics_memo(), open_session() as s:
                summary = get_week_summary(s, "2026-W42")
        else:
            with use_athlete(athlete), open_session() as s:
                summary = get_week_summary(s, "2026-W42")
        return {} if summary.efficiency is None else summary.efficiency.rpe_vs_output

    with use_athlete(athlete), open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id="g-trend", raw_data={"activityId": "g-trend"},
                          generated_by="sync", processed=True)
        s.add(raw)
        s.flush()
        s.add(ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.BIKE, duration_minutes=85, generated_by="sync",
            started_at=dt.datetime(2026, 10, 14, 8, 0, tzinfo=dt.timezone.utc), intensity_ratio=0.75,
            planned_session_id=BIKE, session_intent={"work_intensity_basis": "avg_power/ftp"},
        ))
    _plant_detached(athlete, session_rpe=9)

    assert "bike" not in trend()

    _report(athlete, "g-trend", session_rpe=4)
    assert trend()["bike"].n == 1


# ── row-level security ──────────────────────────────────────────────────────


def test_a_detached_row_is_only_its_own_athletes(athlete):
    """The same session id on two athletes' plans (the key is per athlete). Neither the look-up nor
    a tick, nor a recording of the other athlete's session, nor a direct statement crosses over."""
    other = _provision(OTHER_SUBJECT)
    first = _tick(athlete, BIKE)
    _report(athlete, first.activity_key, notes="mine")
    _untick(athlete, BIKE)
    mine = _rows(athlete)

    with use_athlete(other), open_session() as s:
        assert s.execute(select(SessionReport)).scalars().all() == []
        assert detached_sessions(s) == set() and newest_detached_report(s, BIKE) is None
    assert _tick(other, BIKE).report_reattached is None
    _untick(other, BIKE)
    sync_listing(other, _ride(21500000340))
    assert _rows(other) == []

    with use_athlete(other), open_session() as s:
        updated = s.execute(text("UPDATE session_reports SET notes = 'theirs' WHERE raw_activity_id IS NULL"))
        assert updated.rowcount == 0
    with use_athlete(other), pytest.raises(DBAPIError, match="row-level security"), open_session() as s:
        s.execute(
            text(
                "INSERT INTO session_reports (id, athlete_id, detached_from_key, detached_at, source) "
                "VALUES (gen_random_uuid(), :mine, 'man_x', now(), 'dashboard')"
            ),
            {"mine": athlete},
        )

    assert _rows(athlete) == mine
    with use_athlete(athlete), open_session() as s:
        assert detached_sessions(s) == {BIKE}
        assert newest_detached_report(s, BIKE).notes == "mine"


# ── the database says what a row may be ─────────────────────────────────────


@pytest.mark.parametrize("columns", [
    {},
    {"detached_from_session": BIKE},
    {"detached_from_key": "man_x"},
    {"detached_at": func.now()},
    {"detached_from_session": BIKE, "detached_at": func.now()},
], ids=["names-nothing", "a-session-and-no-key", "no-stamp", "only-a-stamp", "no-key"])
def test_a_row_with_no_activity_must_name_where_it_came_from(athlete, columns):
    with pytest.raises(IntegrityError, match="ck_session_report_attached_or_detached"):
        with use_athlete(athlete), open_session() as s:
            s.add(SessionReport(raw_activity_id=None, source="dashboard", **columns))


@pytest.mark.parametrize("columns", [
    {"detached_from_key": "man_x"},
    {"detached_from_session": BIKE},
    {"detached_at": func.now()},
], ids=["key", "session", "stamp"])
def test_an_attached_row_names_no_detachment(athlete, columns):
    tick = _tick(athlete, BIKE)
    raw = _raw_id(athlete, tick.activity_key)
    with pytest.raises(IntegrityError, match="ck_session_report_attached_or_detached"):
        with use_athlete(athlete), open_session() as s:
            s.add(SessionReport(raw_activity_id=raw, source="dashboard", **columns))


def test_the_one_record_per_activity_rule_still_holds_and_several_detached_rows_fit(athlete):
    _plant_detached(athlete, notes="one", key="man_0000000001")
    _plant_detached(athlete, notes="two", key="man_0000000002")
    assert len(_rows(athlete)) == 2

    tick = _tick(athlete, TUESDAY_BIKE)
    raw = _raw_id(athlete, tick.activity_key)
    _report(athlete, tick.activity_key, notes="attached")
    with pytest.raises(IntegrityError, match="uq_session_report_raw"):
        with use_athlete(athlete), open_session() as s:
            s.add(SessionReport(raw_activity_id=raw, source="dashboard", notes="a second"))


# ── 8. an RPE the athlete reports outranks the plan's estimate ──────────────
# The order of authority is said once, in ``traen.sync.manual.mirror_report_into_manual_raw``'s
# docstring (finish list D106; science pre-review R1 item 3; E-S40). These pin each rung against it.


def _strength_by_path(athlete, client, path: str, rpe: int) -> str:
    """The strength session done, and an RPE delivered through one of the four paths."""
    if path == "re-tick":
        first = _tick(athlete, STRENGTH)
        _report(athlete, first.activity_key, source="mcp", session_rpe=rpe)
        _untick(athlete, STRENGTH)
        return _tick(athlete, STRENGTH).activity_key
    if path == "strength form":
        return client.put(_COMPLETION, json={"completed": True, "strength": {"rpe": rpe}}).json()["activity"][
            "activity_key"
        ]
    key = client.put(_COMPLETION, json={"completed": True}).json()["activity"]["activity_key"]
    if path == "record_session_report":
        with use_subject(SUBJECT):
            assert tools.record_session_report(key, {"session_rpe": rpe})["recorded"] is True
    else:  # the dashboard's report form
        assert client.put(f"/api/activities/{key}/report", json={"session_rpe": rpe}).status_code == 200
    return key


@pytest.mark.parametrize("path", ["record_session_report", "report form", "strength form", "re-tick"])
def test_the_same_rpe_scores_the_same_load_whichever_path_delivered_it(athlete, client, path):
    key = _strength_by_path(athlete, client, path, 9)

    result = _result(athlete, key)
    assert (result.rpe, result.duration_minutes) == (9, 10)
    assert (result.load_score, result.load_basis) == (11.7, LoadBasis.RPE)
    _retransform(athlete, key)  # the payload holds it: a replay scores it the same
    assert (_result(athlete, key).load_score, _result(athlete, key).load_basis) == (11.7, LoadBasis.RPE)


def test_a_ticked_ride_scores_the_rpe_its_report_gives(athlete):
    tick = _tick(athlete, BIKE)
    assert tick.load_basis == "planned"
    with use_subject(SUBJECT):
        tools.record_session_report(tick.activity_key, {"session_rpe": 8})

    result = _result(athlete, tick.activity_key)
    assert result.duration_minutes == 80  # the ride's planned minutes (its one 80-minute segment)
    assert (result.load_score, result.load_basis) == (80.0, LoadBasis.RPE)
    assert result.load_score != tick.load_score


def test_a_cleared_rpe_gives_the_tick_back_the_plan_s_estimate(athlete):
    """The plan's estimate ranks above the sport default: clearing the RPE that outranked it brings
    it back, as the strength form's clear does (``test_the_forms_next_autosave_keeps_...``)."""
    tick = _tick(athlete, BIKE)
    _report(athlete, tick.activity_key, session_rpe=8)
    _report(athlete, tick.activity_key, session_rpe=None)

    result = _result(athlete, tick.activity_key)
    assert (result.rpe, result.load_score, result.load_basis) == (None, tick.load_score, LoadBasis.PLANNED)


def test_an_rpe_the_strength_form_gave_cleared_through_a_report_gives_back_the_plan_s_estimate(athlete, client):
    """The strength form saved with an RPE froze no plan estimate; clearing that RPE through a report
    (here the athlete's Claude) falls back to the plan's estimate, as the form's own clear does, not to
    the sport default (which it took before the finish list: 30 per hour)."""
    plain = client.put(_COMPLETION, json={"completed": True}).json()["activity"]
    planned = _result(athlete, plain["activity_key"]).load_score
    client.put(_COMPLETION, json={"completed": False})
    key = _strength_by_path(athlete, client, "strength form", 9)
    assert _result(athlete, key).load_basis == LoadBasis.RPE

    with use_subject(SUBJECT):
        tools.record_session_report(key, {"session_rpe": None})

    result = _result(athlete, key)
    assert (result.rpe, result.load_score, result.load_basis) == (None, planned, LoadBasis.PLANNED)


def test_the_latest_rpe_written_wins(athlete, client):
    key = _strength_by_path(athlete, client, "record_session_report", 4)
    assert _result(athlete, key).load_score == 3.3

    client.put(_COMPLETION, json={"completed": True, "strength": {"rpe": 8}})
    assert (_result(athlete, key).load_score, _result(athlete, key).load_basis) == (10.0, LoadBasis.RPE)

    with use_subject(SUBJECT):
        tools.record_session_report(key, {"session_rpe": 5})
    assert (_result(athlete, key).load_score, _result(athlete, key).load_basis) == (5.0, LoadBasis.RPE)


def test_a_stated_load_outranks_a_reported_rpe(athlete):
    with use_subject(SUBJECT):
        key = tools.log_activity("bike", "Trainer ride", "2026-10-13", 60, load_score=55.0)["activity_key"]
        tools.record_session_report(key, {"session_rpe": 3})

    result = _result(athlete, key)
    assert (result.rpe, result.load_score, result.load_basis) == (3, 55.0, LoadBasis.EXPLICIT)
    _retransform(athlete, key)
    assert (_result(athlete, key).load_score, _result(athlete, key).load_basis) == (55.0, LoadBasis.EXPLICIT)


def test_a_reported_rpe_never_moves_a_swims_load(athlete):
    tick = _tick(athlete, SWIM, swim_report=_swim_report())
    before = _result(athlete, tick.activity_key)
    assert before.load_basis == LoadBasis.DURATION

    _report(athlete, tick.activity_key, session_rpe=9)

    after = _result(athlete, tick.activity_key)
    assert (after.rpe, after.load_score, after.load_basis) == (9, before.load_score, LoadBasis.DURATION)


def test_a_recording_s_own_load_is_never_moved_by_a_reported_rpe(athlete):
    """Even on the flat per-hour fallback, as this ride is (no FTP, no LTHR on file)."""
    ride = sync_listing(athlete, _ride(21500000341))
    before = _result(athlete, ride)

    with use_subject(SUBJECT):
        tools.record_session_report(ride, {"session_rpe": 10})
    _retransform(athlete, ride)

    after = _result(athlete, ride)
    assert (after.load_score, after.load_basis) == (before.load_score, before.load_basis)
    assert after.load_basis != LoadBasis.RPE


def test_an_untick_of_a_superseded_tick_deletes_nothing(athlete):
    """F71: the un-tick read its raw, and a device sync superseded that raw before the un-tick took its
    lock. The superseded raw is the source a retransform re-applies the recording's carried account from
    (``traen.sync.strength_capture.restore_superseded_strength_capture``), and what the athlete provided
    is never deleted: the un-tick finds the session the recording's now, and deletes nothing."""
    tick = _tick(athlete, BIKE)
    with use_athlete(athlete), open_session() as s:
        raw = s.execute(select(RawActivity).where(RawActivity.provider_activity_id == tick.activity_key)).scalar_one()
        ride = sync_listing(athlete, _ride(21500000351))  # its own transaction, committed while this one waits
        removed = manual._delete_rows_for_raw(s, raw)

    assert removed == {"activity_key": tick.activity_key, "deleted": []}
    with use_athlete(athlete), open_session() as s:
        kept = s.execute(select(RawActivity).where(RawActivity.provider_activity_id == tick.activity_key)).scalar_one()
        assert kept.superseded_by == ride
        assert s.execute(select(func.count()).select_from(WithdrawnActivity)).scalar_one() == 0
