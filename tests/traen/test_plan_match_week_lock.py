"""A session becomes done only under its week's lock, the one a plan write holds (``plan_match.lock_plan_week``).

A plan write locks the session's week, runs the past/done guard (``traen.coach.past_guard``), which
reads whether the session already has its matched activity, and commits. The sync's plan match took
no lock, so an activity could be linked to the session between that guard and that commit, and the
write then changed a session that was done. Every test here races two connections on one week, so a
serial test (``test_past_done_guard.py``) cannot stand in for them. A writer that must wait is shown
blocked on a lock in Postgres before it finishes (``tests/traen/lock_wait.py``), and every wait is
bounded well above any healthy duration, so a lock that never comes back fails the test instead of
hanging it.
Invented plan and activities only.
"""

from __future__ import annotations

import datetime as dt
import threading

import pytest
import time_machine
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

import traen.timezone as tz
from tests.traen.activity_fixtures import add_raw
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.lock_wait import blocked_on_a_lock
from tests.traen.plan_seed import seed_week
from traen.analytics.executed_sessions import executed_session_ids_in
from traen.analytics.zones_view import anchor_reader
from traen.app import tools
from traen.app.server import build_app
from traen.app.surface import use_tool_caller
from traen.coach.write import PastOrDoneRefused, put_sessions
from traen.coach.write import put as put_module
from traen.db import scoped
from traen.db.context import use_athlete
from traen.db.errors import LOCK_NOT_AVAILABLE, error_fields
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import get_engine, open_session, session_scope
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import athlete_context, provision_user, use_subject
from traen.enums import SportType
from traen.interactions.input_log import APP
from traen.interactions.session_report import SessionReportError
from traen.interactions.session_report_write import put_session_report
from traen.refusal import CodedRefused
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.plan_sessions import SessionPut
from traen.schemas.session_report import SessionReportPatch
from traen.sync import manual
from traen.sync.activity_flags import FlagRequest, flag_activity
from traen.sync.manual import (
    ManualLogError,
    delete_manual_activity,
    log_manual_activity,
    materialize_completion,
    remove_completion,
)
from traen.sync.service import SyncService

#: Production's tenancy mode: the dashboard's routes and the tools run here (``conftest.runs_fail_closed``).
pytestmark = pytest.mark.fail_closed

SUBJECT = "github|match-lock"
UTC = dt.timezone.utc
#: Wednesday 2026-09-23 (2026-W39) at midday; the week before is 2026-W38.
WEDNESDAY = dt.datetime(2026, 9, 23, 12, 0, tzinfo=UTC)
WEEK, LAST_WEEK = "2026-W39", "2026-W38"
RUN, LAST_RUN = "s_mlock00001", "s_mlock00002"
_TIMEOUT_S = 30.0


def _run(sid: str, day: str) -> str:
    return endurance_session(sport="run", day=day, minutes=45, workout_type="easy", sid=sid, title="Easy run")


@pytest.fixture(autouse=True)
def _utc_zone(monkeypatch):
    """The athlete's calendar is UTC here, so a 07:00Z run is on its session's day on any host."""
    monkeypatch.setattr(tz, "local_zone", lambda: UTC)


@pytest.fixture(autouse=True)
def _plan():
    provision_user(SUBJECT)
    with time_machine.travel(WEDNESDAY, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(LAST_WEEK, [_run(LAST_RUN, "tue")]))
        seed_week(week_yaml(WEEK, [_run(RUN, "wed")]))


@pytest.fixture()
def clock():
    with time_machine.travel(WEDNESDAY, tick=False):
        yield


def _athlete():
    return provision_user(SUBJECT)


def _seed_run(key: str = "mlock-run", start_gmt: str = "2026-09-23 07:00:00") -> None:
    """An unprocessed Garmin run (its summary only), as the sync's fetch leaves it."""
    payload = {
        "activityId": key, "activityName": "Morning Run", "startTimeGMT": start_gmt,
        "activityType": {"typeKey": "running"}, "duration": 2700.0, "distance": 8000.0,
        "averageHR": 140.0, "maxHR": 160.0,
    }
    with use_athlete(_athlete()), open_session() as s:
        add_raw(s, key=key, raw_data=payload, processed=False)


def _pass() -> dict:
    """One transform pass, as the sync runs it after its fetch."""
    with use_athlete(_athlete()), open_session() as s:
        return SyncService(s, match_plan=True).retransform()


def _links() -> dict[str, str | None]:
    with use_athlete(_athlete()), open_session() as s:
        rows = s.execute(
            select(RawActivity.provider_activity_id, ActivityResult.planned_session_id)
            .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
        ).all()
    return dict(rows)


def _unprocessed() -> int:
    with use_athlete(_athlete()), open_session() as s:
        return s.execute(select(func.count()).where(RawActivity.processed.is_(False))).scalar_one()


def _in_thread(run) -> tuple[threading.Thread, threading.Event, list]:
    done, out = threading.Event(), []

    def work():
        try:
            out.append(run())
        except BaseException as exc:  # noqa: BLE001 - handed to the test thread
            out.append(exc)
        finally:
            done.set()

    thread = threading.Thread(target=work)
    thread.start()
    return thread, done, out


def _move(sid: str, to: str):
    """``put_sessions`` of the stored session, dated ``to`` (an ISO date)."""
    with use_subject(SUBJECT):
        token = tools.plan_session(sid)["base_revision"]
    engine = get_engine()
    with use_subject(SUBJECT), athlete_context():
        return put_sessions(
            engine, [SessionPut(session_yaml=_run(sid, to), base_revision=token)], [], author="test",
            reason="moved", read_anchors=anchor_reader(engine), read_executed=executed_session_ids_in,
            allow_past_or_done=False,
        )


def _try_lock(statement, params: dict) -> bool:
    """Whether another connection could take ``statement``'s row locks right now (a short wait, then no)."""
    with use_athlete(_athlete()), session_scope(get_engine()) as s:
        s.execute(text("SET LOCAL lock_timeout = '200ms'"))
        try:
            s.execute(statement, params).all()
        except DBAPIError as exc:
            if error_fields(exc)[1] != LOCK_NOT_AVAILABLE:
                raise
            return False
        return True


_WEEK_ROW = text("SELECT iso_week FROM plan_weeks WHERE iso_week = :week FOR UPDATE")


# ── the match and the plan write's guard serialize ───────────────────────────


def test_no_activity_is_linked_between_a_plan_writes_guard_and_its_commit(monkeypatch, clock):
    """The write moves Wednesday's run to Saturday. Its guard, under its week lock, found the run not
    done; a sync of a Wednesday run that lands in that window must wait for the write and then read the
    run where the write put it, too far from Wednesday to match. Before the lock it linked the run and
    committed first, so the write moved a session that was done."""
    _seed_run()
    real, calls, sync = put_module.guard_past_or_done, [], {}

    def guard_then_sync(*args, **kwargs):
        record = real(*args, **kwargs)
        calls.append(kwargs.get("kept"))
        if len(calls) == 2:  # the check under the week locks, inside the write's transaction
            thread, done, out = _in_thread(_pass)
            sync["run"] = (thread, blocked_on_a_lock(done.is_set), out)
        return record

    monkeypatch.setattr(put_module, "guard_past_or_done", guard_then_sync)
    assert _move(RUN, "2026-09-26").changed is True
    thread, waited, out = sync["run"]
    thread.join(_TIMEOUT_S)
    assert waited, "the sync linked an activity while a plan write held the session's week"
    assert out == [{"transformed": 1, "transform_failed": 0}]
    assert _links() == {"mlock-run": None}


def test_a_plan_write_after_the_match_waits_for_its_commit_and_is_refused(monkeypatch, clock):
    """The sync has linked the run and not committed yet. A write of that run waits for the sync's
    commit at its week lock, and its guard then reads the run as done."""
    _seed_run()
    real = SyncService._match_and_score_adherence
    linked, release = threading.Event(), threading.Event()

    def match_then_hold(self, *args, **kwargs):
        real(self, *args, **kwargs)
        linked.set()
        release.wait(_TIMEOUT_S)

    monkeypatch.setattr(SyncService, "_match_and_score_adherence", match_then_hold)
    thread, _done, out = _in_thread(_pass)
    assert linked.wait(_TIMEOUT_S)
    writer, written, refused = _in_thread(lambda: _move(RUN, "2026-09-26"))
    try:
        assert blocked_on_a_lock(written.is_set), "the plan write did not wait for the sync's commit"
    finally:
        release.set()
        writer.join(_TIMEOUT_S)
        thread.join(_TIMEOUT_S)
    assert isinstance(refused[0], PastOrDoneRefused), refused
    assert f"(session {RUN}): it already has its matched activity" in str(refused[0])
    assert out == [{"transformed": 1, "transform_failed": 0}]
    assert _links() == {"mlock-run": RUN}


def test_a_match_that_waits_out_its_bound_leaves_the_activity_to_the_next_pass(monkeypatch, clock):
    """A plan write that holds the week longer than the bound: the activity's transform stops waiting,
    rolls back whole (no result, no link), and stays unprocessed; the next pass transforms and links it."""
    monkeypatch.setattr(scoped, "LOCK_WAIT", "300ms")
    _seed_run()
    with use_athlete(_athlete()), session_scope(get_engine()) as holder:
        assert scoped.lock_week(holder, WEEK) is not None
        assert _pass() == {"transformed": 0, "transform_failed": 1}
        assert _links() == {} and _unprocessed() == 1
    assert _pass() == {"transformed": 1, "transform_failed": 0}
    assert _links() == {"mlock-run": RUN} and _unprocessed() == 0


def test_the_pass_lets_go_of_a_week_once_its_activity_is_done(monkeypatch, clock):
    """The lock is held to the transaction's commit, so the pass commits each activity: while it
    transforms the second, the first's result is stored and its week is free for a plan write."""
    _seed_run("mlock-tue", "2026-09-22 07:00:00")
    _seed_run("mlock-run", "2026-09-23 07:00:00")
    _seed_run("mlock-last-week", "2026-09-15 07:00:00")
    real, seen = SyncService._transform_raw, []

    def look_first(self, raw, *args, **kwargs):
        if raw.provider_activity_id == "mlock-tue":  # second in start order, after last week's run
            seen.append((_links(), _try_lock(_WEEK_ROW, {"week": LAST_WEEK})))
        return real(self, raw, *args, **kwargs)

    monkeypatch.setattr(SyncService, "_transform_raw", look_first)
    assert _pass() == {"transformed": 3, "transform_failed": 0}
    assert seen == [({"mlock-last-week": LAST_RUN}, True)]


# ── writers that hold a self-report's rows take its week first ───────────────


def _log_run(*, rpe: int | None = None, day: dt.date = dt.date(2026, 9, 23)) -> str:
    """A self-reported run (Wednesday's by default), linked to its session as the log_activity tool links it."""
    with use_athlete(_athlete()), open_session() as s:
        log = ManualActivityLog(sport=SportType.RUN, title="Easy run", date=day,
                                duration_minutes=45, rpe=rpe, source="mcp")
        return log_manual_activity(s, log, match_plan=True).activity_key


def _report(key: str, rpe: int) -> None:
    with use_athlete(_athlete()), open_session() as s:
        put_session_report(s, key, SessionReportPatch(session_rpe=rpe), source=APP)


def test_a_report_on_a_self_report_waits_for_its_week_before_it_holds_the_record(clock):
    """The record write retransforms a self-report, which takes the self-report's week. It takes the
    week first: the sync holds that week when it re-points the self-report's record onto a recording,
    so a record write holding the record while it waited for the week could deadlock with it."""
    key = _log_run()
    _report(key, 5)
    with use_athlete(_athlete()), session_scope(get_engine()) as holder:
        assert scoped.lock_week(holder, WEEK) is not None
        thread, done, out = _in_thread(lambda: _report(key, 7))
        try:
            waited = blocked_on_a_lock(done.is_set)
            record_free = _try_lock(
                text("SELECT sr.id FROM session_reports sr JOIN raw_activities r ON r.id = sr.raw_activity_id "
                     "WHERE r.provider_activity_id = :key FOR UPDATE OF sr"),
                {"key": key},
            )
        finally:
            holder.rollback()
            thread.join(_TIMEOUT_S)
    assert waited, "the record write did not wait for the self-report's week"
    assert record_free, "the record write held the record while it waited for the week"
    assert out == [None]
    with use_athlete(_athlete()), open_session() as s:
        assert s.execute(select(SessionReport.session_rpe)).scalar_one() == 7


def test_a_report_that_waits_while_a_sync_supersedes_its_self_report_lands_on_the_recording(clock):
    """A record write on a self-report waits for its week while a sync holds it, supersedes the self-report
    and moves its record onto the recording. The write reads the self-report again under the lock and
    writes the recording's record (``raw_for_key``, BH-12). Read before the wait, it put the words on a new
    record of the superseded raw, which no read joins."""
    key = _log_run()
    with use_athlete(_athlete()), open_session() as s:
        put_session_report(s, key, SessionReportPatch(session_rpe=5, notes="felt steady"), source=APP)
    _seed_run()
    with use_athlete(_athlete()), session_scope(get_engine()) as sync:
        recording = sync.execute(
            select(RawActivity).where(RawActivity.provider_activity_id == "mlock-run")
        ).scalar_one()
        SyncService(sync, match_plan=True).transform_one(recording)
        thread, done, out = _in_thread(lambda: _report(key, 7))
        waited = blocked_on_a_lock(done.is_set)
    thread.join(_TIMEOUT_S)
    assert waited, "the record write did not wait for the self-report's week"
    assert out == [None]
    with use_athlete(_athlete()), open_session() as s:
        records = s.execute(
            select(RawActivity.provider_activity_id, SessionReport.session_rpe, SessionReport.notes)
            .join(SessionReport, SessionReport.raw_activity_id == RawActivity.id)
        ).all()
    assert records == [("mlock-run", 7, "felt steady")]


@pytest.mark.parametrize("day", ["2026-09-23", "2026-09-09"], ids=["planned-week", "week-with-no-plan"])
def test_a_first_report_that_waits_while_a_sync_supersedes_its_self_report_lands_on_the_recording(
    monkeypatch, clock, day,
):
    """The same race on a self-report with no record yet, also in a week with no plan row: there the record
    write and the sync queue on the week's link lock (``lock_plan_week``). With the row lock alone they did not
    wait for each other there, and the words landed on a new record of the superseded raw. The write handed to
    the recording still waits for no lock longer than the bound, which the savepoint's rollback undid."""
    key = _log_run(day=dt.date.fromisoformat(day))
    _seed_run(start_gmt=f"{day} 07:00:00")
    real, bounds = manual.carried_words, []

    def bound_then_ask(db, raw, fields):
        if threading.current_thread() is not threading.main_thread():  # the record write's, not the sync's
            bounds.append(db.execute(text("SHOW lock_timeout")).scalar_one())
        return real(db, raw, fields)

    monkeypatch.setattr(manual, "carried_words", bound_then_ask)
    with use_athlete(_athlete()), session_scope(get_engine()) as sync:
        recording = sync.execute(
            select(RawActivity).where(RawActivity.provider_activity_id == "mlock-run")
        ).scalar_one()
        SyncService(sync, match_plan=True).transform_one(recording)

        def report():
            with use_athlete(_athlete()), open_session() as s:
                return put_session_report(
                    s, key, SessionReportPatch(session_rpe=7, notes="legs heavy"), source=APP,
                ).activity_key

        thread, done, out = _in_thread(report)
        waited = blocked_on_a_lock(done.is_set)
    thread.join(_TIMEOUT_S)
    assert waited, "the record write did not wait for the self-report's week"
    assert out == ["mlock-run"]
    with use_athlete(_athlete()), open_session() as s:
        records = s.execute(
            select(RawActivity.provider_activity_id, SessionReport.session_rpe, SessionReport.notes)
            .join(SessionReport, SessionReport.raw_activity_id == RawActivity.id)
        ).all()
    assert records == [("mlock-run", 7, "legs heavy")]
    assert bounds == [scoped.LOCK_WAIT]


def test_a_report_on_a_self_report_deleted_while_it_waits_is_an_unknown_activity(clock):
    """A record write waits for its self-report's week while a delete of the self-report holds it (the delete
    takes the week first, ``traen.db.locks``). Under the lock the write finds no raw: an unknown activity
    (``SessionReportError``, the dashboard's 404), where it raised the database's own error."""
    key = _log_run()
    with use_athlete(_athlete()), session_scope(get_engine()) as holder:
        delete_manual_activity(holder, key)
        thread, done, out = _in_thread(lambda: _report(key, 7))
        waited = blocked_on_a_lock(done.is_set)
    thread.join(_TIMEOUT_S)
    assert waited, "the record write did not wait for the self-report's week"
    assert len(out) == 1 and isinstance(out[0], SessionReportError), out
    assert _records_and_raws() == (0, 0)


def test_a_tick_waits_for_its_week_before_it_holds_what_an_untick_left(clock):
    """The tick takes its session's week before the detached record it brings back: the sync holds the
    week when a recording of that session picks the same record up."""
    with use_athlete(_athlete()), open_session() as s:
        key = materialize_completion(s, RUN).activity_key
    _report(key, 6)
    with use_athlete(_athlete()), open_session() as s:
        remove_completion(s, RUN)
    with use_athlete(_athlete()), session_scope(get_engine()) as holder:
        assert scoped.lock_week(holder, WEEK) is not None

        def tick():
            with use_athlete(_athlete()), open_session() as s:
                return materialize_completion(s, RUN).report_reattached

        thread, done, out = _in_thread(tick)
        try:
            waited = blocked_on_a_lock(done.is_set)
            detached_free = _try_lock(
                text("SELECT id FROM session_reports WHERE detached_from_session = :sid FOR UPDATE"),
                {"sid": RUN},
            )
        finally:
            holder.rollback()
            thread.join(_TIMEOUT_S)
    assert waited, "the tick did not wait for its session's week"
    assert detached_free, "the tick held the detached record while it waited for the week"
    assert out == [True]


def test_a_flag_on_a_self_report_waits_for_its_week_before_it_holds_the_raw(clock):
    """The operator's flag retransforms the activity it names, which for a self-report takes its week. It
    takes the week before the raw's lock: a tick or a record write holds that week when it rewrites the same
    raw, so a flag holding the raw while it waited for the week could deadlock with it."""
    key = _log_run()
    with use_athlete(_athlete()), session_scope(get_engine()) as holder:
        assert scoped.lock_week(holder, WEEK) is not None

        def flag():
            with use_athlete(_athlete()), open_session() as s:
                return flag_activity(s, FlagRequest(activity=key, reason="typed the wrong distance")).flag.activity_key

        thread, done, out = _in_thread(flag)
        try:
            waited = blocked_on_a_lock(done.is_set)
            raw_free = _try_lock(
                text("SELECT id FROM raw_activities WHERE provider_activity_id = :key FOR UPDATE"), {"key": key},
            )
        finally:
            holder.rollback()
            thread.join(_TIMEOUT_S)
    assert waited, "the flag did not wait for the self-report's week"
    assert raw_free, "the flag held the self-report's raw while it waited for the week"
    assert out == [key]
    assert _links() == {key: RUN}


def _tick():
    with use_athlete(_athlete()), open_session() as s:
        return materialize_completion(s, RUN)


@pytest.mark.parametrize("before, to, booked", [
    ("2026-09-25", "2026-09-23", "2026-09-23"),
    (None, "2026-09-26", None),
], ids=["moved-to-today", "moved-past-today"])
def test_a_tick_reads_its_session_once_it_holds_the_week(monkeypatch, clock, before, to, booked):
    """A plan write moves the session while the tick waits for its week. The tick reads the session under the
    lock: one moved to today is booked today, one moved past today is refused (BH-49). Read before the lock,
    the Friday session moved to today was refused as a day ahead, and today's moved to Saturday was booked
    today, done before its day."""
    if before is not None:
        assert _move(RUN, before).changed is True
    real, calls, tick = put_module.guard_past_or_done, [], {}

    def guard_then_tick(*args, **kwargs):
        record = real(*args, **kwargs)
        calls.append(kwargs.get("kept"))
        if len(calls) == 2:  # the check under the week locks, inside the write's transaction
            thread, done, out = _in_thread(_tick)
            tick["run"] = (thread, blocked_on_a_lock(done.is_set), out)
        return record

    monkeypatch.setattr(put_module, "guard_past_or_done", guard_then_tick)
    assert _move(RUN, to).changed is True
    thread, waited, out = tick["run"]
    thread.join(_TIMEOUT_S)
    assert waited, "the tick did not wait for the week the plan write held"
    if booked is None:
        assert isinstance(out[0], ManualLogError) and "after today" in str(out[0]), out
        assert _links() == {}
    else:
        assert not isinstance(out[0], BaseException), out
        assert out[0].date == booked
        assert _links() == {out[0].activity_key: RUN}


# ── a wait that runs out answers busy ────────────────────────────────────────


def _records_and_raws() -> tuple[int, int]:
    with use_athlete(_athlete()), open_session() as s:
        return (s.execute(select(func.count()).select_from(SessionReport)).scalar_one(),
                s.execute(select(func.count()).select_from(RawActivity)).scalar_one())


def test_a_log_record_or_delete_tool_that_waits_out_its_bound_answers_busy(monkeypatch, clock):
    """``log_activity``, ``record_session_report`` and ``delete_logged_activity`` wait for a held week no longer
    than the bound, and answer BUSY with nothing written, as a plan write does (``plan_gate.refused_when_busy``);
    the first two answered the bare database error, and the delete took no week."""
    key = _log_run()
    monkeypatch.setattr(scoped, "LOCK_WAIT", "300ms")
    with use_athlete(_athlete()), session_scope(get_engine()) as holder:
        assert scoped.lock_week(holder, WEEK) is not None
        with use_subject(SUBJECT), use_tool_caller("chat"):
            with pytest.raises(CodedRefused, match="^BUSY: "):
                tools.log_activity("run", "Easy run", "2026-09-23", 30, rpe=6, allow_duplicate=True)
            with pytest.raises(CodedRefused, match="^BUSY: "):
                tools.record_session_report(key, {"session_rpe": 6})
            with pytest.raises(CodedRefused, match="^BUSY: "):
                tools.delete_logged_activity(key)
        holder.rollback()
    assert _records_and_raws() == (0, 1)


def test_a_tick_whose_session_moves_to_another_week_while_it_waits_is_busy(monkeypatch, clock):
    """A plan write moves the session to next week while the dashboard's tick waits for this week. Under the
    lock the tick finds it gone from the week it holds and writes nothing: busy, 503, which the dashboard sends
    again (``interactions_api.busy_as_503``); it answered 409, which the dashboard reads as a refusal that a
    resend meets again. Sent again, the tick waits for the week the session is in now and answers for it: a
    day ahead, refused (BH-49)."""
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    real, calls, tick = put_module.guard_past_or_done, [], {}
    with TestClient(build_app()) as client:

        def put_tick():
            return client.put(f"/api/sessions/{RUN}/completion", json={"completed": True})

        def guard_then_tick(*args, **kwargs):
            record = real(*args, **kwargs)
            calls.append(kwargs.get("kept"))
            if len(calls) == 2:  # the check under the week locks, inside the write's transaction
                thread, done, out = _in_thread(put_tick)
                tick["run"] = (thread, blocked_on_a_lock(done.is_set), out)
            return record

        monkeypatch.setattr(put_module, "guard_past_or_done", guard_then_tick)
        assert _move(RUN, "2026-09-30").changed is True
        thread, waited, out = tick["run"]
        thread.join(_TIMEOUT_S)
        again = put_tick()
    assert waited, "the tick did not wait for the week the plan write held"
    assert out[0].status_code == 503, out[0].text
    assert _links() == {}
    assert again.status_code == 409 and "after today" in again.text, again.text


def test_a_tick_or_report_that_waits_out_its_bound_answers_503(monkeypatch, clock):
    """The dashboard's tick and report form answer 503 to a lock wait that ran out, with nothing written, so
    the dashboard sends them again (``interactions_api.busy_as_503``); they answered 500."""
    key = _log_run()
    monkeypatch.setattr(scoped, "LOCK_WAIT", "300ms")
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as client, use_athlete(_athlete()), session_scope(get_engine()) as holder:
        assert scoped.lock_week(holder, WEEK) is not None
        tick = client.put(f"/api/sessions/{RUN}/completion", json={"completed": True})
        report = client.put(f"/api/activities/{key}/report", json={"session_rpe": 6})
        holder.rollback()
    assert (tick.status_code, report.status_code) == (503, 503), (tick.text, report.text)
    assert _records_and_raws() == (0, 1)
