"""Package 4's release blockers (fix round 3: the re-read's three must-fixes and code 8's rest).

A number that is not finite is refused once a session is validated and derived, with the JSON
serializer behind it; no string that cannot be stored passes the tool boundary; the wait for a plan
write's lock ends in a named retry. Invented text only.
"""

from __future__ import annotations

import copy
import datetime as dt
import threading

import pytest
import yaml
from sqlalchemy import bindparam, event, func, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import StatementError

from tests.traen.app.plan_tool_calls import (
    MARKER,
    NOTE,
    SUBJECT,
    brief,
    item,
    new_note,
    ok,
    provision_two,
    put_session,
    recorded,
    refused,
    session_item,
    state,
)
from tests.traen.plan_brief_token import current_brief
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.coach.items import undo as item_undo
from traen.coach.items import write as item_write
from traen.coach.write import restore as session_restore
from traen.coach.write import undo as session_undo
from traen.db import scoped
from traen.db import session as db_session
from traen.db.coach_models import PlanRevision
from traen.db.context import use_athlete
from traen.db.scoped import lock_week
from traen.db.session import get_engine, open_session, session_scope
from traen.db.tenancy import provision_user, use_subject
from traen.refusal import CodedRefused


@pytest.fixture(autouse=True)
def _athletes():
    provision_two()


@pytest.fixture
def sent():
    """The statements this process sends with the marker in a parameter."""
    engine, seen = get_engine(), []

    def saw(_conn, _cursor, statement, parameters, _context, _many):
        if MARKER in repr(parameters):
            seen.append(statement.split("(")[0])

    event.listen(engine, "before_cursor_execute", saw)
    yield seen
    event.remove(engine, "before_cursor_execute", saw)


# ── 1. a number that is not finite ───────────────────────────────────────────


def _run(*minutes) -> str:
    content = yaml.safe_load(session_item()["session_yaml"])
    content["purpose"] = MARKER
    steps = content["prescription"]["session_structure"]
    step = steps[0]
    steps[:] = []
    for value in minutes:
        new = copy.deepcopy(step)
        new["prescription"]["time_minutes"] = value
        steps.append(new)
    return yaml.safe_dump(content, sort_keys=False)


def _other(minutes) -> str:
    content = yaml.safe_load(session_item()["session_yaml"])
    content |= {"sport": "other", "purpose": MARKER, "prescription": {
        "description": "made up", "duration_minutes": minutes, "effort": "easy", "activity_type": "yoga"}}
    return yaml.safe_dump(content, sort_keys=False)


NOT_FINITE = {
    "nan-as-text": lambda: _run("nan"),
    "inf-as-text": lambda: _run("inf"),
    "overflow-as-text": lambda: _run("1e400"),
    "overflow-when-derived": lambda: _run(1e308, 1e308),
    "other-nan": lambda: _other("nan"),
}


@pytest.mark.parametrize("build", NOT_FINITE.values(), ids=NOT_FINITE.keys())
def test_a_number_that_is_not_finite_is_refused_before_any_sql(sent, build):
    token, before = current_brief(SUBJECT), state()
    said = refused("put_sessions", {"items": [{"session_yaml": build(), "base_revision": "new"}],
                                    "brief": token, "reason": "made up"})
    assert "must be finite" in said and MARKER not in said
    assert sent == [] and state() == before
    assert recorded("put_sessions")[-1].outcome == "refused"


@pytest.mark.parametrize("build", NOT_FINITE.values(), ids=NOT_FINITE.keys())
def test_a_draft_with_such_a_number_is_refused(build):
    assert "must be finite" in refused("plan_audit", {"draft": {"items": [build()]}})


@pytest.mark.parametrize("form", ["revert", "undo"])
def test_a_restore_of_such_a_number_is_refused(form):
    created = ok("put_sessions", {"items": [session_item()], "brief": brief(), "reason": "made up"})
    sid = created["sessions"][0]["session_id"]
    read = ok("plan_session", {"session_id": sid})
    edited = {**read, "session_yaml": read["session_yaml"].replace("title: Easy run", "title: Edited run")}
    written = ok("put_sessions", {"items": [edited], "brief": brief(), "reason": "made up"})
    where = (PlanRevision.entity_kind == "session", PlanRevision.entity_id == sid, PlanRevision.revision == 1)
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        content = copy.deepcopy(s.execute(select(PlanRevision.content).where(*where)).scalar_one())
        content["prescription"]["session_structure"][0]["prescription"]["time_minutes"] = "nan"
        s.execute(update(PlanRevision).where(*where).values(content=content))
        s.commit()
    before = state()
    args = ({"session_id": sid, "to_revision": 1} if form == "revert" else {"write_id": written["write_id"]})
    assert "must be finite" in refused("plan_revert", {**args, "reason": "made up"})
    assert state() == before


@pytest.mark.parametrize("build", ["create_read_only_engine", "get_engine", "get_side_engine"])
def test_no_engine_sends_json_that_is_not_json(build):
    """The backstop: Postgres refuses it by quoting the text beside it into its log, so the driver's
    serializer refuses it first, on this side (before, the server's ``DataError``)."""
    engine = getattr(db_session, build)()
    try:
        with pytest.raises((StatementError, ValueError), match="not JSON compliant"), engine.connect() as connection:
            connection.execute(select(bindparam("value", {"words": MARKER, "n": float("nan")}, type_=JSONB)))
    finally:
        if build == "create_read_only_engine":  # its own engine: left open, the GC closes it in a later test
            engine.dispose()


# ── 2. every string at the tool boundary ─────────────────────────────────────

BAD = {"nul": MARKER + chr(0), "surrogate": MARKER + chr(0xD800)}


@pytest.mark.parametrize("bad", BAD.values(), ids=BAD.keys())
# One read and one gated write: the refusal is the shared handler's, before any tool's own validation
# (``traen.app.mcp.toolspec._make_handler``), so every published tool meets it alike.
@pytest.mark.parametrize("tool", ["plan_brief", "put_sessions"])
def test_a_tool_refuses_a_string_that_cannot_be_stored(sent, tool, bad):
    said = refused(tool, {"any": [{"nested": bad}]})
    assert said.startswith("ERROR: FORMAT: ") and "cannot be stored" in said
    assert MARKER not in said and sent == []
    assert recorded(tool)[-1].outcome == "refused"


@pytest.mark.parametrize("bad", BAD.values(), ids=BAD.keys())
@pytest.mark.parametrize("where", ["title", "notes", "set", "key"])
def test_a_logged_activity_stores_no_such_string(sent, where, bad):
    one = {"block_index": 0, "item_index": 0, "set_index": 1, "title": "Back squat", "status": "done",
           "mode": "reps", "load_unit": "kg", "load_semantics": "external", "side": "bilateral",
           "actual_reps": 8, "actual_load": 60.0}
    args = {"sport": "strength", "title": "Gym", "date": "2026-09-01", "duration_minutes": 45}
    if where in ("title", "notes"):
        args[where] = bad
    else:
        args["strength_sets"] = [{**one, "title": bad} if where == "set" else {**one, bad: "made up"}]
    said = refused("log_activity", args)
    assert "cannot be stored" in said and MARKER not in said and sent == []


# ── 3. the lock's wait ───────────────────────────────────────────────────────


def test_the_item_lock_sets_a_bounded_wait_for_its_transaction_only():
    setting = select(func.current_setting("lock_timeout"))
    with use_athlete(provision_user(SUBJECT)), session_scope(get_engine()) as s:
        before = s.execute(setting).scalar_one()
        item_write.lock_items(s)
        assert s.execute(setting).scalar_one() == "10s"
        s.commit()
        assert s.execute(setting).scalar_one() == before


def _no_lock(sqlstate: str):
    """``lock_items`` as it fails when its wait runs out: raised by Postgres itself, with no timer,
    which the time-travel canary's clock would never fire."""
    def fail(session):
        session.execute(text(f"DO $$ BEGIN RAISE EXCEPTION USING ERRCODE = '{sqlstate}'; END $$"))

    return fail


def _plan_write(form: str) -> tuple[str, dict]:
    note, _token, write = new_note()
    if form == "put_sessions":
        return form, {"items": [session_item()], "brief": brief(), "reason": "made up"}
    if form == "put_plan_items":
        return form, {"items": [item({**NOTE, "title": "Another"})], "brief": brief(), "reason": "made up"}
    args = {"item_id": note, "to_revision": 1} if form == "revert" else {"write_id": write}
    return "plan_revert", {**args, "reason": "made up"}


@pytest.mark.parametrize("form", ["put_sessions", "put_plan_items", "revert", "undo"])
def test_a_wait_that_runs_out_is_a_named_retry(monkeypatch, form):
    tool, args = _plan_write(form)
    monkeypatch.setattr(item_write, "lock_items", _no_lock("55P03"))
    monkeypatch.setattr(item_undo, "lock_items", _no_lock("55P03"))
    before = state()
    said = refused(tool, args)
    assert said.startswith("ERROR: BUSY: ") and "Send the same call again" in said
    assert said.endswith("Nothing was written.")
    assert state() == before
    assert (recorded(tool)[-1].outcome, recorded(tool)[-1].refusal_code) == ("refused", "BUSY")


def test_another_database_error_is_no_retry(monkeypatch):
    tool, args = _plan_write("put_plan_items")
    monkeypatch.setattr(item_write, "lock_items", _no_lock("22012"))
    assert refused(tool, args).startswith("ERROR: database error")


def _session_restore(form: str) -> tuple[dict, str]:
    """plan_revert's session forms over a session put_sessions just created: restoring its first
    revision, or undoing the write that created it. With the ISO week the session lands in."""
    created = put_session()
    session = created["sessions"][0]
    week = "{}-W{:02d}".format(*dt.date.fromisoformat(session["date"]).isocalendar()[:2])
    if form == "revert":
        return {"session_id": session["session_id"], "to_revision": 1, "reason": "made up"}, week
    return {"write_id": created["write_id"], "reason": "made up"}, week


@pytest.mark.parametrize("form", ["revert", "undo"])
def test_a_session_restore_whose_wait_runs_out_is_a_named_retry(monkeypatch, form):
    args, _week = _session_restore(form)
    for module in (session_restore, session_undo):
        monkeypatch.setattr(module, "lock_weeks", lambda s, *_args: _no_lock("55P03")(s))
    before = state()
    said = refused("plan_revert", args)
    assert said.startswith("ERROR: BUSY: ") and said.endswith("Nothing was written.")
    assert state() == before
    assert (recorded("plan_revert")[-1].outcome, recorded("plan_revert")[-1].refusal_code) == ("refused", "BUSY")


def _while_the_week_is_held(monkeypatch, week: str, args: dict, *, lock_timeout_s: float) -> None:
    """``plan_revert(**args)`` while a second connection holds ``week``'s row FOR UPDATE, with every plan
    write's lock wait shortened to ``lock_timeout_s``: raise what the call raised. The holder keeps the
    lock for 5 s, so a call that waits for it instead of its bound fails the test."""
    monkeypatch.setattr(scoped, "LOCK_WAIT", f"{round(lock_timeout_s * 1000)}ms")
    out: list = []

    def restore() -> None:
        try:
            with use_subject(SUBJECT), use_tool_caller("chat"):
                out.append(tools.plan_revert(**args))
        except BaseException as exc:  # noqa: BLE001 - handed to the test thread
            out.append(exc)

    with use_athlete(provision_user(SUBJECT)), session_scope(get_engine()) as holder:
        assert lock_week(holder, week) is not None
        thread = threading.Thread(target=restore)
        thread.start()
        thread.join(5)
        within_the_bound = not thread.is_alive()
    thread.join(30)
    assert within_the_bound, "the restore waited for the week's holder past its bound"
    if isinstance(out[0], BaseException):
        raise out[0]


@pytest.mark.parametrize("form", ["revert", "undo"])
def test_a_held_week_lock_makes_a_session_restore_busy_within_the_bound(monkeypatch, form):
    """The session forms of plan_revert wait for a week row no longer than the plan writes' bound
    (``db.scoped.LOCK_WAIT``): a second connection holds the session's week, and the restore answers
    BUSY once its wait runs out, while the holder still holds, with nothing written."""
    args, week = _session_restore(form)
    before = state()
    with pytest.raises(CodedRefused, match="^BUSY: another write of this athlete's is still running"):
        _while_the_week_is_held(monkeypatch, week, args, lock_timeout_s=0.3)
    assert state() == before


# ── code 8's rest ────────────────────────────────────────────────────────────

RAW = {
    "escape-past-unicode": '"' + chr(92) + 'U00110000"',
    "escape-past-c-int": '"' + chr(92) + 'UFFFFFFFF"',
    "huge-version": "%YAML 1." + "9" * 5_000 + "\n---\na: 1",
}


@pytest.mark.parametrize("value", RAW.values(), ids=RAW.keys())
def test_what_the_scanner_cannot_read_is_format(value):
    body = value if value.startswith("%") else f"kind: note\ntext: {value}\n"
    said = refused("put_plan_items", {"items": [{"item_yaml": body, "base_revision": "new"}],
                                      "brief": brief(), "reason": "made up"})
    assert said.startswith("ERROR: FORMAT: ") and said.endswith("Nothing was written.")
    said = refused("put_sessions", {"items": [{"session_yaml": body, "base_revision": "new"}],
                                    "brief": brief(), "reason": "made up"})
    assert "plan load error" in said
    assert recorded("put_sessions")[-1].outcome == "refused"
