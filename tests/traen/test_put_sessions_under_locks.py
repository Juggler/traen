"""What a session write does inside its write transaction (``traen.coach.write``): it reads on that
transaction's one connection, and it judges again under the week locks every id-less create it
judged outside them.

The executed read the past/done guard makes under the locks, and the week plan it loads, run in the
write's own session: a second pool connection inside it is a second transaction that sees neither
the locks' snapshot nor the write's own changes, and holds a pool slot while the first one waits.
An id-less create the first pass found to be a live session (``existing``) is that session only if
it still is when the write lands: one edited or moved meanwhile is judged as a fresh call would
judge it. Each concurrent edit lands through another connection from ``check_brief``, which runs as
the transaction's first statement, before the week locks. Invented plan only.
"""

from __future__ import annotations

import datetime as dt
from contextlib import contextmanager

import pytest
import time_machine
from sqlalchemy import event, update

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import seed_week
from traen.analytics.executed_sessions import executed_session_ids_in
from traen.analytics.zones_view import anchor_reader
from traen.app import tools
from traen.coach.write import PastOrDoneRefused, PlanWriteError, put_sessions, revert, undo_write
from traen.coach.write.txn import write_txn
from traen.db.coach_models import PlanSession
from traen.db.session import get_engine, open_session
from traen.db.tenancy import athlete_context, provision_user, use_subject
from traen.schemas.plan_sessions import SessionPut, SessionRemoval
from traen.timezone import athlete_zone

SUBJECT = "github|under-locks"
UTC = dt.timezone.utc
#: Wednesday 2026-09-23 (2026-W39) at midday; Monday 2026-09-21 is past, 2026-W40 is next week.
WEDNESDAY = dt.datetime(2026, 9, 23, 12, 0, tzinfo=UTC)
WEEK, NEXT_WEEK = "2026-W39", "2026-W40"
MON, FRI, NEXT_TUE, NEXT_THU = "s_ulock00001", "s_ulock00002", "s_ulock00003", "s_ulock00004"


def _run(sid: str, day: str, minutes: float = 45) -> str:
    return endurance_session(sport="run", day=day, minutes=minutes, workout_type="easy", sid=sid, title="Easy run")


@pytest.fixture(autouse=True)
def _plan():
    provision_user(SUBJECT)
    with time_machine.travel(dt.datetime(2026, 9, 21, 6, 0, tzinfo=UTC), tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, [_run(MON, "mon"), _run(FRI, "fri")]))
        seed_week(week_yaml(NEXT_WEEK, [_run(NEXT_TUE, "tue"), _run(NEXT_THU, "thu")]))


@contextmanager
def _scope():
    """The athlete's scope at Wednesday noon, its calendar zone not read yet (as a request starts)."""
    with time_machine.travel(WEDNESDAY, tick=False), use_subject(SUBJECT), athlete_context():
        yield get_engine()


def _token(sid: str) -> str:
    with time_machine.travel(WEDNESDAY, tick=False), use_subject(SUBJECT):
        return tools.plan_session(sid)["base_revision"]


def _put(engine, items=(), removals=(), *, check_brief=None):
    return put_sessions(engine, list(items), list(removals), author="test", reason="edit", check_brief=check_brief,
                        read_anchors=anchor_reader(engine), read_executed=executed_session_ids_in)


def _idless(day: str, iso_date: str) -> SessionPut:
    """A copy of a seeded run on ``iso_date`` with no id: an id-less create of the same content."""
    text = _run("s_ulock00099", day).replace("  - id: s_ulock00099\n    ", "  - ", 1).replace(day, iso_date, 1)
    assert "s_ulock00099" not in text and iso_date in text
    return SessionPut(session_yaml=text, base_revision="new")


@contextmanager
def _peak_connections(engine):
    """The most pool connections of ``engine`` held at once inside the block, as a one-item list."""
    held, peak = [0], [0]

    def out(*_args):
        held[0] += 1
        peak[0] = max(peak[0], held[0])

    def back(*_args):
        held[0] -= 1

    event.listen(engine, "checkout", out)
    event.listen(engine, "checkin", back)
    try:
        yield peak
    finally:
        event.remove(engine, "checkout", out)
        event.remove(engine, "checkin", back)


# ── one transaction, one connection ──────────────────────────────────────────


def test_a_session_write_holds_one_pool_connection_at_a_time():
    """``put_sessions`` changing, creating and removing future sessions, then its undo and a revert:
    every read under the week locks (the past/done guard's executed read and the week plan it loads)
    runs on the write transaction's own connection."""
    tue, thu = _token(NEXT_TUE), _token(NEXT_THU)
    with _scope() as engine, _peak_connections(engine) as peak:
        done = _put(engine, [SessionPut(session_yaml=_run(NEXT_TUE, "2026-09-29", 50), base_revision=tue),
                             _idless("fri", "2026-10-02")],
                    [SessionRemoval(session_id=NEXT_THU, base_revision=thu)])
        assert done.changed
        undo_write(engine, done.write_id, author="test", reason="undo", read_anchors=anchor_reader(engine),
                   read_executed=executed_session_ids_in)
        revert(engine, NEXT_TUE, to_revision=2, author="test", reason="again", read_anchors=anchor_reader(engine),
               read_executed=executed_session_ids_in)
    assert peak[0] == 1


def test_the_athletes_zone_is_resolved_before_a_write_transaction_checks_out_its_connection():
    """``use_athlete`` installs the athlete's calendar zone lazily, read through a session of its own on
    first use (``traen.db.context``): a write transaction resolves it before it opens, so no day key
    computed inside it opens a second connection."""
    with _scope() as engine, _peak_connections(engine) as peak:
        with write_txn(engine, conflict="unused") as s:
            s.execute(update(PlanSession).where(PlanSession.id == "s_none000000").values(title="x"))
            athlete_zone()
    assert peak[0] == 1


# ── an id-less create judged again under the locks ───────────────────────────


def _meanwhile(**values):
    """A ``check_brief`` that commits ``values`` onto a stored session (``sid``, the next-Tuesday run by
    default) through another connection, as another writer would between the first pass and the week
    locks."""
    sid = values.pop("sid", NEXT_TUE)

    def land(_s):
        with open_session() as other:
            other.execute(update(PlanSession).where(PlanSession.id == sid)
                          .values(revision=PlanSession.revision + 1, **values))
    return land


def test_an_idless_copy_of_a_live_session_is_that_session():
    with _scope() as engine:
        (outcome,) = _put(engine, [_idless("tue", "2026-09-29")]).sessions
    assert (outcome.session_id, outcome.status, outcome.base_revision) == (NEXT_TUE, "existing", _token(NEXT_TUE))


def test_an_idless_copy_of_a_session_edited_meanwhile_is_refused_as_a_duplicate():
    with _scope() as engine, pytest.raises(PlanWriteError, match=rf"live session {NEXT_TUE} already holds that "
                                           "date, sport and title with other content"):
        _put(engine, [_idless("tue", "2026-09-29")], check_brief=_meanwhile(purpose="made-up other purpose"))


def test_an_idless_copy_of_a_session_moved_meanwhile_is_created():
    with _scope() as engine:
        (outcome,) = _put(engine, [_idless("tue", "2026-09-29")], check_brief=_meanwhile(day="wed")).sessions
    assert outcome.status == "created" and outcome.session_id != NEXT_TUE
    assert outcome.date == dt.date(2026, 9, 29)


def test_an_idless_copy_that_becomes_a_create_on_a_past_day_under_the_locks_is_refused():
    with _scope() as engine, pytest.raises(PastOrDoneRefused, match=r"it touches 2026-09-21, a day before today"):
        _put(engine, [_idless("mon", "2026-09-21")], check_brief=_meanwhile(sid=MON, day="tue"))
