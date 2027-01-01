"""Compaction: a size compaction keeps the latest turns and the epoch's prompt; a nightly one summarizes all and
takes the running release; a refused prefix falls back to one ending on the request before the last answer; the
next request starts with the summary block. And the sweep adopts a turn a gone process left.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import select, update

from tests.traen.chat.fakes import compaction as compaction_reply
from tests.traen.chat.fakes import settle, status_error, text
from traen.chat import compaction, store
from traen.db.coach_chat_models import CoachEpoch, CoachMessage, CoachThread, CoachTurn
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.timezone import athlete_zone

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio]

BIG = {"input_tokens": 10, "cache_read_input_tokens": 500, "cache_creation_input_tokens": 100, "output_tokens": 10}


def _epochs(athlete) -> list[tuple[int, str, int, bool]]:
    with use_athlete(athlete), open_session() as s:
        return [(e.number, e.kind, e.first_seq, e.summary is not None)
                for e in s.execute(select(CoachEpoch).order_by(CoachEpoch.number)).scalars()]


async def _talk(runtime, fake, athlete, *messages: str, usage=None) -> None:
    for i, message in enumerate(messages):
        fake.add(text(f"Answer {i + 1}.", **({"usage": usage} if usage else {})))
        await runtime.send(athlete, message)
        await settle(runtime)


async def test_a_size_compaction_keeps_the_last_two_turns_and_the_prompt(athlete, fake, make_runtime):
    runtime = make_runtime(coach_compact_at_tokens=600)
    await _talk(runtime, fake, athlete, "One", "Two", usage=BIG)
    assert len(fake.requests) == 2  # two turns: nothing to compact yet
    fake.add(text("Answer 3.", usage=BIG), compaction_reply())
    await runtime.send(athlete, "Three")
    await settle(runtime)

    summarize = fake.requests[3]
    assert summarize["compaction"]["type"] == "summarize" and summarize["compaction"]["instructions"]
    assert "server-side-fallback-2026-07-01" not in summarize["betas"] and "fallbacks" not in summarize
    assert [m["role"] for m in summarize["messages"]] == ["user", "system", "assistant"]  # turn one alone
    assert _epochs(athlete) == [(1, "start", 1, False), (2, "size", 4, True)]

    fake.add(text("Answer 4.", usage={"input_tokens": 10, "output_tokens": 10}))  # under the mark again
    await runtime.send(athlete, "Four")
    await settle(runtime)
    after = fake.requests[-1]
    assert after["messages"][0] == {"role": "assistant", "content": [
        {"type": "compaction", "content": "The athlete trains for a spring marathon."}]}
    assert [m["role"] for m in after["messages"][1:]] == ["user", "system", "assistant"] * 2 + ["user", "system"]
    assert after["system"] == fake.requests[0]["system"] and after["tools"] == fake.requests[0]["tools"]


async def test_a_nightly_compaction_summarizes_everything_and_the_next_message_starts_from_it(
        athlete, fake, make_runtime):
    runtime = make_runtime()
    await _talk(runtime, fake, athlete, "One", "Two")
    fake.add(compaction_reply())
    assert await runtime._compact(athlete, "nightly")
    assert _epochs(athlete) == [(1, "start", 1, False), (2, "nightly", 7, True)]

    fake.add(text("Morning."))
    await runtime.send(athlete, "Good morning")
    await settle(runtime)
    messages = fake.requests[-1]["messages"]
    assert [m["role"] for m in messages] == ["assistant", "user", "user", "system"]
    assert messages[0]["content"][0]["type"] == "compaction"
    kept = messages[1]["content"][0]["text"]
    assert kept.startswith("[From traen: the latest messages") and kept.endswith("(message 6):** Answer 2.")
    assert [kept.index(said) for said in ("One", "Answer 1.", "Two", "Answer 2.")] == sorted(
        kept.index(said) for said in ("One", "Answer 1.", "Two", "Answer 2."))


def _said(s, thread, kind: str, words: str, turn: CoachTurn | None = None) -> None:
    role = "assistant" if kind == "reply" else "user"
    store.append(s, thread, role=role, kind=kind, content=[
        {"type": "thinking", "thinking": "SECRET", "signature": "s"}, {"type": "text", "text": words},
        {"type": "tool_use", "id": "t", "name": "plan_brief", "input": {}}], turn_id=turn.id if turn else None)


def test_kept_messages_are_the_latest_in_words_only_and_within_their_size(athlete):
    with use_athlete(athlete), open_session() as s:
        thread = store.locked_thread(s, create=True)
        assert compaction.kept_words(s, thread, before=1) is None
        for n in range(compaction.KEPT_MESSAGES + 2):
            _said(s, thread, "athlete", f"Said {n}.")
        kept = compaction.kept_words(s, thread, before=store.last_seq(s, thread))
        assert "Said 0." not in kept and "Said 1." in kept and "Said 11." not in kept  # ten, before the last
        assert "SECRET" not in kept and "plan_brief" not in kept

        turn = CoachTurn(thread_id=thread.id, athlete_seq=99, status="done")
        s.add(turn)
        s.flush()
        _said(s, thread, "review", "The standing instruction")
        _said(s, thread, "reply", "I look first.", turn)
        _said(s, thread, "reply", "Here it is.", turn)
        kept = compaction.kept_words(s, thread, before=store.last_seq(s, thread) + 1)
        assert "I look first.\n\nHere it is." in kept and "[the weekly review's message]" in kept
        assert "The standing instruction" not in kept and kept.count("**You,") == 1

        long = CoachTurn(thread_id=thread.id, athlete_seq=100, status="done")
        s.add(long)
        s.flush()
        _said(s, thread, "reply", "Let me look. " + "y" * compaction.KEPT_ONE_MAX, long)
        _said(s, thread, "reply", "The verdict.", long)
        store.append(s, thread, role="assistant", kind="note", content=[{"type": "text", "text": store.STOPPED_NOTE}],
                     turn_id=long.id)
        last = store.last_seq(s, thread)
        kept = compaction.kept_words(s, thread, before=last + 1)
        assert kept.endswith(f"The verdict.\n\n{store.STOPPED_NOTE}") and "Let me look." not in kept
        assert f"what came before message {last}]" in kept

        for _ in range(4):
            _said(s, thread, "athlete", "x" * (compaction.KEPT_ONE_MAX + 1))
        kept = compaction.kept_words(s, thread, before=store.last_seq(s, thread) + 1)
        assert kept.count("read_conversation has message") == 2 and len(kept) < compaction.KEPT_MAX + 500


async def test_a_release_that_swaps_an_empty_epoch_keeps_its_latest_messages(athlete, fake, make_runtime):
    await _talk(make_runtime(), fake, athlete, "One")
    fake.add(compaction_reply())
    assert await make_runtime()._compact(athlete, "nightly")
    await _talk(make_runtime(coach_effort="medium"), fake, athlete, "Two")
    assert fake.requests[-1]["output_config"] == {"effort": "medium"}
    assert "Answer 1." in fake.requests[-1]["messages"][1]["content"][0]["text"]


async def test_a_new_model_waits_for_the_nightly_compaction_which_still_runs_on_the_old_one(
        athlete, fake, make_runtime):
    """A release that changes the model (Opus 5.5 to 5.6, D300) leaves a running epoch on the model it froze, so
    its cache and kept thinking hold; that night's compaction runs on it too, and the epoch it starts runs on the
    new model."""
    await _talk(make_runtime(coach_model="anthropic:claude-opus-5-5"), fake, athlete, "One")
    runtime = make_runtime(coach_model="anthropic:claude-opus-5-6")
    await _talk(runtime, fake, athlete, "Two")
    fake.add(compaction_reply())
    assert await runtime._compact(athlete, "nightly")
    await _talk(runtime, fake, athlete, "Good morning")

    assert [r["model"] for r in fake.requests] == ["claude-opus-5-5"] * 3 + ["claude-opus-5-6"]
    assert "compaction" in fake.requests[2] and "compaction" not in fake.requests[3]


async def test_a_refused_prefix_ending_on_the_answer_is_trimmed_and_that_answer_kept(athlete, fake, make_runtime):
    runtime = make_runtime()
    await _talk(runtime, fake, athlete, "One")
    fake.add(status_error(400), compaction_reply())
    assert await runtime._compact(athlete, "nightly")
    assert [m["role"] for m in fake.requests[-1]["messages"]] == ["user", "system"]
    assert _epochs(athlete)[-1] == (2, "nightly", 3, True)  # the reply (seq 3) is kept after the summary


async def test_a_compaction_that_returns_no_block_adopts_nothing(athlete, fake, make_runtime):
    runtime = make_runtime()
    await _talk(runtime, fake, athlete, "One")
    fake.add(text("I would rather not summarize."))
    assert not await runtime._compact(athlete, "nightly")
    assert len(_epochs(athlete)) == 1


def test_nightly_is_due_only_in_the_night_window_after_a_quiet_spell(athlete):
    with use_athlete(athlete), open_session() as s:
        thread = CoachThread()
        s.add(thread)
        s.flush()
        compaction.new_epoch(s, thread, number=1, kind="start",
                             config=compaction.Config("anthropic:claude-opus-5-5", "high", "x", [], "r"),
                             summary=None, first_seq=1)
        store.append(s, thread, role="user", kind="athlete", content=[{"type": "text", "text": "Hi"}])
        store.append(s, thread, role="assistant", kind="reply", content=[{"type": "text", "text": "Hello"}])
        s.execute(update(CoachMessage).values(created_at=dt.datetime(2026, 12, 18, 18, 0)))
        s.execute(update(CoachEpoch).values(started_at=dt.datetime(2026, 12, 18, 17, 0)))
        zone = athlete_zone()
        night = dt.datetime(2026, 12, 19, 3, 30, tzinfo=zone).astimezone(dt.timezone.utc)
        assert compaction.due_nightly(s, thread, now=night)
        assert not compaction.due_nightly(s, thread, now=night + dt.timedelta(hours=2))
        s.execute(update(CoachMessage).values(created_at=(night - dt.timedelta(hours=1)).replace(tzinfo=None)))
        assert not compaction.due_nightly(s, thread, now=night)  # not quiet for two hours


async def test_the_sweep_runs_a_turn_whose_process_went_away(athlete, fake, make_runtime):
    runtime = make_runtime()
    fake.add(status_error(529))
    await runtime.send(athlete, "Hi")
    await settle(runtime)
    # As a process that died mid-turn leaves it: running, its beat long stale.
    with use_athlete(athlete), open_session() as s:
        s.execute(update(CoachTurn).values(status="running", error=None,
                                           heartbeat_at=dt.datetime(2026, 1, 1)))
    fake.add(text("Back again."))
    await runtime.sweep_once()
    await settle(runtime)
    with use_athlete(athlete), open_session() as s:
        turn = s.execute(select(CoachTurn)).scalar_one()
        assert (turn.status, turn.attempts) == ("done", 2)
    assert json.dumps(fake.requests[0]["messages"]) == json.dumps(fake.requests[1]["messages"])
