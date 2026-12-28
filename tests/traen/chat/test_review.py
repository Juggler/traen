"""The weekly review (``traen.chat.review``): in the night after Sunday the sweep compacts, sends the review as a
``review`` message with its clock line, and compacts again once it is answered, once; only where the thread's
switch is on, once a week, never while the athlete is talking, a turn runs or the latest failed, never past the
cap, and with every push held while it runs. The screen gets it as a ``review`` message with no words, and the
conversation tools name traen as its writer.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from tests.traen.chat.fakes import Reply, settle, status_error, text, tool_call
from tests.traen.chat.fakes import compaction as compaction_reply
from traen.chat import compaction, review, store
from traen.chat import runtime as runtime_module
from traen.chat.tools import CoachTools, ReadConversation, ToolOutcome, read_conversation
from traen.db.coach_chat_models import CoachEpoch, CoachMessage, CoachThread, CoachTurn
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.notifications import dispatch
from traen.timezone import athlete_zone

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio]


def _next_monday_night(after: dt.datetime, hour: int = 3, minute: int = 30) -> dt.datetime:
    """The first Monday at ``hour``:``minute`` on the athlete's clock that is at least three hours after ``after``."""
    zone = athlete_zone()
    local = (after + dt.timedelta(hours=3)).astimezone(zone)
    day = local.date() + dt.timedelta(days=(7 - local.weekday()) % 7)
    night = dt.datetime.combine(day, dt.time(hour, minute), tzinfo=zone)
    if night < local:
        night += dt.timedelta(days=7)
    return night.astimezone(dt.timezone.utc)


@pytest.fixture
def clock(monkeypatch):
    """The runtime's clock, set by the test."""
    state = {"now": dt.datetime.now(dt.timezone.utc)}
    monkeypatch.setattr(runtime_module, "_now", lambda: state["now"])
    return state


@pytest.fixture
def pushes(monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr(runtime_module, "notify_later", lambda _athlete, _producer, turn_id: sent.append(turn_id))
    return sent


def _switch_on(athlete) -> None:
    with use_athlete(athlete), open_session() as s:
        s.execute(update(CoachThread).values(weekly_review=True))


def _rows(athlete) -> list[tuple[str, str]]:
    with use_athlete(athlete), open_session() as s:
        return [(m.role, m.kind) for m in s.execute(select(CoachMessage).order_by(CoachMessage.seq)).scalars()]


def _stamp(athlete, at: dt.datetime) -> None:
    """Date what the night wrote at the runtime's clock (the database stamps its own, today's)."""
    with use_athlete(athlete), open_session() as s:
        s.execute(update(CoachMessage).where(CoachMessage.kind.in_(("review", "clock", "reply")),
                                             CoachMessage.seq > 3).values(created_at=at.replace(tzinfo=None)))


def _epochs(athlete) -> list[str]:
    with use_athlete(athlete), open_session() as s:
        return [e.kind for e in s.execute(select(CoachEpoch).order_by(CoachEpoch.number)).scalars()]


async def test_the_night_after_sunday_compacts_sends_the_review_and_compacts_after_its_answer(
        athlete, fake, make_runtime, clock, pushes):
    runtime = make_runtime()
    fake.add(text("Answer 1."))
    await runtime.send(athlete, "How was my week?")
    await settle(runtime)
    assert len(pushes) == 1  # an answer to the athlete, off the screen, is pushed
    _switch_on(athlete)

    clock["now"] = _next_monday_night(clock["now"])
    fake.add(compaction_reply(), text("Verdict: the week stands."))
    await runtime.sweep_once()
    await settle(runtime)
    assert _epochs(athlete) == ["start", "nightly"]
    assert _rows(athlete)[-3:] == [("user", "review"), ("system", "clock"), ("assistant", "reply")]
    sent = fake.requests[-1]["messages"]
    assert [m["role"] for m in sent] == ["assistant", "user", "system"]
    assert sent[0]["content"][0]["type"] == "compaction"
    assert sent[1]["content"] == [{"type": "text", "text": review.PROMPT}]
    assert sent[2]["content"].startswith("Now: Monday ")
    assert len(pushes) == 1  # the review's answer waits on the screen: no push in the night
    _stamp(athlete, clock["now"])

    page = await runtime.read(athlete)
    assert [(m["role"], m["parts"] and m["parts"][0].get("text")) for m in page["messages"]] == [
        ("athlete", "How was my week?"), ("coach", "Answer 1."), ("review", []),
        ("coach", "Verdict: the week stands.")]

    clock["now"] += dt.timedelta(minutes=5)
    fake.add(compaction_reply("The week was reviewed; it stands."))
    await runtime.sweep_once()
    await settle(runtime)
    assert _epochs(athlete) == ["start", "nightly", "nightly"]

    asked = len(fake.requests)
    clock["now"] += dt.timedelta(minutes=5)
    await runtime.sweep_once()
    await settle(runtime)
    assert len(fake.requests) == asked  # once a week: nothing more tonight
    assert [kind for _, kind in _rows(athlete)].count("review") == 1


async def test_an_empty_review_is_asked_for_again_the_same_night(athlete, fake, make_runtime, clock, pushes):
    """Nobody is awake to press Retry, and an empty answer would leave the week unreviewed."""
    runtime = make_runtime()
    fake.add(text("Answer 1."))
    await runtime.send(athlete, "How was my week?")
    await settle(runtime)
    _switch_on(athlete)
    clock["now"] = _next_monday_night(clock["now"])
    fake.add(compaction_reply(), Reply([{"type": "thinking", "thinking": "", "signature": "sig-1"}]),
             text("Verdict: the week stands."))
    await runtime.sweep_once()
    await settle(runtime)
    assert _rows(athlete)[-3:] == [("user", "review"), ("system", "clock"), ("assistant", "reply")]
    page = await runtime.read(athlete)
    assert page["turn"]["status"] == "done"
    assert page["messages"][-1]["parts"] == [{"type": "text", "text": "Verdict: the week stands."}]


async def test_the_review_is_named_as_traens_in_the_conversation_and_never_searched(
        athlete, fake, make_runtime, clock, pushes):
    runtime = make_runtime()
    fake.add(text("Answer 1."))
    await runtime.send(athlete, "Hello")
    await settle(runtime)
    _switch_on(athlete)
    clock["now"] = _next_monday_night(clock["now"])
    fake.add(compaction_reply(), text("Verdict."))
    await runtime.sweep_once()
    await settle(runtime)
    with use_athlete(athlete), open_session() as s:
        thread = store.thread_of(s)
        row = s.execute(select(CoachMessage).where(CoachMessage.kind == "review")).scalar_one()
        assert row.search_text is None
        thread_id = thread.id
    with use_athlete(athlete):
        shown = read_conversation(thread_id, ReadConversation(message=row.seq, before=0, after=1))["messages"]
    assert [(m["who"], m.get("text")) for m in shown] == [("traen (the scheduled weekly review)", None),
                                                         ("coach", "Verdict.")]


@pytest.mark.parametrize("why", ["switched off", "past the cap", "the latest turn failed"])
async def test_no_review(athlete, fake, make_runtime, clock, pushes, why):
    runtime = make_runtime()
    fake.add(status_error(400), status_error(400)) if why == "the latest turn failed" else fake.add(text("Answer."))
    await runtime.send(athlete, "Hello")
    await settle(runtime)
    if why != "switched off":
        _switch_on(athlete)
    if why == "past the cap":
        with use_athlete(athlete), open_session() as s:
            s.execute(update(CoachThread).values(monthly_cap_usd=0))
    clock["now"] = _next_monday_night(clock["now"])
    fake.add(compaction_reply())
    await runtime.sweep_once()
    await settle(runtime)
    assert "review" not in [kind for _, kind in _rows(athlete)]


async def test_a_review_holds_the_pushes_its_writes_would_send_and_its_after_compaction_is_tried_once(
        athlete, fake, make_runtime, clock, monkeypatch):
    handed: list[str] = []
    monkeypatch.setattr(dispatch.webpush, "is_configured", lambda _settings: True)
    monkeypatch.setattr(dispatch, "_push_worker", lambda: type("W", (), {
        "submit": staticmethod(lambda _run, _deliver, _athlete, producer, *_: handed.append(producer.__name__))})())

    async def writes(self, name, arguments):  # a plan write as the published tools make it: it pushes
        dispatch.notify_later(self.athlete_id, dispatch.notify_plan_items_change, "w1")
        return ToolOutcome(text="{}")

    monkeypatch.setattr(CoachTools, "call", writes)
    runtime = make_runtime()
    fake.add(tool_call("put_plan_items", {}), text("Done."))
    await runtime.send(athlete, "Note it")
    await settle(runtime)
    assert handed == ["notify_plan_items_change", "notify_coach_reply"]  # the athlete's turn pushes
    _switch_on(athlete)
    clock["now"] = _next_monday_night(clock["now"])
    fake.add(compaction_reply(), tool_call("put_plan_items", {}), text("Verdict."))
    await runtime.sweep_once()
    await settle(runtime)
    assert handed == ["notify_plan_items_change", "notify_coach_reply"]  # the review's write and answer: held
    _stamp(athlete, clock["now"])

    asked = len(fake.requests)
    fake.add(status_error(529))  # the compaction after the review fails
    for _ in range(3):
        clock["now"] += dt.timedelta(minutes=5)
        await runtime.sweep_once()
        await settle(runtime)
    assert len(fake.requests) == asked + 1  # tried once, not every sweep
    assert _epochs(athlete) == ["start", "nightly"]


def _thread_with_a_quiet_answer(s, *, at: dt.datetime, epoch_from: dt.datetime) -> CoachThread:
    thread = CoachThread()
    s.add(thread)
    s.flush()
    compaction.new_epoch(s, thread, number=1, kind="start",
                         config=compaction.Config("anthropic:claude-opus-5-5", "high", "x", [], "r"),
                         summary=None, first_seq=1)
    store.append(s, thread, role="user", kind="athlete", content=[{"type": "text", "text": "Hi"}])
    store.append(s, thread, role="assistant", kind="reply", content=[{"type": "text", "text": "Hello"}])
    s.execute(update(CoachMessage).values(created_at=at.replace(tzinfo=None)))
    s.execute(update(CoachEpoch).values(started_at=epoch_from.replace(tzinfo=None)))
    return thread


def test_the_review_is_due_on_monday_night_after_tonights_compaction_once_and_only_when_quiet(athlete):
    zone = athlete_zone()
    monday = dt.datetime(2026, 12, 21, 3, 30, tzinfo=zone).astimezone(dt.timezone.utc)
    utc = dt.timezone.utc
    with use_athlete(athlete), open_session() as s:
        thread = _thread_with_a_quiet_answer(s, at=monday - dt.timedelta(hours=6),
                                             epoch_from=monday - dt.timedelta(days=1))
        thread.weekly_review = True
        s.flush()
        assert compaction.due_nightly(s, thread, now=monday)
        assert not review.due_review(s, thread, now=monday)  # tonight's compaction comes first
        s.execute(update(CoachEpoch).values(started_at=(monday - dt.timedelta(minutes=20)).replace(tzinfo=None)))
        assert review.due_review(s, thread, now=monday)
        assert not review.due_review(s, thread, now=monday - dt.timedelta(days=1))  # Sunday night
        assert not review.due_review(s, thread, now=monday - dt.timedelta(hours=1))  # before 03:00
        assert not review.due_review(s, thread, now=monday + dt.timedelta(hours=5))  # 08:30: skipped this week
        s.execute(update(CoachMessage).values(created_at=(monday - dt.timedelta(hours=1)).replace(tzinfo=None)))
        assert not review.due_review(s, thread, now=monday)  # the athlete wrote an hour ago
        s.execute(update(CoachMessage).values(created_at=(monday - dt.timedelta(hours=6)).replace(tzinfo=None)))
        turn = CoachTurn(thread_id=thread.id, athlete_seq=1, status="running")
        s.add(turn)
        s.flush()
        assert not review.due_review(s, thread, now=monday)  # a turn is running
        turn.status = "failed"
        s.flush()
        assert not review.due_review(s, thread, now=monday)  # the athlete's Retry comes first
        failed_review = CoachTurn(thread_id=thread.id, athlete_seq=3, status="failed")
        s.add(failed_review)
        s.flush()
        old = store.append(s, thread, role="user", kind="review", content=[{"type": "text", "text": "R"}],
                           turn_id=failed_review.id)
        old.created_at = (monday - dt.timedelta(days=7)).astimezone(utc).replace(tzinfo=None)
        s.flush()
        assert review.due_review(s, thread, now=monday)  # last week's failed review blocks nothing
        turn.status = "done"
        last_week = store.append(s, thread, role="user", kind="review", content=[{"type": "text", "text": "R"}])
        last_week.created_at = (monday - dt.timedelta(days=7)).astimezone(utc).replace(tzinfo=None)
        s.flush()
        assert review.due_review(s, thread, now=monday)  # last week's review does not count
        last_week.created_at = (monday - dt.timedelta(hours=3)).replace(tzinfo=None)  # 00:30, quiet since
        s.flush()
        assert not review.due_review(s, thread, now=monday)  # this week's is sent


def test_the_compaction_after_the_review_waits_for_its_answer_and_not_after_the_athlete_wrote(athlete):
    zone = athlete_zone()
    monday = dt.datetime(2026, 12, 21, 3, 30, tzinfo=zone).astimezone(dt.timezone.utc)
    naive = lambda value: value.replace(tzinfo=None)  # noqa: E731
    with use_athlete(athlete), open_session() as s:
        thread = _thread_with_a_quiet_answer(s, at=monday - dt.timedelta(hours=6),
                                             epoch_from=monday - dt.timedelta(minutes=20))
        turn = CoachTurn(id=uuid.uuid4(), thread_id=thread.id, athlete_seq=3, status="running")
        s.add(turn)
        s.flush()
        sent = store.append(s, thread, role="user", kind="review", content=[{"type": "text", "text": "R"}],
                            turn_id=turn.id)
        sent.created_at = naive(monday - dt.timedelta(minutes=10))
        s.flush()
        assert review.due_after_review(s, thread, now=monday) is None  # still answering
        turn.status, turn.finished_at = "done", naive(monday - dt.timedelta(minutes=5))
        s.flush()
        assert review.due_after_review(s, thread, now=monday) == turn.id
        assert review.due_after_review(s, thread, now=monday + dt.timedelta(hours=7)) is None  # too long after
        s.execute(update(CoachEpoch).values(first_seq=sent.seq + 1))
        assert review.due_after_review(s, thread, now=monday) is None  # compacted already
        s.execute(update(CoachEpoch).values(first_seq=1))
        later = CoachTurn(thread_id=thread.id, athlete_seq=5, status="done", finished_at=naive(monday))
        s.add(later)
        s.flush()
        store.append(s, thread, role="user", kind="athlete", content=[{"type": "text", "text": "Up early"}],
                     turn_id=later.id)
        assert review.due_after_review(s, thread, now=monday) is None  # the athlete wrote
