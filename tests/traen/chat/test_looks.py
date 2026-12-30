"""The look between two weekly reviews (``traen.chat.looks``): when it is due, what the coach is told, what comes of it.

What happened is made up here (``happened``), but where a test says so: the rules that find it have their own
(``tests/traen/test_coach_events.py``)."""

from __future__ import annotations

import datetime as dt
import json
import uuid

import pytest
from sqlalchemy import select, update

from tests.traen.chat.fakes import compaction as compaction_reply
from tests.traen.chat.fakes import settle, status_error, text, tool_call
from tests.traen.chat.night import checked_review, epochs, rows, stamp, switch_on
from traen.chat import admin, looks, store
from traen.chat import runtime as runtime_module
from traen.chat.runtime import ChatRefused
from traen.chat.tools import CHAT_DEFINITIONS, CoachTools, ToolOutcome
from traen.coach import events
from traen.coach.events import EVENT_KINDS, Event
from traen.db.coach_chat_models import CoachEpoch, CoachLook, CoachMessage, CoachThread, CoachTurn
from traen.db.context import use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.interactions_models import AthleteInput, SessionComment
from traen.db.session import open_session
from traen.db.tool_call_models import ToolCall
from traen.timezone import athlete_zone

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio]
HOUR, MINUTE = dt.timedelta(hours=1), dt.timedelta(minutes=1)


def _next(weekday: int, hour: int, minute: int = 0) -> dt.datetime:
    """The first such moment on the athlete's clock at least a day from now, so that what the database stamps during
    the test lies well before it."""
    zone = athlete_zone()
    day = dt.datetime.now(zone).date() + dt.timedelta(days=2)
    day += dt.timedelta(days=(weekday - day.weekday()) % 7)
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=zone).astimezone(dt.UTC)


def _naive(at: dt.datetime) -> dt.datetime:
    return at.astimezone(dt.UTC).replace(tzinfo=None)


def _event(kind: str, ref: str, at: dt.datetime) -> Event:
    return Event(kind, ref, at.date(), _naive(at), f"Something about {ref}.")


@pytest.fixture
def happened(monkeypatch):
    """What happened, as the test lists it: only what is still open comes back, as from the real rules."""
    listed: list[Event] = []

    def found(_s, *, now, until, told, still_open):
        return sorted((e for e in listed if still_open(e.kind, e.ref, e.day, e.at)),
                      key=lambda e: EVENT_KINDS.index(e.kind))

    monkeypatch.setattr(events, "open_events", found)
    return listed


@pytest.fixture
def told(monkeypatch):
    """The pushes the runtime hands over: their producer's name and what it is given."""
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(runtime_module, "notify_later",
                        lambda _athlete, producer, _turn, **kwargs: sent.append((producer.__name__, kwargs)))
    return sent


@pytest.fixture
def wrote(monkeypatch):
    """The plan writes answer as the published tool does, without a plan; every other call is the real one."""
    real = CoachTools.call

    async def call(self, name, arguments):
        if name == "put_sessions":
            return ToolOutcome(text=json.dumps({"sessions": [{"id": "s_madeup001", "status": "changed"}]}))
        if name == "put_plan_items":
            return ToolOutcome(text=json.dumps({"items": [
                {"id": "i_judged000001", "kind": "assessment", "status": "created"}]}))
        return await real(self, name, arguments)

    monkeypatch.setattr(CoachTools, "call", call)


@pytest.fixture
async def looking(athlete, fake, make_runtime, clock):
    """An athlete who has written once, with looks on, on a Wednesday at 10:00: the runtime."""
    runtime = make_runtime()
    fake.add(text("Hello."))
    await runtime.send(athlete, "Hello coach")
    await settle(runtime)
    _switch(athlete, True)
    clock["now"] = _next(2, 10)
    return runtime


def _switch(athlete, on: bool) -> None:
    with use_athlete(athlete), open_session() as s:
        s.execute(update(CoachThread).values(between_reviews=on))


def _due(athlete, now: dt.datetime) -> list[str]:
    with use_athlete(athlete), open_session() as s:
        return [e.ref for e in looks.due_look(s, store.thread_of(s), now=now)]


def _looked(athlete) -> list[CoachLook]:
    with use_athlete(athlete), open_session() as s:
        return list(s.scalars(select(CoachLook).order_by(CoachLook.created_at)))


def _add(athlete, *stored) -> None:
    with use_athlete(athlete), open_session() as s:
        s.add_all(stored)


def _look(athlete, at: dt.datetime, *found: tuple[str, str], outcome: str = "no_change",
          status: str = "done") -> uuid.UUID:
    """An earlier look, stored by hand: the turn that answered it."""
    with use_athlete(athlete), open_session() as s:
        thread = store.locked_thread(s)
        turn = CoachTurn(thread_id=thread.id, athlete_seq=store.last_seq(s, thread) + 1, status=status,
                         created_at=_naive(at), finished_at=_naive(at + 5 * MINUTE))
        s.add(turn)
        s.flush()
        store.append(s, thread, role="user", kind="look", content=[{"type": "text", "text": "x"}], turn_id=turn.id)
        store.close_open_reply(s, thread, note=looks.FAILED_NOTE, turn_id=turn.id)
        s.add(CoachLook(turn_id=turn.id, created_at=_naive(at), outcome=outcome,
                        events=[{"kind": k, "ref": r, "day": "2026-10-14"} for k, r in found]))
        return turn.id


def _call(tool: str, caller: str, at: dt.datetime, outcome: str = "ok") -> ToolCall:
    return ToolCall(tool=tool, caller=caller, called_at=_naive(at), duration_ms=1, outcome=outcome)


# ── from what happened to an answer ───────────────────────────────────────────────────────────────────────────
async def test_a_comment_is_looked_at_once_answered_in_the_chat_and_pushes_nothing(
        athlete, fake, looking, clock, told):
    """The real rules, from the athlete's comment to the coach's answer: 45 minutes after it, once."""
    at = clock["now"]
    _add(athlete, SessionComment(id=81, session_id="s_madeup001", body="Legs were flat", source="athlete",
                                 created_at=_naive(at).isoformat() + "+00:00"),
         AthleteInput(kind="comment", ref="81", at=_naive(at)))
    clock["now"] = at + 40 * MINUTE
    await looking.sweep_once()
    assert _looked(athlete) == [], "they may still be writing"

    clock["now"] = at + 50 * MINUTE
    fake.add(tool_call("close_look", {"mattered": [], "asks_athlete": False}), text("Noted. The days stand."))
    await looking.sweep_once()
    await settle(looking)

    assert rows(athlete)[3:] == [("user", "look"), ("system", "clock"), ("assistant", "reply"), ("user", "results"),
                                 ("assistant", "reply")]
    sent = fake.requests[-2]["messages"][3]["content"][0]["text"]
    assert "1. I commented on session s_madeup001" in sent and "Legs were flat" not in sent
    [look] = _looked(athlete)
    assert (look.outcome, look.changes, look.asks, look.mattered) == ("no_change", 0, False, [])
    assert [(e["kind"], e["ref"]) for e in look.events] == [("comment", "81")]
    page = await looking.read(athlete)
    shown = page["messages"][-2]
    assert (shown["role"], shown["parts"], shown["about"], shown["quiet"]) == ("look", [], ["your comment"], False)

    asked = len(fake.requests)
    clock["now"] += 2 * HOUR
    await looking.sweep_once()
    assert len(fake.requests) == asked and told == []


async def test_a_look_that_changes_the_plan_says_what_was_stored_and_pushes_once(
        athlete, fake, looking, clock, happened, told, wrote):
    happened.append(_event("no_trace", "s_madeup001", clock["now"] - HOUR))
    fake.add(tool_call("put_plan_items", {}, call_id="toolu_1"), tool_call("put_sessions", {}, call_id="toolu_2"),
             tool_call("close_look", {"mattered": [1, 9], "asks_athlete": True}, call_id="toolu_3"), text("Moved it."))
    await looking.sweep_once()
    await settle(looking)

    answered = json.loads(fake.requests[-1]["messages"][-1]["content"][0]["content"])
    assert (answered["changed"], answered["recorded"]) == (["s_madeup001"], ["i_judged000001"])
    [look] = _looked(athlete)
    assert (look.outcome, look.changes, look.asks, look.mattered) == ("changed", 1, True, [1])
    assert told == [("notify_coach_look", {"changed": True, "asks": True})]

    clock["now"] += 10 * MINUTE
    await looking.sweep_once()
    assert len(told) == 1, "told of once"


@pytest.mark.parametrize(("asks", "outcome", "pushed"), [(True, "asked", 1), (False, "no_change", 0)])
async def test_only_a_question_or_a_change_is_told(athlete, fake, looking, clock, happened, told, wrote, asks, outcome,
                                                   pushed):
    """A judgement written down is a record, not a change of the plan."""
    happened.append(_event("short", "s_madeup001", clock["now"] - HOUR))
    fake.add(tool_call("put_plan_items", {}, call_id="toolu_1"),
             tool_call("close_look", {"mattered": [1], "asks_athlete": asks}, call_id="toolu_2"), text("It stands."))
    await looking.sweep_once()
    await settle(looking)
    [look] = _looked(athlete)
    assert (look.outcome, look.changes) == (outcome, 0)
    assert told == [("notify_coach_look", {"changed": False, "asks": True})] * pushed
    assert (await looking.read(athlete))["messages"][-2]["quiet"] is not asks


async def test_a_change_made_before_seven_is_told_after_it_unless_they_have_written(
        athlete, fake, looking, clock, happened, told, wrote):
    clock["now"] = _next(2, 6, 10)
    happened.append(_event("no_trace", "s_madeup001", clock["now"] - HOUR))
    fake.add(tool_call("put_sessions", {}), text("Moved it."))
    await looking.sweep_once()
    await settle(looking)
    assert _looked(athlete)[0].outcome == "changed" and told == []
    clock["now"] += HOUR
    await looking.sweep_once()
    assert told == [("notify_coach_look", {"changed": True, "asks": False})]


async def test_looks_that_waited_for_the_morning_are_told_of_as_one(athlete, looking, clock, told):
    """Neither the change nor the question is lost behind the other."""
    clock["now"] = _next(2, 7, 10)
    for hours, outcome, changes, asks in ((3, "changed", 1, False), (2, "asked", 0, True), (1, "no_change", 0, False)):
        _look(athlete, clock["now"] - hours * HOUR, ("comment", f"c{hours}"), outcome=outcome)
        with use_athlete(athlete), open_session() as s:
            s.execute(update(CoachLook).where(CoachLook.created_at == _naive(clock["now"] - hours * HOUR))
                      .values(changes=changes, asks=asks))
    await looking.sweep_once()
    assert told == [("notify_coach_look", {"changed": True, "asks": True})]
    assert all(one.told_at is not None for one in _looked(athlete) if one.changes or one.asks)


async def test_a_reverted_item_is_a_change(athlete, fake, looking, clock, happened, told, monkeypatch):
    """plan_revert of one item answers without its kind: never told as "no change"."""
    async def call(self, name, arguments, _real=CoachTools.call):
        if name == "plan_revert":
            return ToolOutcome(text=json.dumps({"item_id": "i_frame0000001", "to_revision": 2, "changed": True}))
        return await _real(self, name, arguments)

    monkeypatch.setattr(CoachTools, "call", call)
    happened.append(_event("comment", "81", clock["now"] - HOUR))
    fake.add(tool_call("plan_revert", {}), text("Put it back."))
    await looking.sweep_once()
    await settle(looking)
    [look] = _looked(athlete)
    assert (look.outcome, look.changes) == ("changed", 1)


async def test_a_screen_that_reconnects_learns_how_a_look_ended(athlete, fake, looking, clock, happened):
    """Its row is stored before it ends: a replay from any point in it sends the row again."""
    happened.append(_event("short", "s_madeup001", clock["now"] - HOUR))
    fake.add(text("The days stand."))
    await looking.sweep_once()
    await settle(looking)
    with use_athlete(athlete), open_session() as s:
        opened = s.scalars(select(CoachMessage.seq).where(CoachMessage.kind == "look")).one()
    replay = [event["message"] for name, event, _seq in await looking.replay(athlete, opened) if name == "message"]
    assert [(m["role"], m.get("quiet")) for m in replay] == [("look", True), ("coach", None)]


async def test_the_athlete_on_the_screen_needs_no_push(athlete, fake, looking, clock, happened, told, wrote):
    happened.append(_event("no_trace", "s_madeup001", clock["now"] - HOUR))
    looking.hub.subscribe(athlete)
    fake.add(tool_call("put_sessions", {}), text("Moved it."))
    await looking.sweep_once()
    await settle(looking)
    assert told == [] and _looked(athlete)[0].told_at is not None


async def test_a_look_that_fails_leaves_its_events_open_and_nothing_to_retry(
        athlete, fake, looking, clock, happened, told):
    """Two hours later it is tried again, at most twice a day; the screen shows no failed look, and the night can
    compact the conversation."""
    happened.append(_event("short", "s_madeup001", clock["now"] - HOUR))
    fake.add(status_error(400), status_error(400))
    await looking.sweep_once()
    await settle(looking)
    [look] = _looked(athlete)
    assert look.outcome == "failed" and rows(athlete)[-1] == ("assistant", "note")
    page = await looking.read(athlete)
    assert [m["role"] for m in page["messages"]] == ["athlete", "coach"] and page["turn"]["hidden"]
    with pytest.raises(ChatRefused):
        await looking.retry(athlete, look.turn_id)

    assert _due(athlete, clock["now"] + HOUR) == []
    clock["now"] += 3 * HOUR
    assert _due(athlete, clock["now"]) == ["s_madeup001"]
    _look(athlete, clock["now"], ("short", "s_madeup001"), outcome="failed", status="failed")
    assert _due(athlete, clock["now"] + 3 * HOUR) == [], "twice is enough for a day"
    assert _due(athlete, clock["now"] + 22 * HOUR) == ["s_madeup001"]

    night = (clock["now"] + 24 * HOUR).astimezone(athlete_zone()).replace(hour=3, minute=30)
    clock["now"] = night.astimezone(dt.UTC)
    fake.add(compaction_reply())
    await looking.sweep_once()
    await settle(looking)
    assert epochs(athlete) == ["start", "nightly"]


async def test_close_look_outside_a_look_does_nothing(athlete, fake, make_runtime):
    runtime = make_runtime()
    fake.add(tool_call("close_look", {"mattered": [], "asks_athlete": False}), text("Hello."))
    await runtime.send(athlete, "Hello coach")
    await settle(runtime)
    answer = fake.requests[-1]["messages"][-1]["content"][0]
    assert answer["is_error"] and "no look is running" in answer["content"]


# ── when it is due ────────────────────────────────────────────────────────────────────────────────────────────
async def test_a_look_needs_its_switch_its_hours_and_its_tool(athlete, looking, clock, happened):
    now = clock["now"]
    happened.append(_event("comment", "81", now - 14 * HOUR))
    assert _due(athlete, now) == ["81"]
    assert _due(athlete, now.replace(minute=0) - 5 * HOUR) == [] == _due(athlete, now + 12 * HOUR)

    with use_athlete(athlete), open_session() as s:
        kept = s.scalars(select(CoachEpoch.tools)).one()
        s.execute(update(CoachEpoch).values(tools=[t for t in kept if t["name"] != "close_look"]))
    assert _due(athlete, now) == [], "this epoch's tools came before looks did"
    with use_athlete(athlete), open_session() as s:
        s.execute(update(CoachEpoch).values(tools=kept))
    _switch(athlete, False)
    assert _due(athlete, now) == []


async def test_the_setting_switches_every_look_off(athlete, fake, make_runtime, looking, clock, happened):
    happened.append(_event("comment", "81", clock["now"] - HOUR))
    runtime = make_runtime(coach_looks=False)
    await runtime.sweep_once()
    assert _looked(athlete) == []


@pytest.mark.parametrize("why", ["their coach just spoke with them", "their own Claude is at work",
                                 "they are still ticking things", "an answer that failed waits for them"])
async def test_a_look_never_talks_over_anyone(athlete, fake, looking, clock, happened, why):
    now = clock["now"]
    happened.append(_event("comment", "81", now - 3 * HOUR))
    after = now + 2 * HOUR
    if why == "their coach just spoke with them":
        fake.add(text("Yes."))
        await looking.send(athlete, "Are you there?")
        await settle(looking)
        with use_athlete(athlete), open_session() as s:
            s.execute(update(CoachMessage).where(CoachMessage.kind == "athlete").values(created_at=_naive(now)))
    elif why == "their own Claude is at work":
        _add(athlete, _call("athlete_overview", "mcp", now - 10 * MINUTE))
    elif why == "they are still ticking things":
        _add(athlete, AthleteInput(kind="activity", ref="act-1", at=_naive(now - 30 * MINUTE)))
    else:
        with use_athlete(athlete), open_session() as s:
            s.execute(update(CoachTurn).values(status="failed", created_at=_naive(now - 2 * HOUR)))
        after = now + 23 * HOUR
    assert _due(athlete, now) == []
    assert _due(athlete, after) == ["81"]


@pytest.mark.parametrize(("by", "closed"), [
    ("an earlier look", True), ("a look that failed", False), ("their own Claude's read", True),
    ("this coach's read", True), ("a read by the review's check", False), ("a refused read", False),
    ("a read before it", False), ("a read of something else", False), ("a read in a turn that failed", False),
    ("a finished weekly review", True),
])
async def test_what_a_coach_has_seen_is_not_raised_again(athlete, looking, clock, happened, by, closed):
    now = clock["now"]
    happened.append(_event("comment", "81", now - 5 * HOUR))
    seen = now - 4 * HOUR
    if by == "an earlier look":
        _look(athlete, seen, ("comment", "81"))
    elif by == "a look that failed":
        _look(athlete, seen, ("comment", "81"), outcome="failed", status="failed")
    elif by == "a finished weekly review":
        checked_review(athlete, _naive(seen), None)
    elif by == "a read in a turn that failed":
        _look(athlete, seen, ("short", "s_other"), outcome="failed", status="failed")
        _add(athlete, _call("list_interactions", "coach", seen + MINUTE))
    else:
        _add(athlete, {
            "their own Claude's read": _call("list_interactions", "mcp", seen),
            "this coach's read": _call("list_interactions", "coach", seen),
            "a read by the review's check": _call("list_interactions", "check", seen),
            "a refused read": _call("list_interactions", "mcp", seen, "error"),
            "a read before it": _call("list_interactions", "mcp", now - 6 * HOUR),
            "a read of something else": _call("week_review", "mcp", seen),
        }[by])
    assert _due(athlete, now) == ([] if closed else ["81"])


@pytest.mark.parametrize(("kind", "week", "tool", "closed"), [
    ("short", 0, "week_review", True), ("short", 1, "week_review", False), ("race", 1, "week_review", False),
    ("test", 0, "week_review", False), ("test", 0, "thresholds", False), ("test", 0, "test_review", True),
    ("due", 1, "plan_brief", True),
])
async def test_a_read_closes_only_what_it_shows(athlete, looking, clock, happened, kind, week, tool, closed):
    """The week it was made in for week_review, which shows that one when no other is asked for: on Wednesday it says
    nothing of last Sunday."""
    now = clock["now"]
    day = now.date() - dt.timedelta(days=3 * week)
    happened.append(Event(kind, "ref", day, _naive(now - 5 * HOUR), "Something."))
    _add(athlete, _call(tool, "mcp", now - 4 * HOUR))
    assert _due(athlete, now) == ([] if closed else ["ref"])


async def test_what_they_write_is_never_held_back_and_the_rest_is_capped(athlete, looking, clock, happened):
    """One look a day and three in seven days for what is measured; words at any time, and what waited goes along."""
    now = clock["now"]
    happened.append(_event("short", "s_new", now - HOUR))
    _look(athlete, now - 2 * HOUR, ("no_trace", "s_old"))
    assert _due(athlete, now) == [], "one today already"
    happened.append(_event("comment", "81", now - HOUR))
    assert _due(athlete, now) == ["81", "s_new"]

    happened.pop()
    tomorrow = now + 24 * HOUR
    assert _due(athlete, tomorrow) == ["s_new"]
    for days in (2, 3):
        _look(athlete, now - days * 24 * HOUR, ("comment", f"c{days}"), ("no_trace", f"s_{days}"))
    assert _due(athlete, tomorrow) == ["s_new"], "a look that held words does not count"
    for days in (2, 3):
        _look(athlete, now - days * 24 * HOUR, ("no_trace", f"s_{days}"))
    assert _due(athlete, tomorrow) == [], "three in seven days"


async def test_a_second_look_the_same_day_for_what_they_wrote_since(athlete, looking, clock, happened):
    _look(athlete, clock["now"] - 2 * HOUR, ("no_trace", "s_old"))
    happened.append(_event("comment", "81", clock["now"] + 8 * HOUR))
    assert _due(athlete, clock["now"] + 9 * HOUR) == ["81"]


async def test_a_review_that_is_near_comes_first_and_one_that_never_ran_holds_nothing(
        athlete, looking, clock, happened):
    sunday = _next(6, 15)
    happened.append(_event("comment", "81", sunday - 2 * HOUR))
    assert _due(athlete, sunday) == ["81"], "no weekly review is coming"
    switch_on(athlete)
    assert _due(athlete, sunday) == []
    assert _due(athlete, sunday - 4 * HOUR) == ["81"]
    assert _due(athlete, sunday + 16 * HOUR) == [], "Monday at 7: it may still run"
    assert _due(athlete, sunday + 18 * HOUR) == ["81"], "Monday at 9: none ran"
    checked_review(athlete, _naive(sunday + 13 * HOUR), None)
    assert _due(athlete, sunday + 18 * HOUR) == []


async def test_no_look_until_the_reviews_night_is_done(athlete, fake, make_runtime, looking, clock, happened, told):
    """The review's check and the compaction after it read the latest turn as the review's: a look waits for both."""
    switch_on(athlete)
    monday = _next(0, 8, 30)
    checked_review(athlete, _naive(monday - 20 * MINUTE), "running")
    stamp(athlete, monday - 20 * MINUTE)
    with use_athlete(athlete), open_session() as s:
        s.execute(update(CoachTurn).where(CoachTurn.check_status == "running")
                  .values(check_started_at=_naive(monday - 5 * MINUTE)))
    happened.append(_event("comment", "81", monday - 5 * MINUTE))
    clock["now"] = monday
    await looking.sweep_once()
    assert _looked(athlete) == []

    with use_athlete(athlete), open_session() as s:
        s.execute(update(CoachTurn).where(CoachTurn.check_status == "running").values(check_status="clean"))
        store.append(s, store.locked_thread(s), role="assistant", kind="reply",
                     content=[{"type": "text", "text": "The week stands."}])
    clock["now"] += 5 * MINUTE
    fake.add(compaction_reply())
    await looking.sweep_once()
    await settle(looking)
    assert _looked(athlete) == [] and epochs(athlete)[-1] == "nightly"

    clock["now"] += 5 * MINUTE
    fake.add(text("Noted."))
    await looking.sweep_once()
    await settle(looking)
    assert [one.outcome for one in _looked(athlete)] == ["no_change"]


def test_status_counts_the_looks_by_what_came_of_them_and_the_switch_shows(athlete, make_runtime):
    now = dt.datetime.now(dt.UTC)
    with use_athlete(athlete), open_session() as s:
        assert admin.set_between_reviews(s, True) == "looks between reviews: on"
        assert not any("last 28 days" in line for line in admin._look_lines(s, now=now))
    _look(athlete, now - 48 * HOUR, ("comment", "81"), ("short", "s_madeup001"), outcome="changed")
    _look(athlete, now - 24 * HOUR, ("short", "s_madeup002"))
    with use_athlete(athlete), open_session() as s:
        for row in s.scalars(select(CoachLook).where(CoachLook.outcome == "changed")):
            row.mattered = [2]
            s.scalars(select(CoachTurn).where(CoachTurn.id == row.turn_id)).one().started_at = row.created_at
            for consumer, minutes, cost in (("coach:turn", 1, 0.4), ("coach:turn", 30, 5.0), ("coach:check", 1, 7.0)):
                s.add(LLMCostEvent(id=f"ce_{consumer}{minutes}", consumer=consumer, provider="anthropic", model="x",
                                   cost_usd=cost, occurred_at=(now - 48 * HOUR + minutes * MINUTE).isoformat()))
    with use_athlete(athlete), open_session() as s:
        lines = admin.status_lines(s, now=now)
    assert lines[0].endswith("weekly review off; looks between reviews on")
    at = next(n for n, line in enumerate(lines) if line.startswith("looks between"))
    assert lines[at:at + 2] == ["looks between reviews, the last 28 days: 2 (changed 1, no_change 1), 0.40 USD",
                                "  events sent (mattered): comment 1 (0), short 2 (1)"]


# ── what the coach is told ────────────────────────────────────────────────────────────────────────────────────
def test_the_message_names_no_symptom_and_never_says_that_a_session_was_missed():
    at = dt.datetime(2026, 10, 14, 8, tzinfo=dt.UTC)
    said = looks.message([_event(kind, f"ref{n}", at) for n, kind in enumerate(EVENT_KINDS)], reviewed=True)
    assert "1. Something about ref0." in said and f"{len(EVENT_KINDS)}. " in said
    assert "only means that nothing was matched" in said
    assert "What I tell you about how I feel, pain or illness is not such a reading" in said
    assert "lengthening another session" in said
    for word in ("chest", "fever", "0-10", "out of 10", "injury risk", "HRV"):
        assert word not in said

    short = looks.message([_event("comment", "81", at)], reviewed=True)
    assert "matched" not in short and "lengthening" not in short and "own error" not in short


@pytest.mark.parametrize("kind", EVENT_KINDS)
def test_the_message_says_what_each_kind_calls_for(kind):
    said = looks.message([_event(kind, "ref", dt.datetime(2026, 10, 14, 8, tzinfo=dt.UTC))], reviewed=True)
    assert "One ordinary session" in said and "Between two weekly reviews" in said
    assert ("read it with its own error" in said) == (kind in ("test", "race"))
    assert ("not squeezed into these days" in said) == (kind in ("no_trace", "gap", "short"))
    assert ("over later weeks" in said) == (kind == "gap") == ("easy days before the next hard session" in said)
    assert ("split over two recordings" in said) == (kind == "short")
    assert ("a day late" in said) == (kind in ("no_trace", "gap"))
    assert not any(brace in said for brace in "{}")


def test_without_a_weekly_review_the_message_promises_none():
    at = dt.datetime(2026, 10, 14, 8, tzinfo=dt.UTC)
    said = looks.message([_event(kind, f"ref{n}", at) for n, kind in enumerate(EVENT_KINDS)], reviewed=False)
    assert "weekly review" not in said.lower() and "over the next seven days" in said


def test_every_kind_of_event_can_be_closed_and_named():
    from traen.chat.display import LOOKED_AT

    assert set(looks.SHOWN_BY) == set(EVENT_KINDS) == set(LOOKED_AT)
    assert looks.CLOSE_TOOL in {tool["name"] for tool in CHAT_DEFINITIONS}
