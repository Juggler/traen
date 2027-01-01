"""The plan store's tools as the athlete's Claude calls them (P2 §8.1).

``plan_items`` hands each item out as YAML with its token; written back as it came, every kind is
``unchanged`` (no revision): the read and the write speak one form. ``plan_items`` reads by ids, by
kind or what is open, never by none of them. A refused write is logged by its code alone, never its
message, which may quote what the caller sent. A write returns a fresh brief token that lets the next
write through.
"""

from __future__ import annotations

import datetime as dt
import itertools
from contextlib import contextmanager

import pytest
import time_machine
import yaml
from structlog.testing import capture_logs

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_items.examples import MINIMAL, S1, STORED_GATE
from tests.traen.plan_items.measure_rows import seed_activity
from tests.traen.plan_items.seed import seed_gate
from tests.traen.plan_seed import seed_week
from traen.app.surface import use_tool_caller
from traen.app.tools import plan_store as tools
from traen.db.session import open_session
from traen.db.tenancy import athlete_context, provision_user, use_subject
from traen.enums import SportType
from traen.refusal import CodedRefused
from traen.schemas.plan_items import OPEN_STATUSES, STATUSES

CLOCK = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC)
_SEQ = itertools.count()


@pytest.fixture()
def subject() -> str:
    name = f"test|plan-item-tools-{next(_SEQ)}"
    provision_user(name)
    return name


@contextmanager
def as_caller(subject: str):
    with time_machine.travel(CLOCK, tick=False), use_subject(subject), use_tool_caller("mcp"):
        yield


def _put(subject: str, *items, token: str | None = None) -> dict:
    with as_caller(subject):
        token = token or tools.plan_brief()["brief_token"]
        return tools.put_plan_items(
            items=[{"item_yaml": c if isinstance(c, str) else yaml.safe_dump(c, sort_keys=False), "base_revision": b}
                   for c, b in items], brief=token, reason="made-up reason")


def _ridden_session(subject: str) -> str:
    """A session of this week, recorded the day before: the only kind an assessment may be of."""
    with as_caller(subject), athlete_context():
        seed_week(week_yaml("2026-W48", [
            endurance_session(sport="bike", day="tue", minutes=60, workout_type="threshold", sid=S1)]))
        with open_session() as session:
            seed_activity(session, day=dt.date(2026, 11, 24), minutes=60, key="ridden-1", sport=SportType.BIKE,
                          planned_session_id=S1)
            session.commit()
    return S1


def test_every_kind_read_and_written_back_as_it_came_is_unchanged(subject):
    first = _put(subject, (MINIMAL["phase"], "new"), ({**MINIMAL["fact"], "relayed": True}, "new"))
    phase, fact = (o["id"] for o in first["items"])
    hypothesis = _put(subject, (MINIMAL["hypothesis"], "new"))["items"][0]["id"]
    second = _put(
        subject,
        ({**MINIMAL["week"], "role": "off", "hours": {"min": 6, "max": 8.5}}, "new"),
        ({**MINIMAL["goal"], "measures": [{"measure": "hrv_7d"}, {"measure": "w_per_kg", "anchor": "ftp"}]}, "new"),
        ({**MINIMAL["rule"], "sports": "all", "review_on": "standing", "phase": phase}, "new"),
        ({**MINIMAL["episode"], "rests_on": fact, "onset": "two weeks ago, made up"}, "new"),
        ({**MINIMAL["review"], "deviations": [{"cause": "fatigue", "note": "made up"}]}, "new"),
        ({**MINIMAL["note"], "on": "2026-11-24"}, "new"),
        ({**MINIMAL["ask"], "hypotheses": [hypothesis], "due_on": "2026-11-30"}, "new"),
        ({**MINIMAL["assessment"], "session": _ridden_session(subject), "next_note": "made up"}, "new"),
        ({**MINIMAL["schedule"], "minutes": "usual", "note": "made up"}, "new"),
        ({**MINIMAL["profile"], "note": "made up"}, "new"),
    )
    ids = [phase, fact, hypothesis] + [o["id"] for o in second["items"]]
    with as_caller(subject):
        read = tools.plan_items(ids=ids)["items"]
    assert {item["kind"] for item in read} == set(MINIMAL)
    again = _put(subject, *[(item["item_yaml"], item["base_revision"]) for item in read])
    assert [o["status"] for o in again["items"]] == ["unchanged"] * len(MINIMAL)
    assert again["write_id"] is None


def test_a_stored_gate_reads_whole_by_its_id_and_is_never_written_again(subject):
    """The gate kind is retired (WORKLOG D260): a stored gate is history, read as stored by its id;
    sent back, the write refuses it and names where its text goes now."""
    gate = "i_storedgate01"
    with as_caller(subject), athlete_context(), open_session() as session:
        seed_gate(session, gate, STORED_GATE)
    with as_caller(subject):
        (read,) = tools.plan_items(ids=[gate])["items"]
    assert read["kind"] == "gate" and "title: Long run ready" in read["item_yaml"]
    with pytest.raises(CodedRefused) as caught:
        _put(subject, (read["item_yaml"], read["base_revision"]))
    assert caught.value.code == "FORMAT" and "phase's method" in str(caught.value)


def test_plan_items_reads_by_ids_or_by_kind_and_leaves_out_ids_it_does_not_know(subject):
    _put(subject, (MINIMAL["note"], "new"), ({**MINIMAL["note"], "title": "Closed", "status": "closed"}, "new"))
    with as_caller(subject):
        with pytest.raises(CodedRefused) as caught:
            tools.plan_items()
        assert caught.value.code == "FORMAT"
        assert len(tools.plan_items(kind="note")["items"]) == 2
        (closed,) = tools.plan_items(kind="note", status="closed")["items"]
        assert "status: closed" in closed["item_yaml"]
        out = tools.plan_items(ids=[closed["id"], "i_zzzzzzzzzzzz"])
    assert [i["id"] for i in out["items"]] == [closed["id"]] and set(out) == {"items"}


def test_open_reads_what_is_open_of_every_kind_in_one_call_and_pages_on(subject, monkeypatch):
    """``open`` reads the brief's open items (the row's ``is_open``) of every kind in one call, both of
    an episode's open statuses included, or one kind's with ``kind``; a closed item and a retired
    kind's stored row stay out; a page ends with ``next``, and ``after`` reads on (WORKLOG D277)."""
    fact = _put(subject, (MINIMAL["fact"], "new"))["items"][0]["id"]
    out = _put(
        subject,
        (MINIMAL["note"], "new"),
        ({**MINIMAL["note"], "title": "Closed", "status": "closed"}, "new"),
        (MINIMAL["hypothesis"], "new"),
        ({**MINIMAL["episode"], "rests_on": fact}, "new"),
        ({**MINIMAL["episode"], "rests_on": fact, "site": "right shin", "status": "monitoring"}, "new"),
        (MINIMAL["ask"], "new"),
        ({**MINIMAL["ask"], "question": "made-up answered?", "status": "answered", "answer": "made up"}, "new"),
    )
    note, _, hypothesis, active, monitoring, ask, _ = (o["id"] for o in out["items"])
    with as_caller(subject), athlete_context(), open_session() as session:
        seed_gate(session, "i_storedgate01", STORED_GATE)
    with as_caller(subject):
        whole = tools.plan_items(open=True)
        episodes = tools.plan_items(kind="episode", open=True)["items"]
        monkeypatch.setattr(tools, "PAGE_ITEMS", 2)
        pages, after = [], None
        while True:
            page = tools.plan_items(open=True, after=after)
            pages.append([item["id"] for item in page["items"]])
            if (after := page.get("next")) is None:
                break
    found = [item["id"] for item in whole["items"]]
    assert sorted(found) == sorted([fact, note, hypothesis, active, monitoring, ask]) and "next" not in whole
    assert sorted(item["id"] for item in episodes) == sorted([active, monitoring])
    assert pages == [found[0:2], found[2:4], found[4:6]]


def test_open_names_every_open_status_and_one_list_serves_every_kind():
    """The parameter lists the open statuses once for all kinds, which holds only while no kind has a
    closed status that another kind holds open."""
    said = tools.OPEN_STATUSES_SAID.split(", ")
    assert sorted(said) == sorted(set().union(*OPEN_STATUSES.values()))
    assert [(kind, status) for kind, statuses in STATUSES.items() for status in statuses
            if (status in said) != (status in OPEN_STATUSES[kind])] == []


def test_a_refusal_is_logged_by_its_code_never_its_message(subject):
    secret_text = "made-up words that must not reach a log"
    with capture_logs() as logs, pytest.raises(CodedRefused) as caught:
        _put(subject, ({**MINIMAL["goal"], "title": secret_text, "measures": [{"measure": "acwr"}]}, "new"))
    assert caught.value.code == "MEASURE_NOT_ON_LIST"
    refusals = [entry for entry in logs if entry.get("event") == "plan_tool_refused"]
    assert refusals == [{"event": "plan_tool_refused", "tool": "put_plan_items", "code": "MEASURE_NOT_ON_LIST",
                         "log_level": "info"}]
    with capture_logs() as logs, pytest.raises(CodedRefused):
        _put(subject, (MINIMAL["note"], "new"), token="not-a-token")
    assert all("not-a-token" not in repr(entry) for entry in logs)


def test_a_write_returns_a_fresh_token_that_lets_the_next_write_through(subject):
    out = _put(subject, (MINIMAL["note"], "new"))
    follow = _put(subject, ({**MINIMAL["note"], "title": "Next"}, "new"), token=out["brief_token"])
    assert follow["items"][0]["status"] == "created"
    with pytest.raises(CodedRefused) as caught:
        _put(subject, ({**MINIMAL["note"], "title": "Third"}, "new"), token=out["brief_token"])
    assert caught.value.code == "STALE_BRIEF"


def test_a_write_with_no_calling_surface_is_refused_before_anything():
    from traen.app.surface import NoSurfaceError

    with pytest.raises(NoSurfaceError):
        tools.put_plan_items(items=[], brief="x", reason="made-up reason")


def test_another_athletes_items_revisions_calls_and_check_ins_stay_out_of_the_brief_and_the_read(subject):
    from sqlalchemy import func

    from traen.db.session import get_engine, session_scope
    from traen.db.tool_call_models import ToolCall
    from traen.interactions.store import create_check_in

    other = f"test|plan-item-tools-other-{next(_SEQ)}"
    provision_user(other)

    def call_recorded(who: str) -> None:
        with use_subject(who), athlete_context(), session_scope(get_engine()) as s:
            s.add(ToolCall(tool="plan_brief", called_at=func.clock_timestamp(), duration_ms=5, outcome="ok",
                           caller="mcp"))

    mine = _put(subject, (MINIMAL["note"], "new"))["items"][0]["id"]
    call_recorded(subject)
    call_recorded(other)
    theirs = [o["id"] for o in _put(other, ({**MINIMAL["note"], "title": "Theirs"}, "new"),
                                     ({**MINIMAL["ask"], "question": "their made-up question?"}, "new"))["items"]]
    with use_subject(other), athlete_context(), session_scope(get_engine()) as s:
        question, _ = create_check_in(s, prompt="their made-up check-in?", kind="bool", active_from="2026-11-20",
                                      active_to="2026-11-30", why=None, source="mcp", today=CLOCK.date())
    with as_caller(subject):
        brief = tools.plan_brief()["brief"]
        notes = tools.plan_items(kind="note")["items"]
        opened = tools.plan_items(open=True)["items"]
        by_id = tools.plan_items(ids=theirs)["items"]
    assert mine in brief and "plan writes since: 0" in brief
    for absent in [*theirs, question.id, "their made-up", "Theirs"]:
        assert absent not in brief, absent
    assert [n["id"] for n in notes] == [n["id"] for n in opened] == [mine] and by_id == []
    with as_caller(other):
        assert "plan writes since: 1" in tools.plan_brief()["brief"]
