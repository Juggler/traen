"""The session write compares the brief's stamp under the athlete's item lock (package 4, fix round 1).

Code 6: an item write landing between the gate and the session write was not seen, so a session was
written on a stale brief and no drift line showed it. The stamp is now compared in the session
write's own transaction, the lock taken first: the item lock, then the week rows. Invented text only.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager

import pytest
from sqlalchemy import select

from tests.traen.app.plan_tool_calls import (
    OTHER,
    SUBJECT,
    brief,
    call,
    new_note,
    provision_two,
    recorded,
    session_item,
    state,
)
from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import seed_item
from traen.coach.items import write as item_write
from traen.coach.write import put as session_write
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.session import get_engine, open_session, session_scope
from traen.db.tenancy import provision_user


@pytest.fixture(autouse=True)
def _athletes():
    provision_two()


def _args(token: str) -> dict:
    return {"items": [session_item()], "brief": token, "reason": "made up"}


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


def _no_sessions() -> bool:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        return s.execute(select(PlanSession.id)).first() is None


def test_an_item_write_after_the_gate_refuses_the_session_write(monkeypatch):
    token, real = brief(), session_write.write_txn

    @contextmanager
    def after_an_item_write(*args, **kwargs):
        new_note("Landed after the gate")
        with real(*args, **kwargs) as session:
            yield session

    monkeypatch.setattr(session_write, "write_txn", after_an_item_write)
    result = call("put_sessions", _args(token))
    assert result.is_error and result.output.startswith("ERROR: STALE_BRIEF: ")
    assert result.output.endswith("Nothing was written.")
    assert _no_sessions()
    assert recorded("put_sessions")[-1].outcome == "refused_stale_brief"


def test_the_session_write_waits_for_an_item_write_in_flight_and_then_refuses():
    token = brief()
    athlete = provision_user(SUBJECT)
    with use_athlete(athlete), session_scope(get_engine()) as holder:
        item_write.lock_items(holder)
        seed_item(holder, "i_inflight0001", MINIMAL["note"])  # uncommitted until the block ends
        thread, done, out = _in_thread(lambda: call("put_sessions", _args(token)))
        waited = not done.wait(2)
    thread.join(30)
    assert waited, "the session write did not wait for the athlete's item lock"
    assert out[0].is_error and out[0].output.startswith("ERROR: STALE_BRIEF: ")
    assert _no_sessions()


def test_an_item_write_waits_until_the_session_write_commits(monkeypatch):
    token, real = brief(), session_write.lock_weeks
    started: list = []

    def while_the_weeks_are_locked(*args, **kwargs):
        real(*args, **kwargs)
        if not started:
            thread, done, out = _in_thread(lambda: new_note("Waits for the session"))
            started.append((thread, not done.wait(2), out))

    monkeypatch.setattr(session_write, "lock_weeks", while_the_weeks_are_locked)
    result = call("put_sessions", _args(token))
    assert not result.is_error, result.output
    thread, waited, out = started[0]
    thread.join(30)
    assert waited, "an item write ran between the stamp's comparison and the session write's commit"
    assert not isinstance(out[0], BaseException), out[0]


def test_another_athletes_item_lock_holds_no_session_write():
    token = brief()
    before = state(OTHER)
    with use_athlete(provision_user(OTHER)), session_scope(get_engine()) as holder:
        item_write.lock_items(holder)
        thread, done, out = _in_thread(lambda: call("put_sessions", _args(token)))
        assert done.wait(30), "the lock is the athlete's own"
    thread.join(30)
    assert not out[0].is_error, out[0].output
    assert state(OTHER) == before


@pytest.mark.parametrize("raised, conflict", [
    ("unique_violation", True),  # two writers created the same row: write again
    ("foreign_key_violation", False),  # the write's own fault: no retry mends it
    ("not_null_violation", False),
    ("check_violation", False),
])
def test_only_a_unique_violation_reads_as_a_write_race(raised, conflict):
    """``write_txn`` reads an integrity error as a conflict, in the words its caller gives, only for
    the race it names, a unique key lost at commit; any other one surfaces as itself."""
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from traen.coach.write import PlanWriteConflict

    expected = PlanWriteConflict if conflict else IntegrityError
    with use_athlete(provision_user(SUBJECT)), pytest.raises(expected) as caught:
        with session_write.write_txn(get_engine(), conflict="CONFLICT: another writer landed first") as s:
            s.execute(text(f"DO $$ BEGIN RAISE {raised}; END $$"))
    if conflict:
        assert str(caught.value) == "CONFLICT: another writer landed first"
