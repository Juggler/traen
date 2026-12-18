"""The swim-parse JOB — the press that outlives its request.

The 2-minute client timeout was killing every real parse (three highest-effort
samples in series plus an escalation), and the athlete's words went with it.
These tests are the guarantees that replaced it: a parse keeps going with no
client attached, a reload finds it, a cancel stops it and hands the text back,
a failure hands the text back with a reason, and a process that dies or is
replaced mid-parse hands the job to the next one rather than losing it.

The model is a scripted stand-in throughout (a parse is billable). Gates are
``threading.Event``s, settable from the test thread while the pump lives on
the TestClient's portal loop; ``client.portal.call`` runs registry coroutines
on that loop the way the lifespan would.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import threading
import time
from functools import partial

import pytest
from sqlalchemy import select
from sqlalchemy import text as sa_text

from tests.traen.swim_report_fixtures import (
    SESSION,
    SWIM_TEXT,
    _canned_report,
    _seed_css,
    press,
    settle,
)
from traen import job_queue
from traen.db.context import use_athlete
from traen.db.interactions_models import SwimParseJob
from traen.db.session import get_engine, open_session
from traen.db.tenancy import resolve_athlete_id
from traen.interactions import swim_jobs
from traen.llm.swim_parse import SwimParseError, SwimParseTruncatedError, SwimParseUnavailableError
from traen.schemas.swim_report import ParseFlag
from traen.sync.manual import SessionMoved


def _gated_parse(monkeypatch, gate: threading.Event, report, *, progress_before_gate=(1, 3)):
    """A parse that reports one sample done, then holds until the test releases
    it (polled — a threading.Event is settable from the test thread)."""
    import asyncio

    calls: list[dict] = []

    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        calls.append({"text": text})
        if progress is not None:
            await progress(*progress_before_gate)
        while not gate.is_set():
            await asyncio.sleep(0.01)
        return report.model_copy(update={"text": text})

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)
    return calls


def _raising_parse(monkeypatch, exc_factory):
    calls: list[dict] = []

    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        calls.append({"text": text})
        raise exc_factory()

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)
    return calls


def _job(client) -> dict | None:
    return client.get(f"/api/sessions/{SESSION}/swim-report/job").json()["job"]


def _wait_until(predicate, timeout: float = 5.0, what: str = "condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError(f"{what} never happened")


def _activities(client) -> list:
    return client.get("/api/activities").json()["activities"]


def _waits_on(locktypes: tuple[str, ...], statement: str) -> bool:
    """Whether a connection to this test database waits for a lock of one of ``locktypes`` while running
    a statement that holds ``statement``: the one wait a test means, so no other wait releases its gate."""
    with get_engine().connect() as c:
        return c.execute(sa_text(
            "SELECT EXISTS (SELECT 1 FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid"
            " WHERE NOT l.granted AND a.datname = current_database()"
            " AND l.locktype = ANY(:locktypes) AND strpos(a.query, :statement) > 0)"
        ), {"locktypes": list(locktypes), "statement": statement}).scalar_one()


def _a_cancel_waits_on_the_row() -> bool:
    """The Cancel's UPDATE waiting on the row a pump's write holds: on that transaction's id (the first
    waiter) or on the row's tuple lock (a later one)."""
    return _waits_on(("transactionid", "tuple"), "UPDATE swim_parse_jobs")


def _a_press_waits_on_the_session() -> bool:
    """A press waiting on the advisory lock another press of the same session holds (``create_job``)."""
    return _waits_on(("advisory",), "pg_advisory_xact_lock")


def test_a_running_parse_survives_the_request_and_is_found_on_reload(
    client, swim_athlete, monkeypatch
):
    """The press returns before the model does; a later GET — a reload, another
    device — finds the parse running with its progress, and then its result."""
    gate = threading.Event()
    _gated_parse(monkeypatch, gate, _canned_report())

    r = client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT})
    assert r.status_code == 202

    running = _wait_until(
        lambda: (j := _job(client)) and j["status"] == "running" and j["progress"]["done"] == 1 and j,
        what="the job running with one sample done",
    )
    assert running["progress"] == {"done": 1, "total": 3}
    assert running["started_at"] is not None
    assert running["attempts"] == 1
    assert running["text"] == SWIM_TEXT

    gate.set()
    job = settle(client)
    assert job["status"] == "written"
    assert job["report"]["confirmed"] is True
    assert job["finished_at"] is not None
    assert len(_activities(client)) == 1
    # Still there afterwards — a reload after the write sees what was recorded.
    assert _job(client)["status"] == "written"


def test_busy_session_refuses_a_second_press(client, swim_athlete, monkeypatch):
    gate = threading.Event()
    calls = _gated_parse(monkeypatch, gate, _canned_report())

    assert client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT}).status_code == 202
    second = client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": "something else"})
    assert second.status_code == 409
    assert "already being read" in second.json()["detail"]

    gate.set()
    settle(client)
    assert len(calls) == 1, "the refused press must not have bought a parse"


def test_cancel_while_running_records_nothing_and_keeps_the_text(
    client, swim_athlete, monkeypatch
):
    gate = threading.Event()  # never released: only the cancel ends this parse
    _gated_parse(monkeypatch, gate, _canned_report())

    assert client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT}).status_code == 202
    _wait_until(lambda: (j := _job(client)) and j["status"] == "running", what="the job running")

    r = client.delete(f"/api/sessions/{SESSION}/swim-report/job")
    assert r.status_code == 200
    cancelled = r.json()["job"]
    assert cancelled["status"] == "cancelled"
    assert cancelled["text"] == SWIM_TEXT, "the words come back with the cancel"

    # The pump is gone, nothing was recorded, and a reload shows a clean box.
    _wait_until(lambda: not swim_jobs.JOBS.is_running(cancelled["id"]), what="the pump stopping")
    assert _activities(client) == []
    assert _job(client) is None
    # Dropping again is a no-op, not an error.
    assert client.delete(f"/api/sessions/{SESSION}/swim-report/job").json()["job"] is None


def test_a_cancelled_row_is_never_resurrected_by_its_own_pump(client, swim_athlete, monkeypatch):
    """The row is settled before the task is cancelled; if the parse still
    completes (it was mid-await), its outcome must be dropped, not written."""
    gate = threading.Event()
    _gated_parse(monkeypatch, gate, _canned_report())
    assert client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT}).status_code == 202
    _wait_until(lambda: (j := _job(client)) and j["status"] == "running", what="the job running")

    with use_athlete(swim_athlete), open_session() as s:
        job = swim_jobs.cancel_active(s, SESSION)  # the row alone — no task cancel
        job_id = job.id
    gate.set()  # the parse now finishes normally on the pump
    _wait_until(lambda: not swim_jobs.JOBS.is_running(job_id), what="the pump finishing")

    with use_athlete(swim_athlete), open_session() as s:
        row = swim_jobs.get_job(s, job_id)
        assert row.status == "cancelled"
        assert row.result is None
    assert _activities(client) == []


@pytest.mark.parametrize("ending", ["written", "unreadable", "unreachable"])
def test_a_pump_whose_row_another_adopted_lands_nothing(client, swim_athlete, monkeypatch, ending):
    """A pump that was only slow, whose row another process adopted as stale (attempt 2), used to
    write and settle over the adopter's row, or hand it back to the queue under it: every write after
    the claim matched ``running`` alone. They are bound to the claim's token now (``job_queue``)."""
    gate = threading.Event()

    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        await progress(1, 3)
        while not gate.is_set():
            await asyncio.sleep(0.01)
        if ending == "unreadable":
            raise SwimParseError("nothing schema-valid")
        if ending == "unreachable":
            raise SwimParseUnavailableError("provider down")
        return _canned_report().model_copy(update={"text": text})

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)
    assert client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT}).status_code == 202
    running = _wait_until(
        lambda: (j := _job(client)) and j["status"] == "running" and j["progress"]["done"] == 1 and j,
        what="the job running with one sample done",
    )
    with use_athlete(swim_athlete), open_session() as s:  # another process adopts it as stale
        s.execute(
            sa_text("UPDATE swim_parse_jobs SET heartbeat_at = now() - interval '10 minutes' WHERE id = :id"),
            {"id": running["id"]},
        )
        assert swim_jobs.claim(s, running["id"]).attempt == 2
    gate.set()  # the first pump's parse now ends
    _wait_until(lambda: not swim_jobs.JOBS.is_running(running["id"]), what="the first pump ending")

    with use_athlete(swim_athlete), open_session() as s:
        row = swim_jobs.get_job(s, running["id"])
        assert (row.status, row.attempts, row.result, row.error) == ("running", 2, None, None)
    assert _activities(client) == []


def test_a_cancel_landing_during_the_write_waits_and_finds_it_written(client, swim_athlete, monkeypatch):
    """The pump's last look, the activity and the settle used to be three transactions: a Cancel
    landing after the look and before the write left the activity recorded under a job that read
    ``cancelled``. They are one now (``write_owned``), so that Cancel waits on the row and finds it
    written, and the job and the log agree."""

    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        return _canned_report().model_copy(update={"text": text})

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)
    real_materialize = swim_jobs.materialize_completion
    answers: list = []

    def _cancel_lands_first(s, session_id, **kw):
        cancel = threading.Thread(
            target=lambda: answers.append(client.delete(f"/api/sessions/{SESSION}/swim-report/job"))
        )
        cancel.start()
        _wait_until(lambda: not cancel.is_alive() or _a_cancel_waits_on_the_row(),
                    what="the cancel landing, or waiting on the row")
        return real_materialize(s, session_id, **kw)

    monkeypatch.setattr(swim_jobs, "materialize_completion", _cancel_lands_first)
    r = client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT})
    assert r.status_code == 202
    job_id = r.json()["job"]["id"]
    _wait_until(lambda: answers, what="the cancel's answer")
    _wait_until(lambda: not swim_jobs.JOBS.is_running(job_id), what="the pump ending")

    with use_athlete(swim_athlete), open_session() as s:
        status = swim_jobs.get_job(s, job_id).status
    recorded = len(_activities(client))
    assert (status, recorded) in {("cancelled", 0), ("written", 1)}, f"the job reads {status} over {recorded}"
    assert status == "written"
    assert answers[0].json()["job"]["status"] == "written"  # the Cancel closed the read-back, nothing more


def test_two_presses_at_once_buy_one_parse(client, swim_athlete, monkeypatch):
    """A press looked for an active job, then wrote one: two presses at once each looked before the
    other had committed, both wrote, and the session bought two parses. They wait on one lock now
    (``create_job``), so the second finds the first's row."""
    calls = _raising_parse(monkeypatch, lambda: SwimParseError("nothing schema-valid"))
    real_create = swim_jobs.create_job
    first_written, let_go = threading.Event(), threading.Event()

    def _first_holds_its_transaction(s, **kw):
        job = real_create(s, **kw)
        if not first_written.is_set():
            first_written.set()
            assert let_go.wait(10), "the test never let the first press commit"
        return job

    monkeypatch.setattr(swim_jobs, "create_job", _first_holds_its_transaction)
    outcomes: list = []

    def _press(text: str) -> None:
        submit = partial(swim_jobs.JOBS.submit, athlete_id=swim_athlete, session_id=SESSION, text=text,
                         css_seconds_per_100m=None)
        try:
            outcomes.append(client.portal.call(submit))
        except swim_jobs.SessionBusyError as exc:
            outcomes.append(exc)

    first = threading.Thread(target=_press, args=(SWIM_TEXT,))
    first.start()
    assert first_written.wait(5), "the first press never wrote its row"
    second = threading.Thread(target=_press, args=("200 easy",))
    second.start()
    _wait_until(lambda: not second.is_alive() or _a_press_waits_on_the_session(),
                what="the second press waiting on the first, or done")
    let_go.set()
    first.join(10)
    second.join(10)

    assert [type(o).__name__ for o in outcomes].count("SessionBusyError") == 1, outcomes
    settle(client)
    with use_athlete(swim_athlete), open_session() as s:
        jobs = s.execute(select(SwimParseJob.id).where(SwimParseJob.session_id == SESSION)).all()
    assert len(jobs) == 1
    assert len(calls) == 1


def test_a_failed_parse_keeps_the_text_and_says_why(client, swim_athlete, monkeypatch):
    calls = _raising_parse(monkeypatch, lambda: SwimParseError("nothing schema-valid"))

    job = press(client)
    assert job["status"] == "failed"
    assert job["error"] == swim_jobs.MSG_UNREADABLE
    assert job["text"] == SWIM_TEXT
    assert len(calls) == 1, "a bad parse is not retried — rewording is the fix"
    assert _activities(client) == []

    with use_athlete(swim_athlete), open_session() as s:
        row = swim_jobs.get_job(s, job["id"])
        assert "nothing schema-valid" in row.error_detail  # the operator's line

    # Dismissing closes the read-back; the row (and the text) stays.
    assert client.delete(f"/api/sessions/{SESSION}/swim-report/job").json()["job"]["status"] == "failed"
    assert _job(client) is None
    with use_athlete(swim_athlete), open_session() as s:
        assert swim_jobs.get_job(s, job["id"]).text == SWIM_TEXT


def test_an_unreachable_model_is_retried_then_reported(client, swim_athlete, monkeypatch):
    """A transport failure is not the athlete's problem to reword: the job is
    handed back and tried again, a bounded number of times, and only then
    fails — with a sentence that says to try later, not to rephrase."""
    calls = _raising_parse(monkeypatch, lambda: SwimParseUnavailableError("provider down"))

    assert client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT}).status_code == 202
    queued = _wait_until(
        lambda: (j := _job(client)) and j["status"] == "queued" and j["attempts"] == 1 and j,
        what="the first attempt handing the job back",
    )
    assert queued["error"] is None

    # The sweeper would adopt it within a minute; the test is the sweeper.
    assert client.portal.call(swim_jobs.JOBS.adopt_orphans) == 1
    _wait_until(
        lambda: (j := _job(client)) and j["status"] == "queued" and j["attempts"] == 2,
        what="the second attempt handing the job back",
    )
    assert client.portal.call(swim_jobs.JOBS.adopt_orphans) == 1
    job = settle(client)
    assert job["status"] == "failed"
    assert job["attempts"] == swim_jobs.MAX_ATTEMPTS
    assert job["error"] == swim_jobs.MSG_UNAVAILABLE
    assert job["text"] == SWIM_TEXT
    assert len(calls) == swim_jobs.MAX_ATTEMPTS
    assert _activities(client) == []


def test_a_reply_cut_short_is_retried_and_never_blamed_on_the_wording(
    client, swim_athlete, monkeypatch
):
    """The model stopping at its output ceiling is the budget failing, not the
    athlete's text: the job is handed back and tried again, bounded, and if it
    keeps happening the sentence says to try again — never to rephrase."""
    calls = _raising_parse(monkeypatch, lambda: SwimParseTruncatedError("stopped at max_output_tokens"))

    assert client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT}).status_code == 202
    _wait_until(
        lambda: (j := _job(client)) and j["status"] == "queued" and j["attempts"] == 1,
        what="the first attempt handing the job back",
    )
    assert client.portal.call(swim_jobs.JOBS.adopt_orphans) == 1
    _wait_until(
        lambda: (j := _job(client)) and j["status"] == "queued" and j["attempts"] == 2,
        what="the second attempt handing the job back",
    )
    assert client.portal.call(swim_jobs.JOBS.adopt_orphans) == 1
    job = settle(client)
    assert job["status"] == "failed"
    assert job["attempts"] == swim_jobs.MAX_ATTEMPTS
    assert job["error"] == swim_jobs.MSG_CUT_SHORT
    assert "reword" not in job["error"].lower()
    assert job["text"] == SWIM_TEXT
    assert len(calls) == swim_jobs.MAX_ATTEMPTS

    with use_athlete(swim_athlete), open_session() as s:
        assert "max_output_tokens" in swim_jobs.get_job(s, job["id"]).error_detail


def test_a_session_that_moved_weeks_during_the_write_is_handed_back_not_failed(client, swim_athlete, monkeypatch):
    """The session moving to another week while the write waited for its week (``SessionMoved``) is
    busy, as the confirm and the tick answer it, never a refusal: the pump failed the job with it. It
    hands the job back now, and the next attempt writes it under the week the session is in."""
    calls: list[str] = []

    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        calls.append(text)
        return _canned_report().model_copy(update={"text": text})

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)
    real_materialize = swim_jobs.materialize_completion
    moved: list[bool] = []

    def _moved_once(s, session_id, **kw):
        if not moved:
            moved.append(True)
            raise SessionMoved("this session moved to another week while it was being marked; mark it again")
        return real_materialize(s, session_id, **kw)

    monkeypatch.setattr(swim_jobs, "materialize_completion", _moved_once)
    assert client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT}).status_code == 202
    queued = _wait_until(
        lambda: (j := _job(client)) and j["status"] == "queued" and j["attempts"] == 1 and j,
        what="the first attempt handing the job back",
    )
    assert queued["error"] is None
    assert _activities(client) == []
    assert client.portal.call(swim_jobs.JOBS.adopt_orphans) == 1
    job = settle(client)
    assert (job["status"], job["attempts"]) == ("written", 2)
    assert len(_activities(client)) == 1
    assert len(calls) == 2


def test_a_session_still_moving_on_the_last_attempt_says_so_never_reword(client, swim_athlete, monkeypatch):
    """On the last attempt a moved session fails the job with its own sentence: the athlete's wording
    did not fail, so the answer never asks them to reword it."""
    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        return _canned_report().model_copy(update={"text": text})

    def _moved(s, session_id, **kw):
        raise SessionMoved("this session moved to another week while it was being marked; mark it again")

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)
    monkeypatch.setattr(swim_jobs, "materialize_completion", _moved)
    monkeypatch.setattr(swim_jobs, "MAX_ATTEMPTS", 1)
    assert client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT}).status_code == 202
    job = settle(client)
    assert job["status"] == "failed"
    assert job["error"] == "this session moved to another week while it was being marked; mark it again"
    assert "reword" not in job["error"]
    assert _activities(client) == []


def test_the_parse_is_accounted_to_the_athletes_own_login(client, swim_athlete, monkeypatch):
    """The cost ledger resolves the subject it is handed against `users.subject`.
    The job used to hand it the athlete's UUID, which resolves to nobody, so no swim
    parse was ever accounted — production held zero `swim:parse` rows on 2026-09-25,
    and the spend that would have shown the reasoning budget running dry was
    invisible."""
    seen: list[str] = []

    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        seen.append(subject)
        return _canned_report().model_copy(update={"text": text})

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)

    assert press(client)["status"] == "written"
    assert seen == ["dev@example.com"]
    assert resolve_athlete_id(seen[0]) == swim_athlete


def test_shutdown_hands_the_job_back_and_the_next_boot_resumes_it(
    client, swim_athlete, monkeypatch
):
    """A deploy replaces the process mid-parse. The dying process flips the row
    back to queued; the replacement adopts it at boot and finishes the job."""
    gate = threading.Event()
    calls = _gated_parse(monkeypatch, gate, _canned_report())

    assert client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT}).status_code == 202
    # Wait for the PARSE, not for the status that precedes it. `claim` flips the row to
    # `running` one thread call before the parse starts -- the very window
    # `test_a_shutdown_during_the_pumps_first_read_still_hands_the_job_back` pins
    # deliberately below. Waiting on `running` alone let a loaded runner shut down
    # inside that window, so the first process claimed but never parsed: `attempts == 2`
    # still passed and `len(calls) == 2` failed at 1. `_gated_parse` appends to `calls`
    # and only then reports its first sample, so `progress.done == 1` is proof the parse
    # body is in. Same idiom as the running-parse test above.
    running = _wait_until(
        lambda: (j := _job(client)) and j["status"] == "running" and j["progress"]["done"] == 1 and j,
        what="the job running with its first sample done",
    )
    assert len(calls) == 1, "the first process's parse must be in before the deploy lands"

    client.portal.call(swim_jobs.JOBS.shutdown)  # the deploy
    handed_back = _job(client)
    assert handed_back["status"] == "queued"
    assert handed_back["attempts"] == 1
    assert handed_back["text"] == SWIM_TEXT
    assert not swim_jobs.JOBS.is_running(running["id"])

    gate.set()  # the replacement's parse runs straight through
    assert client.portal.call(swim_jobs.JOBS.adopt_orphans) == 1  # the boot
    job = settle(client)
    assert job["status"] == "written"
    assert job["attempts"] == 2
    assert len(calls) == 2, "the parse ran once per process"
    assert len(_activities(client)) == 1


def test_a_shutdown_during_the_pumps_first_read_still_hands_the_job_back(
    client, swim_athlete, monkeypatch
):
    """The claim flips the row to running one thread call before the parse
    starts. A deploy that lands inside that call must still hand the row back:
    an interruption must never abandon a thread call whose result decides
    what the row has to say, or the row stays running until its heartbeat
    goes stale and the next boot waits minutes for work it could have had."""
    gate = threading.Event()
    calls = _gated_parse(monkeypatch, gate, _canned_report())
    in_read = threading.Event()
    release_read = threading.Event()
    real_get_job = swim_jobs.get_job

    def _held_get_job(s, job_id):
        row = real_get_job(s, job_id)
        if row is not None and row.status == swim_jobs.RUNNING and not in_read.is_set():
            in_read.set()  # the pump's snapshot read, in flight
            assert release_read.wait(5.0), "the test never released the read"
        return row

    monkeypatch.setattr(swim_jobs, "get_job", _held_get_job)

    assert client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT}).status_code == 202
    assert in_read.wait(5.0), "the pump never reached its first read"

    interrupted = threading.Event()
    real_interrupt = swim_jobs.JOBS._interrupt

    def _interrupt(job_id):
        real_interrupt(job_id)
        interrupted.set()

    monkeypatch.setattr(swim_jobs.JOBS, "_interrupt", _interrupt)
    shutting_down = client.portal.start_task_soon(swim_jobs.JOBS.shutdown)  # the deploy
    assert interrupted.wait(5.0), "the deploy never interrupted the pump"  # while the read is still in flight
    release_read.set()
    shutting_down.result(timeout=10)

    handed_back = _job(client)
    assert handed_back["status"] == "queued"
    assert handed_back["attempts"] == 1
    assert handed_back["text"] == SWIM_TEXT

    gate.set()
    assert client.portal.call(swim_jobs.JOBS.adopt_orphans) == 1  # the boot
    job = settle(client)
    assert job["status"] == "written"
    assert job["attempts"] == 2
    assert len(calls) == 1, "the interrupted process never reached the parse"
    assert len(_activities(client)) == 1


def test_a_stale_running_job_is_adopted_but_a_live_one_is_not(client, swim_athlete):
    """The heartbeat is what separates a dead owner from a slow one."""
    with use_athlete(swim_athlete), open_session() as s:
        live = swim_jobs.create_job(s, session_id="s_aaaaaa0001", text="live", css_seconds_per_100m=None)
        stale = swim_jobs.create_job(s, session_id="s_aaaaaa0002", text="stale", css_seconds_per_100m=None)
        waiting = swim_jobs.create_job(s, session_id="s_aaaaaa0003", text="queued", css_seconds_per_100m=None)
        assert swim_jobs.claim(s, live.id).token == 1
        assert swim_jobs.claim(s, stale.id).token == 1
        s.execute(
            sa_text("UPDATE swim_parse_jobs SET heartbeat_at = now() - interval '10 minutes' WHERE id = :id"),
            {"id": stale.id},
        )
        orphans = job_queue.orphan_ids(s, SwimParseJob, stale_s=swim_jobs.STALE_S)
        assert set(orphans) == {stale.id, waiting.id}
        # A second claim on the live row is refused; on the stale one it is an adoption.
        assert swim_jobs.claim(s, live.id) is None
        assert swim_jobs.claim(s, stale.id).token == 2
        # The adopted row is the second claim's: the first claimant beats, settles and hands back nothing.
        assert swim_jobs.beat(s, stale.id, 1) is False
        assert swim_jobs.finish(s, stale.id, 1, status="written", result={}) is False
        assert swim_jobs.requeue(s, stale.id, 1) is False
        assert swim_jobs.beat(s, stale.id, 2) is True
        # A beat on a row that stopped running says so — the pump's cue to stop.
        assert swim_jobs.beat(s, live.id, 1) is True
        assert swim_jobs.cancel_active(s, "s_aaaaaa0001") is not None
        assert swim_jobs.beat(s, live.id, 1) is False
        assert swim_jobs.finish(s, live.id, 1, status="written", result={}) is False


def test_confirm_settles_the_draft_job(client, swim_athlete, monkeypatch):
    """Answering the draft's question and keeping it must close the job too,
    or a reload would offer the same question about a swim already recorded."""
    contested = _canned_report().model_copy(update={
        "flags": [ParseFlag(
            code="UNIT_AMBIGUOUS", set_order=2, severity="ask",
            message="two readings", options=["WORK 8x100m st1:40", "WORK 4x2x100m st1:40"],
        )],
    })

    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        return contested.model_copy(update={"text": text})

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)

    draft = press(client)
    assert draft["status"] == "draft"
    ok = client.post(
        f"/api/sessions/{SESSION}/swim-report/confirm",
        json={"report": draft["report"], "answers": {"2": "WORK 4x2x100m st1:40"}},
    )
    assert ok.status_code == 200 and ok.json()["written"] is True

    job = _job(client)
    assert job["id"] == draft["id"]
    assert job["status"] == "written"
    assert job["report"]["sets"][1]["rounds"] == 4
    assert len(_activities(client)) == 1


def test_confirm_ignores_a_css_the_client_sent(client, swim_athlete, monkeypatch):
    """F12: the CSS a confirmed report is priced on is the server's (the draft job's, which the
    pipeline resolved for the session's day), never one the client posted back: a threshold enters
    the load only through the pipeline."""
    from tests.traen.swim_report_fixtures import VAGUE_TEXT, _vague_parse

    _seed_css(swim_athlete, 85.0)
    contested = [ParseFlag(
        code="SAMPLES_DISAGREED", set_order=1, severity="ask", message="independent reads of this set disagreed",
        options=["WORK 25m @0:18", "WORK 12x25m @0:18"],
    )]

    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        # The real parse freezes the CSS it is handed (`llm/swim_parse.py::_to_report`).
        return _vague_parse(text=text, flags=contested, css_seconds_per_100m=css_seconds_per_100m)

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)
    draft = press(client, text=VAGUE_TEXT)
    assert draft["status"] == "draft"
    assert draft["report"]["css_seconds_per_100m"] == pytest.approx(85.0)

    # A CSS the gate still finds plausible, so only the price would move.
    tampered = {**draft["report"], "css_seconds_per_100m": 100.0}
    r = client.post(f"/api/sessions/{SESSION}/swim-report/confirm",
                    json={"report": tampered, "answers": {"1": "WORK 12x25m @0:18"}})
    assert r.status_code == 200, r.text
    assert r.json()["report"]["css_seconds_per_100m"] == pytest.approx(85.0)
    honest = client.post(f"/api/sessions/{SESSION}/swim-report/confirm",
                         json={"report": draft["report"], "answers": {"1": "WORK 12x25m @0:18"}})
    assert honest.status_code == 200, honest.text
    assert r.json()["activity"]["load_score"] == pytest.approx(honest.json()["activity"]["load_score"])


def test_dismissing_a_draft_hides_it_on_reload(client, swim_athlete, monkeypatch):
    contested = _canned_report().model_copy(update={
        "flags": [ParseFlag(
            code="UNIT_AMBIGUOUS", set_order=2, severity="ask",
            message="two readings", options=["WORK 8x100m st1:40", "WORK 4x2x100m st1:40"],
        )],
    })

    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        return contested.model_copy(update={"text": text})

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)

    assert press(client)["status"] == "draft"
    assert client.delete(f"/api/sessions/{SESSION}/swim-report/job").json()["job"]["status"] == "draft"
    assert _job(client) is None
    assert _activities(client) == []


def test_a_new_press_supersedes_the_old_read_back(client, swim_athlete, monkeypatch):
    """Try again after a failure: the latest job is what the composer shows."""
    _raising_parse(monkeypatch, lambda: SwimParseError("no"))
    assert press(client)["status"] == "failed"

    async def _fake(text, *, subject, css_seconds_per_100m=None, progress=None, **kw):
        return _canned_report().model_copy(update={"text": text})

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)
    job = press(client, text=SWIM_TEXT + "\nreworded")
    assert job["status"] == "written"
    assert _job(client)["id"] == job["id"]


def test_the_jobs_table_is_athlete_scoped_with_forced_rls():
    with get_engine().connect() as c:
        row = c.execute(
            sa_text("select relrowsecurity, relforcerowsecurity from pg_class where relname='swim_parse_jobs'")
        ).one()
        assert row.relrowsecurity is True
        assert row.relforcerowsecurity is True


def test_a_finished_pumps_reap_leaves_the_next_pump_for_its_job_tracked():
    """A pump's done-callback runs a loop step after the pump ends, and a pump for the same job can be
    spawned in between (``is_running`` is already False): the callback popped the job id and untracked
    the new pump. It lets go of its own task only."""

    async def _scenario() -> None:
        registry = swim_jobs.SwimJobRegistry()
        gates = [asyncio.Event(), asyncio.Event()]

        async def _pump(_athlete_id, _job_id) -> None:
            await gates.pop(0).wait()

        registry._pump = _pump
        registry.spawn(None, "spj_000000000001")
        first_gate, second_gate = gates
        first_gate.set()
        # The first pump ends in the next loop step; this spawn runs in that same step, before the
        # first pump's done-callback.
        asyncio.get_running_loop().call_soon(registry.spawn, None, "spj_000000000001")
        for _ in range(5):
            await asyncio.sleep(0)
        assert registry.is_running("spj_000000000001")
        second_gate.set()
        await asyncio.sleep(0)

    asyncio.run(_scenario())


def test_a_cancel_of_a_job_this_process_runs_no_pump_for_keeps_no_mark(client, swim_athlete):
    """The Cancel marks a job settled here so this process's pump does not hand it back; with no pump
    here (one on another machine, or none yet), nothing ever cleared the mark."""
    with use_athlete(swim_athlete), open_session() as s:
        job = swim_jobs.create_job(s, session_id=SESSION, text=SWIM_TEXT, css_seconds_per_100m=None)
    view = client.portal.call(partial(swim_jobs.JOBS.cancel, athlete_id=swim_athlete, session_id=SESSION))
    assert (view["id"], view["status"]) == (job.id, "cancelled")
    assert job.id not in swim_jobs.JOBS._settled_locally


def test_job_view_is_one_shape_in_every_state():
    """The client has one renderer; every state must fill the same keys."""
    from traen.db.interactions_models import SwimParseJob

    job = SwimParseJob(
        id="spj_abc", session_id=SESSION, text="x", status="queued", attempts=0,
        progress_done=0, progress_total=0, created_at=dt.datetime(2026, 9, 10, 8, 0, 0),
    )
    view = swim_jobs.job_view(job)
    settled = swim_jobs.settled_view(SESSION, {"report": {"text": "x"}, "gate": {"clean": True}})
    assert set(view) == set(settled)
    assert view["created_at"] == "2026-09-10T08:00:00Z"
    assert settled["status"] == "written" and settled["id"] is None


@pytest.mark.parametrize("status", ["draft", "failed"])
def test_dismiss_is_refused_for_an_active_job_and_idempotent_after(client, swim_athlete, status):
    with use_athlete(swim_athlete), open_session() as s:
        job = swim_jobs.create_job(s, session_id=SESSION, text="x", css_seconds_per_100m=None)
        assert swim_jobs.dismiss_settled(s, SESSION) is None, "a queued job is withdrawn, not dismissed"
        assert swim_jobs.claim(s, job.id).token == 1
        assert swim_jobs.finish(s, job.id, 1, status=status, error="e" if status == "failed" else None)
        assert swim_jobs.dismiss_settled(s, SESSION) is not None
        assert swim_jobs.dismiss_settled(s, SESSION) is None


def test_a_failed_adoption_at_boot_is_logged_by_its_type_alone(monkeypatch):
    """The boot adopts the jobs the last process handed back; a failure there never blocks the
    boot (the sweeper retries), and it is logged, by its type: its text can quote a connection
    string. It once passed in silence."""
    from fastapi.testclient import TestClient
    from structlog.testing import capture_logs

    from traen.app.server import build_app

    async def broken():
        raise RuntimeError("could not connect to postgresql://traen:hunter2@db/traen")

    monkeypatch.setattr(swim_jobs.JOBS, "adopt_orphans", broken)
    with capture_logs() as logs, TestClient(build_app()):
        pass
    [boot] = [e for e in logs if e["event"] == "swim job adoption failed at boot; the sweeper retries"]
    assert boot == {"event": boot["event"], "log_level": "warning", "error_type": "RuntimeError"}
